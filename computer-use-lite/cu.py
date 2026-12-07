#!/usr/bin/env python
"""Entry point so `python cu.py <verb>` works without `-m`."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cu.__main__ import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
