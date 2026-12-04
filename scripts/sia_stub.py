#!/usr/bin/env python3
"""NIVI System Integration Architect (P-006): contract stand-ins for an ECU that does not exist yet (or must not be
disturbed). Generated from the interface contract, never hand-written per feature; stdlib only on the SOME/IP side, so
it runs in `python:3.12-alpine` on any bench network (no vsomeip build).

  sia_stub.py someip --service 0x0BB8 --instance 1 --major 0 --port 30602 --ip <own ip>
                     --event 0x8001:30600:float32=42.5 [--event ...] [--sd-group 224.244.224.245] [--sd-port 30490]
                     [--hz 10] [--seconds 60]
        OfferService every 1 s on the SD group; answers SubscribeEventgroup with SubscribeEventgroupAck (or NACK when
        the eventgroup or the major is not offered: the D4 behaviour of vsomeip, so a wrong subscriber is visible);
        sends each event (id:eventgroup:type=value) to every subscriber at --hz. One JSON line per SD exchange.
  sia_stub.py zenoh --pub key=value@hz [--pub ...] [--sub key ...] [--connect tcp/127.0.0.1:17447] [--seconds 30]
        a Zenoh producer / consumer stand-in (prints one JSON line per received sample).
  sia_stub.py encode-offer|encode-event ...   (tests: the bytes the stub sends, parsed by someip_sniff.py)

Types: float32 | float64 | uint8 | uint16 | uint32 | int32 | bool (big endian, SOME/IP default byte order).
"""
import argparse
import json
import socket
import struct
import sys
import threading
import time

SD_SERVICE, SD_METHOD = 0xFFFF, 0x8100
TYPES = {"float32": "!f", "float64": "!d", "uint8": "!B", "uint16": "!H", "uint32": "!I", "int32": "!i", "bool": "!B"}


def header(service, method, payload_len, client=0, session=1, mtype=0x02, iface=1):
    """SOME/IP header (16 bytes): length covers request id .. payload."""
    return struct.pack("!HHIHHBBBB", service, method, payload_len + 8, client, session, 0x01, iface, mtype, 0x00)


def sd_message(entries, options=b"", session=1, reboot=True):
    """An SD message: flags (reboot, unicast) + entries array + options array."""
    flags = (0x80 if reboot else 0) | 0x40
    body = struct.pack("!B3x", flags) + struct.pack("!I", len(entries)) + entries + struct.pack("!I", len(options)) + options
    return header(SD_SERVICE, SD_METHOD, len(body), session=session) + body


def ipv4_option(ip, port, proto=0x11):
    """IPv4 endpoint option (type 0x04, length 9)."""
    return struct.pack("!HBB", 9, 0x04, 0) + socket.inet_aton(ip) + struct.pack("!BBH", 0, proto, port)


def offer_entry(service, instance, major, minor=0, ttl=3, opt_index=0, n_opts=1):
    return struct.pack("!BBBB", 0x01, opt_index, 0, (n_opts << 4)) + struct.pack("!HH", service, instance) + \
        bytes([major]) + ttl.to_bytes(3, "big") + struct.pack("!I", minor)


def ack_entry(service, instance, major, eventgroup, ttl=3, counter=0):
    """SubscribeEventgroupAck (type 0x07); ttl 0 = NACK."""
    return struct.pack("!BBBB", 0x07, 0, 0, 0) + struct.pack("!HH", service, instance) + bytes([major]) + \
        ttl.to_bytes(3, "big") + struct.pack("!BBH", 0, counter & 0x0F, eventgroup)


def offer_packet(service, instance, major, ip, port, session=1):
    return sd_message(offer_entry(service, instance, major), ipv4_option(ip, port), session=session)


def event_packet(service, event, typ, value, session=1):
    v = bool(str(value).lower() in ("1", "true")) if typ == "bool" else (float(value) if typ.startswith("float") else int(value))
    pay = struct.pack(TYPES[typ], v)
    return header(service, event, len(pay), session=session) + pay


def parse_subscribes(data):
    """SubscribeEventgroup entries (type 0x06) of an SD datagram + the first IPv4 endpoint option."""
    if len(data) < 28 or struct.unpack("!HH", data[:4]) != (SD_SERVICE, SD_METHOD):
        return [], None
    body = data[16:]
    n = struct.unpack("!I", body[4:8])[0]
    ents, off = [], 8
    while off + 16 <= 8 + n:
        e = body[off:off + 16]
        if e[0] == 0x06:
            svc, inst = struct.unpack("!HH", e[4:8])
            ents.append({"service": svc, "instance": inst, "major": e[8], "ttl": int.from_bytes(e[9:12], "big"),
                         "counter": e[13] & 0x0F, "eventgroup": struct.unpack("!H", e[14:16])[0]})
        off += 16
    ep, ooff = None, 8 + n
    if len(body) >= ooff + 4:
        olen = struct.unpack("!I", body[ooff:ooff + 4])[0]
        o, end = ooff + 4, ooff + 4 + olen
        while o + 3 <= end and o + 3 <= len(body):
            ln, typ = struct.unpack("!HB", body[o:o + 3])
            if typ == 0x04 and ln == 9:
                ep = (socket.inet_ntoa(body[o + 4:o + 8]), struct.unpack("!H", body[o + 10:o + 12])[0])
                break
            o += 3 + ln
    return ents, ep


def say(**kw):
    print(json.dumps({"t": round(time.time(), 3), **kw}), flush=True)


