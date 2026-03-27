#!/usr/bin/env python3.10
from __future__ import annotations

import argparse
import math
import struct
import time

from hexfellow_socketcanfd_tool import (
    decode_abort,
    open_bus,
    sdo_read,
    sdo_write_i8,
    sdo_write_i32,
    sdo_write_u16,
    sdo_write_u32,
    send_nmt,
)

Q21 = 1 << 21


def to_q21(v: float) -> int:
    return int(round(v * Q21))


def main() -> int:
    p = argparse.ArgumentParser(description="HexFellow mode=1 profile-position control (position + velocity)")
    p.add_argument("--channel", default="can0")
    p.add_argument("--node-id", type=int, default=1)
    pos_group = p.add_mutually_exclusive_group(required=True)
    pos_group.add_argument("--pos-rev", type=float)
    pos_group.add_argument("--pos-rad", type=float)
    pos_group.add_argument("--pos-deg", type=float)
    p.add_argument("--vel-rev-s", type=float, default=2.0, help="profile velocity for 0x6081")
    p.add_argument("--seconds", type=float, default=4.0)
    p.add_argument("--timeout-ms", type=int, default=120)
    p.add_argument("--retries", type=int, default=2)
    p.add_argument("--disable-after", action="store_true")
    args = p.parse_args()

    if args.pos_rev is not None:
        target_rev = float(args.pos_rev)
    elif args.pos_rad is not None:
        target_rev = float(args.pos_rad) / (2.0 * math.pi)
    else:
        target_rev = float(args.pos_deg) / 360.0
    vel_rev_s = abs(float(args.vel_rev_s))

    target_q21 = to_q21(target_rev)
    vel_q21 = max(1, to_q21(vel_rev_s))
    node = args.node_id
    timeout_s = max(0.01, args.timeout_ms / 1000.0)

    bus = open_bus(args.channel)
    try:
        send_nmt(bus, 0x01, node)
        time.sleep(0.05)

        rmode = sdo_write_i8(bus, node, 0x6060, 0x00, 1, timeout_s, args.retries)
        if rmode.status != "ok":
            print(f"[err] set mode=1 failed: {rmode.status} abort={decode_abort(rmode.data)}")
            return 1

        for cw in (0x0006, 0x0007, 0x000F):
            r = sdo_write_u16(bus, node, 0x6040, 0x00, cw, timeout_s, args.retries)
            if r.status != "ok":
                print(f"[err] write 6040=0x{cw:04X} failed: {r.status} abort={decode_abort(r.data)}")
                return 1
            time.sleep(0.03)

        # CiA402 Profile Position common objects:
        # 0x6081 profile velocity, 0x607A target position.
        r6081 = sdo_write_u32(bus, node, 0x6081, 0x00, vel_q21, timeout_s, args.retries)
        if r6081.status != "ok":
            print(f"[warn] write 6081 failed: {r6081.status} abort={decode_abort(r6081.data)}")

        r607a = sdo_write_i32(bus, node, 0x607A, 0x00, target_q21, timeout_s, args.retries)
        if r607a.status != "ok":
            print(
                f"[err] write 607A failed: {r607a.status} abort={decode_abort(r607a.data)}; "
                "this firmware may not expose standard mode-1 target object"
            )
            return 1

        # PP(mode=1) op-specific bits:
        # bit4=new set-point, bit5=change set immediately.
        # Many drives require a rising edge on bit4.
        rbase = sdo_write_u16(bus, node, 0x6040, 0x00, 0x002F, timeout_s, args.retries)
        if rbase.status != "ok":
            print(f"[err] set base controlword(0x002F) failed: {rbase.status} abort={decode_abort(rbase.data)}")
            return 1
        time.sleep(0.02)
        rset = sdo_write_u16(bus, node, 0x6040, 0x00, 0x003F, timeout_s, args.retries)
        if rset.status != "ok":
            print(f"[err] trigger set-point(0x003F) failed: {rset.status} abort={decode_abort(rset.data)}")
            return 1
        time.sleep(0.02)
        rclr = sdo_write_u16(bus, node, 0x6040, 0x00, 0x002F, timeout_s, args.retries)
        if rclr.status != "ok":
            print(f"[err] clear set-point(0x002F) failed: {rclr.status} abort={decode_abort(rclr.data)}")
            return 1

        print(
            f"[ok] node={node} mode=1 target_pos={target_rev}rev(q21={target_q21}) "
            f"profile_vel={vel_rev_s}rev/s(q21={vel_q21})"
        )

        end_t = time.monotonic() + args.seconds
        while time.monotonic() < end_t:
            r6061 = sdo_read(bus, node, 0x6061, 0x00, timeout_s, args.retries)
            r6041 = sdo_read(bus, node, 0x6041, 0x00, timeout_s, args.retries)
            r6064 = sdo_read(bus, node, 0x6064, 0x00, timeout_s, args.retries)
            r606c = sdo_read(bus, node, 0x606C, 0x00, timeout_s, args.retries)
            mode_disp = struct.unpack("<b", (r6061.data or b"\x00")[:1])[0] if r6061.status == "ok" else None
            sw = struct.unpack("<H", (r6041.data or b"\x00\x00")[:2])[0] if r6041.status == "ok" else None
            pos_rev = struct.unpack("<i", (r6064.data or b"\x00\x00\x00\x00")[:4])[0] / Q21 if r6064.status == "ok" else None
            vel_rev_s_act = (
                struct.unpack("<i", (r606c.data or b"\x00\x00\x00\x00")[:4])[0] / Q21 if r606c.status == "ok" else None
            )
            target_reached = (sw & (1 << 10)) != 0 if sw is not None else None
            internal_limit = (sw & (1 << 11)) != 0 if sw is not None else None
            print(
                f"[diag] mode={mode_disp} statusword={sw} "
                f"target_reached={target_reached} limit={internal_limit} "
                f"pos={pos_rev}rev vel={vel_rev_s_act}rev/s"
            )
            time.sleep(0.4)

        if args.disable_after:
            _ = sdo_write_u16(bus, node, 0x6040, 0x00, 0x0006, timeout_s, args.retries)
        print("[done] mode-1 move sequence complete")
        return 0
    finally:
        bus.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
