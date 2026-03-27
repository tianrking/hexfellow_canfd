#!/usr/bin/env python3.10
from __future__ import annotations

import argparse
import struct
import time
from dataclasses import dataclass
from typing import Optional

import can


@dataclass
class SdoResult:
    status: str
    data: Optional[bytes]


def open_bus(channel: str) -> can.Bus:
    # SocketCAN channel already configured by `canfd_restart`.
    return can.Bus(interface="socketcan", channel=channel)


def build_sdo_upload(index: int, subindex: int) -> bytes:
    return bytes([0x40, index & 0xFF, (index >> 8) & 0xFF, subindex & 0xFF, 0, 0, 0, 0])


def build_sdo_download_expedited(index: int, subindex: int, payload4: bytes, nbytes: int) -> bytes:
    if len(payload4) != 4:
        raise ValueError("payload4 must be 4 bytes")
    if nbytes not in (1, 2, 4):
        raise ValueError("nbytes must be 1/2/4")
    # ccs=001 (download), e=1, s=1, n=(4-nbytes)
    cmd = 0x23 if nbytes == 4 else (0x2B if nbytes == 2 else 0x2F)
    return bytes([cmd, index & 0xFF, (index >> 8) & 0xFF, subindex & 0xFF]) + payload4


def send_can(bus: can.Bus, can_id: int, data: bytes, is_fd: bool = True) -> None:
    use_fd = bool(is_fd and len(data) > 8)
    msg = can.Message(
        arbitration_id=can_id,
        is_extended_id=False,
        data=data,
        is_fd=use_fd,
        bitrate_switch=use_fd,
    )
    bus.send(msg, timeout=0.1)


def recv_until_id(bus: can.Bus, can_id: int, timeout_s: float) -> Optional[can.Message]:
    end_t = time.monotonic() + timeout_s
    while True:
        left = end_t - time.monotonic()
        if left <= 0:
            return None
        msg = bus.recv(timeout=left)
        if msg is None:
            return None
        if msg.arbitration_id == can_id:
            return msg


def sdo_read(bus: can.Bus, node_id: int, index: int, subindex: int, timeout_s: float, retries: int) -> SdoResult:
    req_id = 0x600 + node_id
    rsp_id = 0x580 + node_id
    req = build_sdo_upload(index, subindex)
    for _ in range(max(1, retries)):
        send_can(bus, req_id, req, is_fd=True)
        rsp = recv_until_id(bus, rsp_id, timeout_s)
        if rsp is None:
            continue
        if len(rsp.data) < 8:
            continue
        cmd = rsp.data[0]
        if cmd == 0x80:
            return SdoResult("abort", bytes(rsp.data[4:8]))
        if cmd in (0x43, 0x4B, 0x4F, 0x47):
            return SdoResult("ok", bytes(rsp.data[4:8]))
        return SdoResult(f"unexpected_cmd_0x{cmd:02X}", bytes(rsp.data))
    return SdoResult("timeout", None)


def sdo_write_u32(
    bus: can.Bus, node_id: int, index: int, subindex: int, value: int, timeout_s: float, retries: int
) -> SdoResult:
    req_id = 0x600 + node_id
    rsp_id = 0x580 + node_id
    payload = struct.pack("<I", value & 0xFFFFFFFF)
    req = build_sdo_download_expedited(index, subindex, payload, 4)
    for _ in range(max(1, retries)):
        send_can(bus, req_id, req, is_fd=True)
        rsp = recv_until_id(bus, rsp_id, timeout_s)
        if rsp is None:
            continue
        if len(rsp.data) < 8:
            continue
        cmd = rsp.data[0]
        if cmd == 0x60:
            return SdoResult("ok", bytes(rsp.data))
        if cmd == 0x80:
            return SdoResult("abort", bytes(rsp.data[4:8]))
        return SdoResult(f"unexpected_cmd_0x{cmd:02X}", bytes(rsp.data))
    return SdoResult("timeout", None)


def sdo_write_i32(
    bus: can.Bus, node_id: int, index: int, subindex: int, value: int, timeout_s: float, retries: int
) -> SdoResult:
    req_id = 0x600 + node_id
    rsp_id = 0x580 + node_id
    payload = struct.pack("<i", int(value))
    req = build_sdo_download_expedited(index, subindex, payload, 4)
    for _ in range(max(1, retries)):
        send_can(bus, req_id, req, is_fd=True)
        rsp = recv_until_id(bus, rsp_id, timeout_s)
        if rsp is None:
            continue
        if len(rsp.data) < 8:
            continue
        cmd = rsp.data[0]
        if cmd == 0x60:
            return SdoResult("ok", bytes(rsp.data))
        if cmd == 0x80:
            return SdoResult("abort", bytes(rsp.data[4:8]))
        return SdoResult(f"unexpected_cmd_0x{cmd:02X}", bytes(rsp.data))
    return SdoResult("timeout", None)


