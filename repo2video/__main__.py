"""Allow running the CLI via `python -m repo2video`."""

from __future__ import annotations

import importlib
import sys

if __name__ == "__main__":
    cli_mod = importlib.import_module("repo2video.cli")
    raise SystemExit(int(cli_mod.main(sys.argv[1:])))
