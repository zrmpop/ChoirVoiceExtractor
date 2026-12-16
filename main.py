#!/usr/bin/env python3
from __future__ import annotations

import sys

from choirvoice.cli import main as cli_main


def run() -> int:
    args = sys.argv[1:]
    if not args or args[0] == "--gui":
        from choirvoice.gui import launch_gui

        launch_gui()
        return 0
    return cli_main(args)


if __name__ == "__main__":
    raise SystemExit(run())