def sdo_write_u16(
    bus: can.Bus, node_id: int, index: int, subindex: int, value: int, timeout_s: float, retries: int
) -> SdoResult:
    req_id = 0x600 + node_id
    rsp_id = 0x580 + node_id
    payload = struct.pack("<H", value & 0xFFFF) + b"\x00\x00"
    req = build_sdo_download_expedited(index, subindex, payload, 2)
    for _ in range(max(1, retries)):
        send_can(bus, req_id, req, is_fd=True)
        rsp = recv_until_id(bus, rsp_id, timeout_s)
        if rsp is None:
            continue
        if len(rsp.data) < 8:
            continue
        cmd = rsp.data[0]
        if cmd == 0x60:
            return SdoResult("ok", bytes(rsp.data))
        if cmd == 0x80:
            return SdoResult("abort", bytes(rsp.data[4:8]))
        return SdoResult(f"unexpected_cmd_0x{cmd:02X}", bytes(rsp.data))
    return SdoResult("timeout", None)


def sdo_write_i8(
    bus: can.Bus, node_id: int, index: int, subindex: int, value: int, timeout_s: float, retries: int
) -> SdoResult:
    req_id = 0x600 + node_id
    rsp_id = 0x580 + node_id
    payload = struct.pack("<b", int(value)) + b"\x00\x00\x00"
    req = build_sdo_download_expedited(index, subindex, payload, 1)
    for _ in range(max(1, retries)):
        send_can(bus, req_id, req, is_fd=True)
        rsp = recv_until_id(bus, rsp_id, timeout_s)
        if rsp is None:
            continue
        if len(rsp.data) < 8:
            continue
        cmd = rsp.data[0]
        if cmd == 0x60:
            return SdoResult("ok", bytes(rsp.data))
        if cmd == 0x80:
            return SdoResult("abort", bytes(rsp.data[4:8]))
        return SdoResult(f"unexpected_cmd_0x{cmd:02X}", bytes(rsp.data))
    return SdoResult("timeout", None)


def send_nmt(bus: can.Bus, command: int, node_id: int) -> None:
    send_can(bus, 0x000, bytes([command & 0xFF, node_id & 0x7F]), is_fd=False)


def decode_abort(abort_code: Optional[bytes]) -> str:
    if not abort_code or len(abort_code) != 4:
        return "None"
    return f"0x{struct.unpack('<I', abort_code)[0]:08X}"


def cmd_scan(args: argparse.Namespace) -> int:
    bus = open_bus(args.channel)
    timeout_s = max(0.01, args.timeout_ms / 1000.0)
    try:
        send_nmt(bus, 0x01, 0)  # operational broadcast
        print("[scan] sent NMT operational broadcast")
        hits = 0
        for node in range(args.start_id, args.end_id + 1):
            r1018 = sdo_read(bus, node, 0x1018, 0x03, timeout_s, args.retries)
            r6076 = sdo_read(bus, node, 0x6076, 0x00, timeout_s, args.retries)
            r2003 = sdo_read(bus, node, 0x2003, 0x07, timeout_s, args.retries)
            r1000 = sdo_read(bus, node, 0x1000, 0x00, timeout_s, args.retries)
            if "ok" in (r1018.status, r6076.status, r2003.status, r1000.status):
                hits += 1
                sw_ver = struct.unpack("<I", r1018.data)[0] if r1018.data else None
                peak_torque = struct.unpack("<f", r6076.data)[0] if r6076.data else None
                kp_kd_scale = struct.unpack("<f", r2003.data)[0] if r2003.data else None
                dev_type = struct.unpack("<I", r1000.data)[0] if r1000.data else None
                print(
                    f"[hit] node={node:03d} sw_ver={sw_ver} peak_torque={peak_torque} "
                    f"kp_kd_scale={kp_kd_scale} dev_type={dev_type}"
                )
            else:
                print(
                    f"[miss] node={node:03d} "
                    f"1018:03={r1018.status} 6076:00={r6076.status} "
                    f"2003:07={r2003.status} 1000:00={r1000.status}"
                )
        print(f"[scan] done hits={hits}")
        return 0
    finally:
        bus.shutdown()


