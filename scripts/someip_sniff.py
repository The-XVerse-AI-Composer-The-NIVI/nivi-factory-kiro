#!/usr/bin/env python3
"""NIVI Factory v0.17 (constitution v1.5 rule 3b): passive SOME/IP + SOME/IP-SD sniffer, stdlib only.

Runs INSIDE a sidecar container that shares the network namespace of the ECU under test
(`docker run --network container:<ecu> --cap-add NET_RAW python:3.12-alpine python3 -u someip_sniff.py …`), so it sees
every SOME/IP packet the ECU sends or receives (SD multicast and unicast events). Started by `xvbench.py sniff`.

  someip_sniff.py [--iface eth0] [--seconds N] [--max N] [--payload-bytes 16]

Output: one JSON object per SOME/IP message on stdout, e.g.
  {"t": 1794310476.266, "src": "172.31.42.2:30490", "dst": "224.244.224.245:30490", "proto": "udp",
   "kind": "event", "service": "0x0bbb", "method": "0x7850", "len": 9, "msg_type": "NOTIFICATION",
   "client": "0x0000", "session": "0x0001", "payload": "01"}
  {"t": …, "kind": "sd", "entries": [{"type": "OFFER", "service": "0x0bbb", "instance": "0x0001", "major": 1,
   "ttl": 3, "minor": 0}, {"type": "SUBSCRIBE_ACK", "service": "0x0bbb", "instance": "0x0001", "major": 1,
   "eventgroup": "0x0001", "ttl": 3}]}
Event IDs are the method field (>= 0x8000 for events). A StopOffer is OFFER with ttl 0 (type "STOP_OFFER"), a NACK is
SUBSCRIBE_ACK with ttl 0 ("SUBSCRIBE_NACK"), a StopSubscribe is SUBSCRIBE with ttl 0 ("STOP_SUBSCRIBE")."""
import argparse
import json
import socket
import struct
import sys
import time

MSG_TYPES = {0x00: "REQUEST", 0x01: "REQUEST_NO_RETURN", 0x02: "NOTIFICATION", 0x80: "RESPONSE", 0x81: "ERROR",
             0x20: "TP_REQUEST", 0x22: "TP_NOTIFICATION"}
SD_SERVICE, SD_METHOD = 0xFFFF, 0x8100
ETH_P_ALL = 0x0003


def ip4(b):
    return ".".join(str(x) for x in b)


def sd_entries(p):
    """Parse the entries array of an SD payload (after the 4-byte flags/reserved)."""
    if len(p) < 8:
        return []
    n = struct.unpack("!I", p[4:8])[0]
    out, off = [], 8
    while off + 16 <= 8 + n and off + 16 <= len(p):
        e = p[off:off + 16]
        typ, _i1, _i2, _no = e[0], e[1], e[2], e[3]
        svc, inst = struct.unpack("!HH", e[4:8])
        major = e[8]
        ttl = int.from_bytes(e[9:12], "big")
        d = {"service": f"0x{svc:04x}", "instance": f"0x{inst:04x}", "major": major, "ttl": ttl}
        if typ in (0x00, 0x01):
            d["minor"] = struct.unpack("!I", e[12:16])[0]
            d["type"] = "FIND" if typ == 0x00 else ("STOP_OFFER" if ttl == 0 else "OFFER")
        elif typ in (0x06, 0x07):
            d["eventgroup"] = f"0x{struct.unpack('!H', e[14:16])[0]:04x}"
            d["counter"] = e[13] & 0x0F
            d["type"] = (("STOP_SUBSCRIBE" if ttl == 0 else "SUBSCRIBE") if typ == 0x06 else
                         ("SUBSCRIBE_NACK" if ttl == 0 else "SUBSCRIBE_ACK"))
        else:
            d["type"] = f"0x{typ:02x}"
        out.append(d)
        off += 16
    return out


def someip_msgs(data, pay_n):
    """Yield the SOME/IP messages in a UDP datagram or a TCP segment that starts at a message boundary."""
    off = 0
    while off + 16 <= len(data):
        svc, meth, length = struct.unpack("!HHI", data[off:off + 8])
        if length < 8 or off + 8 + length > len(data) + 0:     # truncated or not a SOME/IP boundary
            if length < 8:
                return
        client, session = struct.unpack("!HH", data[off + 8:off + 12])
        pver, iver, mtype, rcode = data[off + 12:off + 16]
        if pver != 0x01:                      # protocol version 1 only; anything else is not SOME/IP
            return
        body = data[off + 16:off + 8 + length]
        m = {"service": f"0x{svc:04x}", "method": f"0x{meth:04x}", "len": length - 8, "client": f"0x{client:04x}",
             "session": f"0x{session:04x}", "iface_ver": iver, "msg_type": MSG_TYPES.get(mtype, f"0x{mtype:02x}"),
             "return_code": rcode}
        if svc == SD_SERVICE and meth == SD_METHOD:
            m["kind"], m["entries"] = "sd", sd_entries(body)
        else:
            m["kind"] = "event" if meth & 0x8000 else "method"
            if pay_n:
                m["payload"] = body[:pay_n].hex()
        yield m
        off += 8 + length


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--iface", default="eth0")
    ap.add_argument("--seconds", type=float, default=30)
    ap.add_argument("--max", type=int, default=200000, help="stop after this many messages")
    ap.add_argument("--payload-bytes", type=int, default=16)
    a = ap.parse_args()
    s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.ntohs(ETH_P_ALL))
    s.bind((a.iface, 0))
    s.settimeout(0.5)
    end, n = time.time() + a.seconds, 0
    print(json.dumps({"t": time.time(), "kind": "start", "iface": a.iface, "seconds": a.seconds}), flush=True)
    while time.time() < end and n < a.max:
        try:
            pkt, addr = s.recvfrom(65535)
        except socket.timeout:
            continue
        if addr[2] == socket.PACKET_OUTGOING and False:
            pass
        t = time.time()
        if len(pkt) < 34 or pkt[12:14] != b"\x08\x00":            # IPv4 only
            continue
        ihl = (pkt[14] & 0x0F) * 4
        proto = pkt[23]
        src, dst = ip4(pkt[26:30]), ip4(pkt[30:34])
        l4 = 14 + ihl
        if proto == 17 and len(pkt) >= l4 + 8:
            sp, dp = struct.unpack("!HH", pkt[l4:l4 + 4])
            data, pname = pkt[l4 + 8:], "udp"
        elif proto == 6 and len(pkt) >= l4 + 20:
            sp, dp = struct.unpack("!HH", pkt[l4:l4 + 4])
            data, pname = pkt[l4 + ((pkt[l4 + 12] >> 4) * 4):], "tcp"
        else:
            continue
        try:
            for m in someip_msgs(data, a.payload_bytes):
                m.update({"t": round(t, 6), "src": f"{src}:{sp}", "dst": f"{dst}:{dp}", "proto": pname})
                print(json.dumps(m), flush=True)
                n += 1
        except (struct.error, IndexError, ValueError):
            continue
    print(json.dumps({"t": time.time(), "kind": "end", "messages": n}), flush=True)


if __name__ == "__main__":
    try:
        main()
    except BrokenPipeError:
        sys.exit(0)
