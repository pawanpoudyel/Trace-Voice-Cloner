from __future__ import annotations

import pytest

from trace_vc.infer.gpu import check_gpu


@pytest.mark.gpu
def test_cuda_and_fp16_available() -> None:
    report = check_gpu()
    assert report.cuda_available, report.error
    assert report.error is None
    assert report.fp16_ok
    assert report.vram_gib > 4