def cmd_monitor(args: argparse.Namespace) -> int:
    bus = open_bus(args.channel)
    end_t = time.monotonic() + args.seconds
    print(f"[monitor] sniffing on {args.channel} for {args.seconds:.1f}s")
    print("[monitor] parse TPDO1/TPDO2/Heartbeat by CANopen base IDs")
    try:
        while time.monotonic() < end_t:
            msg = bus.recv(timeout=0.2)
            if msg is None:
                continue
            arb = msg.arbitration_id
            node = arb & 0x7F
            data = bytes(msg.data)
            if 0x180 <= arb <= 0x1FF and len(data) >= 12:
                pos = struct.unpack("<f", data[0:4])[0]
                ts_us = struct.unpack("<I", data[4:8])[0]
                tau_permille = struct.unpack("<h", data[8:10])[0]
                err = struct.unpack("<H", data[10:12])[0]
                print(
                    f"[TPDO1] node={node:03d} pos_rev={pos:.5f} ts_us={ts_us} "
                    f"tau_permille={tau_permille} err=0x{err:04X}"
                )
            elif 0x280 <= arb <= 0x2FF and len(data) >= 8:
                status = struct.unpack("<H", data[0:2])[0]
                drv_t = struct.unpack("<h", data[2:4])[0] / 10.0
                mot_t = struct.unpack("<h", data[4:6])[0] / 10.0
                ctrl = struct.unpack("<H", data[6:8])[0]
                err = struct.unpack("<H", data[8:10])[0] if len(data) >= 10 else (None,)
                print(
                    f"[TPDO2] node={node:03d} status=0x{status:04X} drv_t={drv_t:.1f} "
                    f"mot_t={mot_t:.1f} ctrl=0x{ctrl:04X} err={err[0]}"
                )
            elif 0x700 <= arb <= 0x77F and len(data) >= 1:
                print(f"[HB] node={node:03d} state=0x{data[0]:02X}")
    finally:
        bus.shutdown()
    return 0


def cmd_cia402_enable(args: argparse.Namespace) -> int:
    bus = open_bus(args.channel)
    timeout_s = max(0.01, args.timeout_ms / 1000.0)
    node = args.node_id
    try:
        send_nmt(bus, 0x01, node)  # start node
        time.sleep(0.05)
        # Mode of operation: CSP(8), CSV(9), CST(10) etc. keep optional.
        if args.mode is not None:
            rmode = sdo_write_u16(bus, node, 0x6060, 0x00, args.mode & 0xFF, timeout_s, args.retries)
            if rmode.status != "ok":
                print(f"[warn] write 6060 failed: {rmode.status} abort={decode_abort(rmode.data)}")
        seq = [0x0006, 0x0007, 0x000F]
        for cw in seq:
            r = sdo_write_u16(bus, node, 0x6040, 0x00, cw, timeout_s, args.retries)
            if r.status != "ok":
                print(f"[err] write 6040=0x{cw:04X} failed: {r.status} abort={decode_abort(r.data)}")
                return 1
            print(f"[ok] 6040 <- 0x{cw:04X}")
            time.sleep(0.05)
        print(f"[done] node {node} CiA402 enable sequence sent")
        return 0
    finally:
        bus.shutdown()


def cmd_sdo_read(args: argparse.Namespace) -> int:
    bus = open_bus(args.channel)
    timeout_s = max(0.01, args.timeout_ms / 1000.0)
    try:
        r = sdo_read(bus, args.node_id, args.index, args.subindex, timeout_s, args.retries)
        if r.status == "ok":
            raw = r.data or b""
            print(f"[ok] raw={raw.hex()} u32={struct.unpack('<I', raw)[0]} f32={struct.unpack('<f', raw)[0]}")
            return 0
        print(f"[err] {r.status} abort={decode_abort(r.data)}")
        return 1
    finally:
        bus.shutdown()


def cmd_sdo_write_u32(args: argparse.Namespace) -> int:
    bus = open_bus(args.channel)
    timeout_s = max(0.01, args.timeout_ms / 1000.0)
    try:
        r = sdo_write_u32(bus, args.node_id, args.index, args.subindex, args.value, timeout_s, args.retries)
        if r.status == "ok":
            print("[ok] write success")
            return 0
        print(f"[err] {r.status} abort={decode_abort(r.data)}")
        return 1
    finally:
        bus.shutdown()


