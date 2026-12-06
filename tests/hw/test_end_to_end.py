"""Acceptance checks on in-memory CABLE Output captures from the real Seed-VC app."""

from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np
import pytest
from cable_rig import BLOCK_S, Capture, FloatArray, tone
from e2e_rig import EndToEnd, Recording, match_start, run_app, wait_for, wait_until

from fakes.wav_mic import WavMic
from trace_vc.audio.backend import BLOCK_FRAMES, SAMPLE_RATE
from trace_vc.core.types import CueKind, CueSound, Preset
from trace_vc.infer.engines.seed_vc import loader
from trace_vc.infer.worker import ConversionJob
from trace_vc.storage import paths
from trace_vc.ui.bridge import SetSounds

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "gpu"))
from gpu_audio import CLIPS, require, spike_clip

pytestmark = [pytest.mark.gpu, pytest.mark.hw]

BUDGET_S = {Preset.LIGHT: 1.5, Preset.QUALITY: 3.0}
MARKER_HZ = 1000.0
MARKER_AMPLITUDE = 10 ** (-30 / 20)
SILENCE_PEAK = 0.001


@pytest.fixture(scope="module")
def models_dir() -> Path:
    import torch

    if not torch.cuda.is_available():
        pytest.skip("CUDA is not available")
    models = paths.models_dir()
    if problems := loader.model_problems(models):
        pytest.skip(f"{loader.MISSING_TEXT} ({problems[0]})")
    return models


@pytest.fixture(scope="module")
def real_mic() -> WavMic:
    speech = spike_clip("source_10s", SAMPLE_RATE)[: 10 * SAMPLE_RATE]
    assert len(speech) == 10 * SAMPLE_RATE
    return WavMic(speech + tone(MARKER_HZ, 10, MARKER_AMPLITUDE), loop=True)


@pytest.fixture(scope="module")
def target_ref() -> Path:
    return require(CLIPS / "target_ref.wav")


def locate_clip(recording: Recording, clip: FloatArray, lo: float, hi: float) -> int:
    """Find the first clip sample, even when its first block is quiet."""
    candidates = clip[: 50 * BLOCK_FRAMES].reshape(-1, BLOCK_FRAMES)
    strongest = int(np.argmax(np.mean(candidates**2, axis=1)))
    offset = strongest * BLOCK_FRAMES
    index = match_start(
        recording.samples, candidates[strongest], recording.index(lo) + offset, recording.index(hi) + offset
    )
    return index - offset


def assert_silent(samples: FloatArray) -> None:
    if len(samples):
        peak = float(np.max(np.abs(samples)))
        assert peak < SILENCE_PEAK, f"virtual mic peak {peak:.6f} while gate should be silent"


