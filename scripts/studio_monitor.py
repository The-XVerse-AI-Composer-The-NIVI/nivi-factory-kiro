"""NIVI Factory v0.21: passive measurement of a Studio run (listens only; publishes nothing).

Waits for the run's routers (outside 127.0.0.1:7447, VCU 127.0.0.1:7448), subscribes to every key on both as a plain
client and writes JSON lines: every value change per key and router (to time each hop), and every 100 ms the messages per
key, CPU of the native transport and bridge processes, system CPU and the monitor's timer lateness. Stops when the
routers go away. Run it with the enrolled component interpreter (config vnext.studio_run.component_python).
"""
import collections, json, socket, sys, threading, time
import psutil
import zenoh

ROUTERS = {"outside": 7447, "vcu": 7448}


def up(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.2):
            return True
    except OSError:
        return False


def open_session(port):
    c = zenoh.Config()
    for k, v in {"mode": "client", "connect/endpoints": ["tcp/127.0.0.1:%d" % port], "listen/endpoints": [],
                 "scouting/multicast/enabled": False, "scouting/gossip/enabled": False}.items():
        c.insert_json5(k, json.dumps(v))
    return zenoh.open(c)


def procs():
    found = {}
    for p in psutil.process_iter(["pid", "cmdline"]):
        cmd = " ".join(p.info["cmdline"] or [])
        if "native_transport.py" in cmd:
            found["transport"] = p
        elif "studio_native_xcom_bridge" in cmd:
            found["bridge"] = p
    return found


def main():
    out = open(sys.argv[1], "a", buffering=1)
    while not all(up(p) for p in ROUTERS.values()):
        time.sleep(0.5)
    time.sleep(1.0)
    counts = {r: collections.Counter() for r in ROUTERS}
    last = {}                    # (router, key) -> last payload, to timestamp value changes per hop
    changes = []
    lock = threading.Lock()
    sessions, subs = [], []
    for name, port in ROUTERS.items():
        s = open_session(port)
        sessions.append(s)

        def cb(sample, r=name):
            now = time.time()
            key = str(sample.key_expr)
            value = bytes(sample.payload)[:32]
            with lock:
                counts[r][key] += 1
                if last.get((r, key)) != value:
                    last[(r, key)] = value
                    changes.append({"t": round(now, 4), "r": r, "k": key, "v": value.decode(errors="replace")})
        subs.append(s.declare_subscriber("**", cb))
    out.write(json.dumps({"event": "monitor-start", "t": time.time()}) + "\n")
    watched, seen_procs = {}, set()
    psutil.cpu_percent(None)
    nxt = time.monotonic() + 0.1
    while all(up(p) for p in ROUTERS.values()):
        delay = nxt - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        late_ms = (time.monotonic() - nxt) * 1000
        nxt += 0.1
        for k, p in procs().items():
            if k not in watched or watched[k].pid != p.pid:
                watched[k] = p
                p.cpu_percent(None)
        cpu = {}
        for k, p in list(watched.items()):
            try:
                cpu[k] = p.cpu_percent(None)
                cpu[k + "Threads"] = p.num_threads()
            except psutil.Error:
                watched.pop(k)
        with lock:
            snap = {r: dict(c) for r, c in counts.items()}
            for c in counts.values():
                c.clear()
            chg = changes[:]
            changes.clear()
        for c in chg:
            out.write(json.dumps({"chg": c}) + "\n")
        out.write(json.dumps({"t": round(time.time(), 3), "lateMs": round(late_ms, 1), "systemCpu": psutil.cpu_percent(None),
                              "cpu": cpu, "msgs": snap}) + "\n")
    out.write(json.dumps({"event": "monitor-stop", "t": time.time()}) + "\n")
    for s in subs:
        s.undeclare()
    for s in sessions:
        s.close()


if __name__ == "__main__":
    main()