def cmd_spin(args: argparse.Namespace) -> int:
    bus = open_bus(args.channel)
    timeout_s = max(0.01, args.timeout_ms / 1000.0)
    node = args.node_id
    try:
        send_nmt(bus, 0x01, node)  # start remote node
        time.sleep(0.05)

        # CiA402 mode: 3(profile velocity) or 9(cyclic synchronous velocity)
        r = sdo_write_i8(bus, node, 0x6060, 0x00, args.mode, timeout_s, args.retries)
        if r.status != "ok":
            print(f"[err] write 6060(mode={args.mode}) failed: {r.status} abort={decode_abort(r.data)}")
            return 1

        for cw in (0x0006, 0x0007, 0x000F):
            rcw = sdo_write_u16(bus, node, 0x6040, 0x00, cw, timeout_s, args.retries)
            if rcw.status != "ok":
                print(f"[err] write 6040=0x{cw:04X} failed: {rcw.status} abort={decode_abort(rcw.data)}")
                return 1
            time.sleep(0.03)

        rvel = sdo_write_i32(bus, node, 0x60FF, 0x00, args.velocity, timeout_s, args.retries)
        if rvel.status != "ok":
            print(f"[err] write 60FF failed: {rvel.status} abort={decode_abort(rvel.data)}")
            return 1
        # Read back status/mode/actual velocity for quick diagnosis.
        r6041 = sdo_read(bus, node, 0x6041, 0x00, timeout_s, args.retries)
        r6061 = sdo_read(bus, node, 0x6061, 0x00, timeout_s, args.retries)
        r606c = sdo_read(bus, node, 0x606C, 0x00, timeout_s, args.retries)
        sw = struct.unpack("<H", (r6041.data or b"\x00\x00\x00\x00")[:2])[0] if r6041.status == "ok" else None
        mode_disp = struct.unpack("<b", (r6061.data or b"\x00")[:1])[0] if r6061.status == "ok" else None
        vel_act = struct.unpack("<i", (r606c.data or b"\x00\x00\x00\x00")[:4])[0] if r606c.status == "ok" else None
        print(
            f"[ok] node={node} mode={args.mode} target_vel={args.velocity} run={args.seconds:.2f}s "
            f"statusword={sw} mode_display={mode_disp} vel_actual={vel_act}"
        )
        time.sleep(args.seconds)

        # Stop
        _ = sdo_write_i32(bus, node, 0x60FF, 0x00, 0, timeout_s, args.retries)
        if args.disable_after:
            _ = sdo_write_u16(bus, node, 0x6040, 0x00, 0x0006, timeout_s, args.retries)
        print("[done] velocity set to 0")
        return 0
    finally:
        bus.shutdown()


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="HexFellow CAN-FD/CANopen scan + basic control tool (SocketCAN)")
    p.add_argument("--channel", default="can0")
    sub = p.add_subparsers(dest="cmd", required=True)

    ps = sub.add_parser("scan", help="scan node IDs via SDO")
    ps.add_argument("--start-id", type=int, default=1)
    ps.add_argument("--end-id", type=int, default=32)
    ps.add_argument("--timeout-ms", type=int, default=120)
    ps.add_argument("--retries", type=int, default=2)
    ps.set_defaults(func=cmd_scan)

    pm = sub.add_parser("monitor", help="passive TPDO/heartbeat monitor")
    pm.add_argument("--seconds", type=float, default=5.0)
    pm.set_defaults(func=cmd_monitor)

    pe = sub.add_parser("cia402-enable", help="send CiA402 enable sequence")
    pe.add_argument("--node-id", type=int, required=True)
    pe.add_argument("--mode", type=int, default=None, help="optional 6060 mode value")
    pe.add_argument("--timeout-ms", type=int, default=120)
    pe.add_argument("--retries", type=int, default=2)
    pe.set_defaults(func=cmd_cia402_enable)

    pr = sub.add_parser("sdo-read", help="read one object")
    pr.add_argument("--node-id", type=int, required=True)
    pr.add_argument("--index", type=lambda x: int(x, 0), required=True)
    pr.add_argument("--subindex", type=lambda x: int(x, 0), required=True)
    pr.add_argument("--timeout-ms", type=int, default=120)
    pr.add_argument("--retries", type=int, default=2)
    pr.set_defaults(func=cmd_sdo_read)

    pw = sub.add_parser("sdo-write-u32", help="write one object as u32")
    pw.add_argument("--node-id", type=int, required=True)
    pw.add_argument("--index", type=lambda x: int(x, 0), required=True)
    pw.add_argument("--subindex", type=lambda x: int(x, 0), required=True)
    pw.add_argument("--value", type=lambda x: int(x, 0), required=True)
    pw.add_argument("--timeout-ms", type=int, default=120)
    pw.add_argument("--retries", type=int, default=2)
    pw.set_defaults(func=cmd_sdo_write_u32)

    pspin = sub.add_parser("spin", help="rotate motor by CiA402 profile-velocity mode")
    pspin.add_argument("--node-id", type=int, required=True)
    pspin.add_argument("--mode", type=int, default=3, help="CiA402 mode (3=PV, 9=CSV)")
    pspin.add_argument("--velocity", type=int, required=True, help="target value for object 0x60FF (int32)")
    pspin.add_argument("--seconds", type=float, default=2.0)
    pspin.add_argument("--timeout-ms", type=int, default=120)
    pspin.add_argument("--retries", type=int, default=2)
    pspin.add_argument("--disable-after", action="store_true", help="send 6040=0x0006 after stop")
    pspin.set_defaults(func=cmd_spin)
    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