def run_someip(a):
    svc, inst = int(a.service, 0), int(a.instance, 0)
    events = []
    for e in a.event:
        ids, val = e.split("=", 1)
        eid, eg, typ = ids.split(":")
        events.append((int(eid, 0), int(eg, 0), typ, val))
    groups = {eg for _, eg, _, _ in events}
    sd = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    sd.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sd.bind(("", a.sd_port))
    sd.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton(a.sd_group) + socket.inet_aton(a.ip))
    sd.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(a.ip))
    sd.settimeout(0.2)
    ev = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    ev.bind((a.ip, a.port))
    subs, lock, end, sess = {}, threading.Lock(), time.time() + a.seconds, [1]

    def offers():
        while time.time() < end:
            sess[0] += 1
            sd.sendto(offer_packet(svc, inst, a.major, a.ip, a.port, sess[0]), (a.sd_group, a.sd_port))
            time.sleep(1.0)

    def notify():
        while time.time() < end:
            with lock:
                targets = dict(subs)
            for (eg, ep) in targets:
                for eid, g, typ, val in events:
                    if g == eg:
                        ev.sendto(event_packet(svc, eid, typ, val), ep)
            time.sleep(1.0 / max(a.hz, 0.1))

    say(kind="start", service=f"0x{svc:04x}", instance=inst, major=a.major, ip=a.ip, port=a.port,
        eventgroups=sorted(groups))
    threading.Thread(target=offers, daemon=True).start()
    threading.Thread(target=notify, daemon=True).start()
    while time.time() < end:
        try:
            data, src = sd.recvfrom(65535)
        except socket.timeout:
            continue
        ents, ep = parse_subscribes(data)
        for s in ents:
            if s["service"] != svc:
                continue
            ok = s["instance"] in (inst, 0xFFFF) and s["major"] == a.major and s["eventgroup"] in groups and s["ttl"] > 0
            reply = sd_message(ack_entry(svc, inst, a.major, s["eventgroup"], ttl=3 if ok else 0, counter=s["counter"]))
            sd.sendto(reply, src)
            if ok and ep:
                with lock:
                    subs[(s["eventgroup"], ep)] = time.time()
            say(kind="subscribe", src=f"{src[0]}:{src[1]}", eventgroup=s["eventgroup"], major=s["major"],
                verdict="ACK" if ok else "NACK", reason="" if ok else
                ("major" if s["major"] != a.major else "eventgroup" if s["eventgroup"] not in groups else "ttl/instance"))
    say(kind="end", subscribers=len(subs))


def run_zenoh(a):
    sys.path.insert(0, __file__.rsplit("/", 1)[0])
    import liverun_drive as ld
    s = ld.zenoh_open(a.connect) if a.connect else ld.zenoh_open()
    pubs = []
    for p in a.pub:
        kv, hz = (p.rsplit("@", 1) + ["10"])[:2]
        k, v = kv.split("=", 1)
        pubs.append((k, v, float(hz)))
    for k in a.sub:
        s.declare_subscriber(k, lambda m: say(kind="sample", key=str(m.key_expr), value=m.payload.to_string()[:80]))
    end, nxt = time.time() + a.seconds, {k: 0.0 for k, _, _ in pubs}
    say(kind="start", pub=[k for k, _, _ in pubs], sub=a.sub)
    while time.time() < end:
        now = time.time()
        for k, v, hz in pubs:
            if now >= nxt[k]:
                s.put(k, v)
                nxt[k] = now + 1.0 / max(hz, 0.1)
        time.sleep(0.01)
    say(kind="end")
    import os
    os._exit(0)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    s = sp.add_parser("someip")
    s.add_argument("--service", required=True)
    s.add_argument("--instance", default="1")
    s.add_argument("--major", type=int, default=0)
    s.add_argument("--port", type=int, required=True)
    s.add_argument("--ip", required=True)
    s.add_argument("--event", action="append", default=[], help="id:eventgroup:type=value")
    s.add_argument("--sd-group", default="224.244.224.245")
    s.add_argument("--sd-port", type=int, default=30490)
    s.add_argument("--hz", type=float, default=10)
    s.add_argument("--seconds", type=float, default=60)
    z = sp.add_parser("zenoh")
    z.add_argument("--pub", action="append", default=[], help="key=value@hz")
    z.add_argument("--sub", action="append", default=[])
    z.add_argument("--connect")
    z.add_argument("--seconds", type=float, default=30)
    eo = sp.add_parser("encode-offer")
    for k in ("service", "instance", "ip"):
        eo.add_argument(f"--{k}", required=True)
    eo.add_argument("--major", type=int, default=0)
    eo.add_argument("--port", type=int, required=True)
    ee = sp.add_parser("encode-event")
    ee.add_argument("--service", required=True)
    ee.add_argument("--event", required=True)
    ee.add_argument("--type", required=True, choices=sorted(TYPES))
    ee.add_argument("--value", required=True)
    a = ap.parse_args()
    if a.cmd == "someip":
        run_someip(a)
    elif a.cmd == "zenoh":
        run_zenoh(a)
    elif a.cmd == "encode-offer":
        print(offer_packet(int(a.service, 0), int(a.instance, 0), a.major, a.ip, a.port).hex())
    else:
        print(event_packet(int(a.service, 0), int(a.event, 0), a.type, a.value).hex())


if __name__ == "__main__":
    main()