def marker_peak(samples: FloatArray) -> float:
    """Peak phase-independent 1 kHz amplitude in whole render blocks."""
    blocks = samples[: len(samples) // BLOCK_FRAMES * BLOCK_FRAMES].reshape(-1, BLOCK_FRAMES)
    if not len(blocks):
        return 0.0
    phase = 2 * np.pi * MARKER_HZ * np.arange(BLOCK_FRAMES) / SAMPLE_RATE
    quadrature = np.hypot(blocks @ np.cos(phase), blocks @ np.sin(phase))
    return float(2 * np.max(quadrature) / BLOCK_FRAMES)


def cable_clip_end(recording: Recording, clip: FloatArray, start: int, gain: float) -> int:
    """Check transport along a clip and project its end from the last audible anchor."""
    blocks = clip[: len(clip) // BLOCK_FRAMES * BLOCK_FRAMES].reshape(-1, BLOCK_FRAMES)
    powers = np.mean(blocks**2, axis=1)
    drift = 0
    matched = 0
    for section in range(0, len(blocks), 50):
        strongest = section + int(np.argmax(powers[section : section + 50]))
        if powers[strongest] < SILENCE_PEAK**2:
            continue
        offset = strongest * BLOCK_FRAMES
        expected = start + offset + drift
        template = blocks[strongest]
        arrived = match_start(
            recording.samples, template, expected - 2 * BLOCK_FRAMES, expected + 2 * BLOCK_FRAMES
        )
        observed = recording.samples[arrived : arrived + BLOCK_FRAMES]
        assert marker_peak(observed - gain * template) < 0.25 * gain * MARKER_AMPLITUDE
        drift = arrived - start - offset
        matched += 1
    assert matched >= 2, "too few audible cable waveform anchors"
    return start + len(clip) + drift


@pytest.mark.parametrize("preset", [Preset.LIGHT, Preset.QUALITY])
def test_acceptance_2_release_to_cloned_clip(
    tmp_path: Path,
    models_dir: Path,
    real_mic: WavMic,
    target_ref: Path,
    preset: Preset,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with run_app(tmp_path, models_dir, real_mic, target_ref, preset, monkeypatch) as rig:
        route, _ = rig.calibrate_route()
        pressed = rig.press()
        wait_until(pressed + 10.0)
        released = rig.release()
        wait_for(lambda: len(rig.clips) == 1, "cloned clip")
        deadline = released + BUDGET_S[preset] + route
        wait_until(deadline + 0.5)
        recording = Recording.snapshot(rig.capture)
        start = locate_clip(recording, rig.clips[0], released, deadline + 0.25)
        elapsed = recording.at(start) - released
        print(f"ACCEPTANCE2 {preset.value} cable_route={route:.3f}s release_to_cable={elapsed:.3f}s")
        assert elapsed <= BUDGET_S[preset] + route
        # The existing press-edge hardware test allows two blocks for queued audio and callback phase.
        quiet_start = recording.index(pressed + route + 2 * BLOCK_S)
        assert start > quiet_start
        assert_silent(recording.samples[quiet_start:start])
        rendered = Recording.snapshot(rig.backend.rendered, BLOCK_S)
        first_rendered = locate_clip(rendered, rig.clips[0], released, deadline)
        assert_silent(rendered.samples[rig.silence_start : first_rendered])


def test_acceptance_5_queue_plays_both_clips_without_passthrough(
    tmp_path: Path,
    models_dir: Path,
    real_mic: WavMic,
    target_ref: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with run_app(tmp_path, models_dir, real_mic, target_ref, Preset.LIGHT, monkeypatch) as rig:
        route, gain = rig.calibrate_route()
        first_press = rig.press()
        silence_start = rig.silence_start
        # A four-second second hold needs extra playback time for conversion to finish before clip 1 ends.
        wait_until(first_press + 8.0)
        first_release = rig.release()
        wait_for(lambda: len(rig.clips) == 1, "first cloned clip")
        wait_until(first_release + BUDGET_S[Preset.LIGHT] + route)
        assert rig.ui.status == "Playing"
        second_press = rig.press()
        wait_until(second_press + 4.0)
        second_release = rig.release()
        wait_for(lambda: len(rig.clips) == 2, "queued cloned clip")
        wait_for(lambda: len(rig.gate_opens) == 2, "passthrough after both clips", timeout_s=15)
        reopened, reopen_sample = rig.gate_opens[-1]
        wait_until(reopened + route + 0.3)

        first, second = rig.clips
        rendered = Recording.snapshot(rig.backend.rendered, BLOCK_S)
        render_start1 = locate_clip(rendered, first, first_release, second_press)
        render_end1 = render_start1 + len(first)
        render_start2 = locate_clip(rendered, second, second_release, rendered.at(render_end1) + 2 * BLOCK_S)
        render_end2 = render_start2 + len(second)
        assert rendered.at(render_start1) <= second_press < rendered.at(render_end1)
        assert 0 <= render_start2 - render_end1 <= BLOCK_FRAMES
        assert np.array_equal(rendered.samples[render_start1:render_end1], first)
        assert np.array_equal(rendered.samples[render_start2:render_end2], second)
        assert_silent(rendered.samples[silence_start:render_start1])
        assert_silent(rendered.samples[render_end1:render_start2])
        assert_silent(rendered.samples[render_end2:reopen_sample])

        recording = Recording.snapshot(rig.capture)
        start1 = locate_clip(recording, first, first_release, second_press + route)
        end1 = cable_clip_end(recording, first, start1, gain)
        start2 = locate_clip(recording, second, second_release, recording.at(end1) + 2 * BLOCK_S)
        end2 = cable_clip_end(recording, second, start2, gain)
        gap = start2 - end1
        print(f"ACCEPTANCE5 cable_route={route:.3f}s queue_gap={1000 * gap / SAMPLE_RATE:.2f}ms")
        # The two endpoints run on separate clocks. Check the estimated cable transition within one block.
        assert abs(gap) <= BLOCK_FRAMES, f"{gap} samples between cable clip anchors"
        assert_silent(recording.samples[recording.index(first_press + route + 2 * BLOCK_S) : start1])
        assert_silent(recording.samples[end1:start2])
        cable_reopen = end2 + reopen_sample - render_end2
        assert_silent(recording.samples[end2 : cable_reopen - BLOCK_FRAMES])
        returned = cable_reopen + BLOCK_FRAMES
        assert marker_peak(recording.samples[returned:]) > 0.5 * gain * MARKER_AMPLITUDE


def watch_submissions(rig: EndToEnd, monkeypatch: pytest.MonkeyPatch) -> list[tuple[float, float]]:
    submissions: list[tuple[float, float]] = []
    submit = rig.app.worker.submit

    def remember(job: ConversionJob) -> bool:
        submitted = time.perf_counter()
        if not submit(job):
            return False
        submissions.append((submitted, len(job.take.samples) / job.take.rate))
        return True

    monkeypatch.setattr(rig.app.worker, "submit", remember)
    return submissions


def test_acceptance_4_caps_take_warns_and_holds_gate_closed(
    tmp_path: Path,
    models_dir: Path,
    real_mic: WavMic,
    target_ref: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with run_app(tmp_path, models_dir, real_mic, target_ref, Preset.LIGHT, monkeypatch) as rig:
        route, gain = rig.calibrate_route()
        policy = rig.app.controller.policy
        submissions = watch_submissions(rig, monkeypatch)
        headphones = Capture()
        rig.backend.headphones = headphones
        warning_cues: list[tuple[float, float, int]] = []
        cue = rig.app.audio.cue

        def remember_cue(kind: CueSound | CueKind, rate: float = 1.0) -> None:
            if kind is CueKind.WARN:
                warning_cues.append((time.perf_counter(), rate, len(headphones.blocks) * BLOCK_FRAMES))
            cue(kind, rate)

        monkeypatch.setattr(rig.app.audio, "cue", remember_cue)
        rig.app.controller.command(SetSounds(False))
        wait_for(lambda: not rig.app.controller.settings.sounds, "sounds off")
        pressed = rig.press()
        wait_until(pressed + 35.0)
        assert rig.ui.status == "Playing"
        assert rig.hotkey.physically_down and rig.app.controller.session.key_down
        assert not rig.app.audio.stats().take_armed
        assert len(submissions) == len(rig.clips) == 1
        submitted, take_s = submissions[0]
        # take_s is on the mic block clock, pressed/submitted are perf_counter: callback-phase jitter
        # (measured up to ~25 ms) means lower bounds need more than 1-2 blocks of slack.
        assert policy.max_take_s - 4 * BLOCK_S <= take_s <= policy.max_take_s
        assert policy.max_take_s - 4 * BLOCK_S <= submitted - pressed <= policy.max_take_s + 2 * policy.tick_s

        times, rates, frames = zip(*warning_cues, strict=True)
        assert len(times) >= 5
        # block-clock cue vs perf_counter stamp: callback-phase jitter measured up to ~25 ms
        assert (
            policy.warn_from_s - 3 * BLOCK_S <= times[0] - pressed <= policy.warn_from_s + 2 * policy.tick_s
        )
        assert times[-1] < submitted
        gaps = np.diff(times)
        assert np.all(np.diff(rates) > 0)
        assert gaps[-1] < gaps[0]
        assert np.all(np.diff(gaps) <= policy.tick_s + BLOCK_S)
        headphones_samples = headphones.samples()
        assert_silent(headphones_samples[: frames[0]])
        for frame in frames:
            assert np.max(np.abs(headphones_samples[frame : frame + 5 * BLOCK_FRAMES])) > 0.05

        # The capped clip lasts about 30 s, so continue holding after the 35 s checkpoint.
        wait_for(lambda: rig.ui.status == "Release the hotkey to resume", "held-silent state", timeout_s=35)
        held = time.perf_counter()
        wait_until(held + 0.35)
        assert rig.hotkey.physically_down and rig.app.controller.session.key_down
        assert rig.ui.status == "Release the hotkey to resume"
        assert len(rig.gate_opens) == 1 and not rig.app.audio.gate.passing_through
        released = rig.release()
        wait_for(lambda: len(rig.gate_opens) == 2, "passthrough after release")
        reopened, reopen_sample = rig.gate_opens[-1]
        assert reopened >= released
        wait_until(reopened + route + 0.3)

        clip = rig.clips[0]
        recording = Recording.snapshot(rig.capture)
        start = locate_clip(recording, clip, submitted, pressed + 35.0)
        elapsed = recording.at(start) - (pressed + policy.max_take_s)
        end = cable_clip_end(recording, clip, start, gain)
        assert_silent(recording.samples[recording.index(pressed + route + 2 * BLOCK_S) : start])

        rendered = Recording.snapshot(rig.backend.rendered, BLOCK_S)
        render_start = locate_clip(rendered, clip, submitted, pressed + 35.0)
        render_end = render_start + len(clip)
        assert np.array_equal(rendered.samples[render_start:render_end], clip)
        assert_silent(rendered.samples[rig.silence_start : render_start])
        assert_silent(rendered.samples[render_end:reopen_sample])
        cable_reopen = end + reopen_sample - render_end
        assert cable_reopen - end >= int(0.3 * SAMPLE_RATE)
        assert_silent(recording.samples[end : cable_reopen - BLOCK_FRAMES])
        assert marker_peak(recording.samples[cable_reopen + BLOCK_FRAMES :]) > 0.5 * gain * MARKER_AMPLITUDE
        print(
            f"ACCEPTANCE4 warn_at={times[0] - pressed:.3f}s warning_count={len(times)} "
            f"first_gap={gaps[0]:.3f}s last_gap={gaps[-1]:.3f}s cap_submit={submitted - pressed:.3f}s "
            f"take={take_s:.3f}s cable_route={route:.3f}s cap_to_cable={elapsed:.3f}s "
            f"cap_to_cable_minus_route={elapsed - route:.3f}s held_until={released - pressed:.3f}s "
            f"silent_while_held={(cable_reopen - end) / SAMPLE_RATE:.3f}s"
        )
        assert recording.at(start) <= pressed + 35.0, "clip did not start on the cable by 35 s"


def test_watchdog_releases_lost_key_up_on_real_cable(
    tmp_path: Path,
    models_dir: Path,
    real_mic: WavMic,
    target_ref: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with run_app(tmp_path, models_dir, real_mic, target_ref, Preset.LIGHT, monkeypatch) as rig:
        route, gain = rig.calibrate_route()
        submissions = watch_submissions(rig, monkeypatch)
        pressed = rig.press()
        wait_until(pressed + 1.0)
        assert rig.ui.status == "Recording"
        lost_release = time.perf_counter()
        rig.hotkey.physically_down = False  # The listener never receives a KeyUp edge.
        wait_for(lambda: bool(submissions), "watchdog to end and submit the take", timeout_s=1)
        submitted, take_s = submissions[0]
        ticks = rig.hotkey.up_polls
        elapsed = submitted - lost_release
        assert 2 <= ticks <= 3
        assert 0 <= elapsed <= 3 * rig.app.controller.policy.tick_s
        assert not rig.app.audio.stats().take_armed and not rig.app.controller.session.key_down
        assert len(rig.gate_opens) == 1 and not rig.app.audio.gate.passing_through
        wait_for(lambda: len(rig.clips) == 1, "watchdog-released clip")
        wait_for(lambda: len(rig.gate_opens) == 2, "watchdog passthrough after playback")
        reopened, reopen_sample = rig.gate_opens[-1]
        wait_until(reopened + route + 0.3)
        assert len(submissions) == 1 and rig.ui.status == "Ready"

        clip = rig.clips[0]
        rendered = Recording.snapshot(rig.backend.rendered, BLOCK_S)
        render_start = locate_clip(rendered, clip, submitted, reopened)
        render_end = render_start + len(clip)
        assert render_end <= reopen_sample
        assert_silent(rendered.samples[rig.silence_start : render_start])
        assert np.array_equal(rendered.samples[render_start:render_end], clip)
        recording = Recording.snapshot(rig.capture)
        start = locate_clip(recording, clip, submitted, reopened + route)
        end = cable_clip_end(recording, clip, start, gain)
        assert_silent(recording.samples[recording.index(pressed + route + 2 * BLOCK_S) : start])
        cable_reopen = end + reopen_sample - render_end
        assert marker_peak(recording.samples[cable_reopen + BLOCK_FRAMES :]) > 0.5 * gain * MARKER_AMPLITUDE
        print(
            f"WATCHDOG false_polls={ticks} lost_release_to_submit={elapsed:.3f}s take={take_s:.3f}s "
            f"lost_release_to_cable={recording.at(start) - lost_release:.3f}s cable_route={route:.3f}s"
        )
