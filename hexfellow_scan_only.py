#!/usr/bin/env python3.10
from __future__ import annotations

import argparse

from hexfellow_socketcanfd_tool import cmd_scan


def main() -> int:
    p = argparse.ArgumentParser(description="HexFellow scan only (CANopen SDO)")
    p.add_argument("--channel", default="can0")
    p.add_argument("--start-id", type=int, default=1)
    p.add_argument("--end-id", type=int, default=32)
    p.add_argument("--timeout-ms", type=int, default=120)
    p.add_argument("--retries", type=int, default=2)
    args = p.parse_args()
    return cmd_scan(args)


if __name__ == "__main__":
    raise SystemExit(main())

