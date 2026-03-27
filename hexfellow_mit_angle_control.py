#!/usr/bin/env python3.10
from __future__ import annotations

import argparse
import struct
import time
import math

from hexfellow_socketcanfd_tool import (
    decode_abort,
    open_bus,
    sdo_read,
    sdo_write_i8,
    sdo_write_i32,
    sdo_write_u16,
    send_nmt,
)

Q21 = 1 << 21


def to_q21(v: float) -> int:
    return int(round(v * Q21))


def from_q21(v: int) -> float:
    return float(v) / float(Q21)


def main() -> int:
    p = argparse.ArgumentParser(description="HexFellow MIT angle control (mode=5, object 0x2003)")
    p.add_argument("--channel", default="can0")
    p.add_argument("--node-id", type=int, default=1)
    pos_group = p.add_mutually_exclusive_group(required=True)
    pos_group.add_argument("--pos-rev", type=float, help="MIT target position, unit: Rev")
    pos_group.add_argument("--pos-rad", type=float, help="MIT target position, unit: rad")
    pos_group.add_argument("--pos-deg", type=float, help="MIT target position, unit: degree")
    p.add_argument("--vel-rev-s", type=float, default=0.0, help="MIT target velocity, unit: Rev/s")
    p.add_argument("--tau-nm", type=float, default=0.0, help="MIT target torque, unit: Nm")
    p.add_argument("--kp", type=int, default=1000, help="MIT KP, range 0..10000")
    p.add_argument("--kd", type=int, default=100, help="MIT KD, range 0..10000")
    p.add_argument("--limit-permille", type=int, default=1000, help="MIT KP/KD output torque limit, 0..1000")
    p.add_argument("--hold-seconds", type=float, default=2.0)
    p.add_argument("--repeat-hz", type=float, default=20.0)
    p.add_argument("--timeout-ms", type=int, default=120)
    p.add_argument("--retries", type=int, default=2)
    p.add_argument("--disable-after", action="store_true")
    args = p.parse_args()

    if not (0 <= args.kp <= 10000 and 0 <= args.kd <= 10000 and 0 <= args.limit_permille <= 1000):
        raise SystemExit("kp/kd/limit-permille out of range")

    if args.pos_rev is not None:
        pos_rev = float(args.pos_rev)
    elif args.pos_rad is not None:
        pos_rev = float(args.pos_rad) / (2.0 * math.pi)
    else:
        pos_rev = float(args.pos_deg) / 360.0

    node = args.node_id
    timeout_s = max(0.01, args.timeout_ms / 1000.0)
    period = 1.0 / max(1.0, args.repeat_hz)

    pos_q21 = to_q21(pos_rev)
    vel_q21 = to_q21(args.vel_rev_s)
    tau_q21 = to_q21(args.tau_nm)

    bus = open_bus(args.channel)
    try:
        send_nmt(bus, 0x01, node)
        time.sleep(0.05)

        rmode = sdo_write_i8(bus, node, 0x6060, 0x00, 5, timeout_s, args.retries)
        if rmode.status != "ok":
            print(f"[err] set mode=5 failed: {rmode.status} abort={decode_abort(rmode.data)}")
            return 1

        for cw in (0x0006, 0x0007, 0x000F):
            r = sdo_write_u16(bus, node, 0x6040, 0x00, cw, timeout_s, args.retries)
            if r.status != "ok":
                print(f"[err] write 6040=0x{cw:04X} failed: {r.status} abort={decode_abort(r.data)}")
                return 1
            time.sleep(0.03)

        print(
            "[ok] MIT start "
            f"node={node} pos={pos_rev}rev vel={args.vel_rev_s}rev/s tau={args.tau_nm}Nm "
            f"kp={args.kp} kd={args.kd} limit={args.limit_permille}"
        )

        start_t = time.monotonic()
        next_diag = start_t + 0.5
        while True:
            now = time.monotonic()
            if now - start_t >= args.hold_seconds:
                break

            for subidx, val in ((0x01, pos_q21), (0x02, vel_q21), (0x03, tau_q21)):
                rr = sdo_write_i32(bus, node, 0x2003, subidx, val, timeout_s, args.retries)
                if rr.status != "ok":
                    print(f"[err] write 2003:{subidx:02X} failed: {rr.status} abort={decode_abort(rr.data)}")
                    return 1

            for subidx, val in ((0x04, args.kp), (0x05, args.kd), (0x06, args.limit_permille)):
                rr = sdo_write_u16(bus, node, 0x2003, subidx, val, timeout_s, args.retries)
                if rr.status != "ok":
                    print(f"[err] write 2003:{subidx:02X} failed: {rr.status} abort={decode_abort(rr.data)}")
                    return 1

            if now >= next_diag:
                r_mode_disp = sdo_read(bus, node, 0x6061, 0x00, timeout_s, args.retries)
                r_pos = sdo_read(bus, node, 0x6064, 0x00, timeout_s, args.retries)
                r_vel = sdo_read(bus, node, 0x606C, 0x00, timeout_s, args.retries)
                r_tau = sdo_read(bus, node, 0x6077, 0x00, timeout_s, args.retries)
                r_peak = sdo_read(bus, node, 0x6076, 0x00, timeout_s, args.retries)

                mode_disp = struct.unpack("<b", (r_mode_disp.data or b"\x00")[:1])[0] if r_mode_disp.status == "ok" else None
                pos_act = from_q21(struct.unpack("<i", (r_pos.data or b"\x00\x00\x00\x00")[:4])[0]) if r_pos.status == "ok" else None
                vel_act = from_q21(struct.unpack("<i", (r_vel.data or b"\x00\x00\x00\x00")[:4])[0]) if r_vel.status == "ok" else None
                tau_permille = struct.unpack("<h", (r_tau.data or b"\x00\x00")[:2])[0] if r_tau.status == "ok" else None
                peak_mnm = struct.unpack("<I", (r_peak.data or b"\x00\x00\x00\x00")[:4])[0] if r_peak.status == "ok" else None
                tau_nm = None
                if tau_permille is not None and peak_mnm not in (None, 0):
                    tau_nm = (tau_permille / 1000.0) * (peak_mnm / 1000.0)

                print(
                    f"[diag] mode={mode_disp} pos={pos_act}rev vel={vel_act}rev/s "
                    f"tau_permille={tau_permille} tau_nm={tau_nm}"
                )
                next_diag += 0.5

            sleep_s = period - (time.monotonic() - now)
            if sleep_s > 0:
                time.sleep(sleep_s)

        # graceful release
        _ = sdo_write_i32(bus, node, 0x2003, 0x02, 0, timeout_s, args.retries)
        _ = sdo_write_i32(bus, node, 0x2003, 0x03, 0, timeout_s, args.retries)
        if args.disable_after:
            _ = sdo_write_u16(bus, node, 0x6040, 0x00, 0x0006, timeout_s, args.retries)
        print("[done] MIT hold complete")
        return 0
    finally:
        bus.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
