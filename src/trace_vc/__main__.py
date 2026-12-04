"""``python -m trace_vc``: the app entry point."""

from __future__ import annotations

import sys

from trace_vc.app.main import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
