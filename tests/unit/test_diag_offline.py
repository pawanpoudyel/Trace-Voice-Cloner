from __future__ import annotations

import socket
from collections.abc import Iterator

import pytest

from trace_vc.diag import doctor, offline


@pytest.fixture
def guard() -> Iterator[None]:
    offline.install_guard()
    yield
    offline.uninstall_guard()


def test_connect_is_blocked(guard: None) -> None:
    offline.install_guard()  # idempotent
    with socket.socket() as sock, pytest.raises(offline.OfflineViolation):
        sock.connect(("127.0.0.1", 9))
    with pytest.raises(offline.OfflineViolation):
        socket.create_connection(("127.0.0.1", 9))
    with pytest.raises(offline.OfflineViolation):
        socket.getaddrinfo("example.com", 80)


def test_uninstall_restores(guard: None) -> None:
    offline.uninstall_guard()
    assert not offline.is_active()
    with socket.socket() as sock:
        sock.settimeout(0.2)
        assert sock.connect_ex(("127.0.0.1", 9)) != 0  # refused or timed out, but really attempted
    offline.install_guard()


def boom() -> tuple[doctor.Status, str]:
    raise ZeroDivisionError("x")


def test_doctor_report(guard: None) -> None:
    report = doctor.run(
        strict=True,
        checks=[
            ("cable", lambda: doctor.vb_cable_check(lambda: False)),
            ("boom", boom),
            ("env", lambda: doctor.env001_check(lambda: True)),
        ],
    )
    text = report.render()
    assert "VB-Cable not installed — slice 1 step" in text
    assert "ZeroDivisionError" in text
    assert not report.ok
    assert doctor.run(strict=False, checks=[("cable", lambda: doctor.vb_cable_check(lambda: False))]).ok
    assert not doctor.run(strict=True, checks=[("cable", lambda: doctor.vb_cable_check(lambda: False))]).ok
