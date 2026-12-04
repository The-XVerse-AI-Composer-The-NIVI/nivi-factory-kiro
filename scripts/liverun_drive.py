#!/usr/bin/env python3
"""NIVI Factory v0.16 auto-driver for the B14 "S2 simulation" live run (no LLM).

Used by `liverun.py drive REQ`: the factory drives the ego itself, so a full live run needs no PO at the wheel.
It presses the keys of Vehicle Manual Control through its scripted input channel (Zenoh `test/manual_control/input`,
the channel aspice/tools/qualification_check.py uses): "tap e|c|x|z", "down/up w|s". So the ego is driven through the
same path as the keyboard (VCU, cruise, AEB switch); nothing in the X-Verse is patched or restarted.

Per scenario (plan `drive:` block, else defaults derived from `stimulus.say`):
  setup   cruise off, ego placed stopped at the start of the longest straight lane (test setup, like the
          qualification check), AEB switch ON, W held up to speed_kmh, C (cruise) engaged, set speed checked
  stim    `liverun.py stim` marks the scenario start and spawns the CARLA target ahead
  drive   no pedals; optional brake_at rule (e.g. legacy distance <= 3 m -> S held, as the PO would)
  end     ego stopped for settle_s, or max_s; `stim --end` marks the end and removes the target
Rules: constitution v1.3 (Pi unreachable; checked by preflight/arm), never starts/stops/rebuilds the stack.

P-005 (2026-11-14) Studio mode (`mode="studio"`, an X-Verse Studio card is running): Studio's manual window
(`providers/autoverse/pygame_manual.py`) does NOT listen to `test/manual_control/input`, and Studio's browser driver
API (`POST /api/v1/runs/{id}/input/acquire|frame|release`, `input.py`, session-bound) exists only for runs whose input
surface is `studio-browser`; the platform cards (incl. `autoverse-hpc`) are `native-pygame`: their driver bridge is
observe-only, the API answers CAPABILITY_UNSUPPORTED, pygame never yields, and closing its window ends the run. So the
driver publishes Studio's driver contract (`controls.py` DRIVER_SIGNALS: throttle/brake/steer at 20 Hz, cruise ->
cc_engage_req true/false, deltaSpeed +-5) on Zenoh itself, and only while no other source publishes `acc_pedal_sts`
(pygame publishes it ~60 Hz, zeros when idle): `manual_driver_active` -> SetupError MANUAL_DRIVER.
"""
import json
import math
import re
import threading
import time

INPUT_KEY = "test/manual_control/input"
SPEED_KEY = "vehicle/status/velocity_status"
AEB_EN_KEY = "vehicle/control/aeb_enable_req"
CC_KEY = "vcu/control/cc_engage_sts"
CC_TARGET_KEY = "adas/cruise_control/target_speed"
LEGACY_DIST_KEY = "adas/radar_sensor/near_obstacle_distance"
STEER_KEY = "vehicle/command/steer_sts"
TRUE = ("1", "true", "on", "1.0")
ZENOH_EP = "tcp/127.0.0.1:7447"
# Studio driver contract (xverse_studio/providers/autoverse/controls.py DRIVER_SIGNALS)
THROTTLE_KEY = "vehicle/command/acc_pedal_sts"
BRAKE_KEY = "vehicle/command/brake_pedal_sts"
CC_REQ_KEY = "vehicle/control/cc_engage_req"
DELTA_KEY = "vehicle/control/delta_speed"
FRAME_PERIOD_S = 0.05          # 20 Hz, like Studio's driver bridge
MANUAL_DRIVER = "manual driver active: close the pygame window or use the Studio driver"


def zenoh_config(zenoh, ep=ZENOH_EP):
    """P-005: the one Zenoh client config of liverun (recorder, keep-alive, snapper, stim, driver): client mode to the
    local router, multicast scouting off (a default zenoh.Config() did not see Studio's zenohd data)."""
    c = zenoh.Config()
    for k, v in {"mode": "client", "connect/endpoints": [ep], "scouting/multicast/enabled": False}.items():
        c.insert_json5(k, json.dumps(v))
    return c


def zenoh_open(ep=ZENOH_EP):
    import zenoh
    return zenoh.open(zenoh_config(zenoh, ep))


def manual_driver_active(received, published, now, window_s=1.0, slack=5):
    """Pure: True when `acc_pedal_sts` samples of the last window_s came from another source than this driver.
    received / published: monotonic times of samples seen on the key / put by us (our own puts come back to our
    subscriber). Before we publish anything any sample is foreign; pygame adds ~60 per second."""
    rec = sum(1 for t in received if now - window_s <= t <= now)
    own = sum(1 for t in published if now - window_s <= t <= now)
    return rec - own > slack if own else rec > 0


def studio_frame(held, steer=0.0):
    """Pure: the analog part of a Studio driver frame from the held keys (W throttle, S brake; brake wins)."""
    brake = 1.0 if "s" in held else 0.0
    return {"throttle": 0.0 if brake else (1.0 if "w" in held else 0.0), "brake": brake, "steer": float(steer)}


class SetupError(Exception):
    """The scenario could not be set up (bench), so it is not run."""


def drive_params(s):
    """The scenario's drive block, or defaults derived from its `say` line (sim agent v0.15 plans)."""
    d = dict(s.get("drive") or {})
    say = str((s.get("stimulus") or {}).get("say", ""))
    if "speed_kmh" not in d:
        m = re.search(r"cruise\s+(\d+)\s*km/h", say)
        d["speed_kmh"] = float(m.group(1)) if m else 30.0
    if "brake_at" not in d:
        m = re.search(r"brakes? at legacy distance\s+([\d.]+)\s*m", say)
        d["brake_at"] = {"key": LEGACY_DIST_KEY, "op": "<=", "value": float(m.group(1)), "ignore": [-1.0]} if m else None
    d.setdefault("aeb", "on")
    d.setdefault("max_s", 30.0)
    d.setdefault("settle_s", 3.0)
    return d


class Driver:
    def __init__(self, log, carla_host="127.0.0.1", carla_port=2000, zenoh_ep=ZENOH_EP, extra_keys=(), mode="legacy"):
        self.log_f = log
        self.mode = mode
        self.z = zenoh_open(zenoh_ep)
        self.lock = threading.Lock()
        self.last, self.hist = {}, {}
        self.published = []           # studio: monotonic times of our own acc_pedal_sts puts
        self.foreign = None
        keys = {SPEED_KEY, AEB_EN_KEY, CC_KEY, CC_TARGET_KEY, LEGACY_DIST_KEY, STEER_KEY, *extra_keys}
        if mode == "studio":
            keys.add(THROTTLE_KEY)
        self.subs = [self.z.declare_subscriber(k, self._cb(k)) for k in keys]
        self.held = set()
        self._stop = threading.Event()
        self.carla = (carla_host, int(carla_port))
        if mode == "studio":
            time.sleep(1.2)          # listen first: never drive against the pygame window
            if self.manual_active():
                self.z.close()
                raise SetupError(MANUAL_DRIVER)
            self.pubs = {k: self.z.declare_publisher(k) for k in (THROTTLE_KEY, BRAKE_KEY, STEER_KEY, CC_REQ_KEY,
                                                                    DELTA_KEY)}
            threading.Thread(target=self._frames, daemon=True).start()
        else:
            self.pub = self.z.declare_publisher(INPUT_KEY)
            threading.Thread(target=self._refresh, daemon=True).start()

    # ── zenoh
    def _cb(self, key):
        def on(sample):
            t = sample.payload.to_string().strip()
            now = time.monotonic()
            with self.lock:
                self.last[key] = (t, now)
                self.hist.setdefault(key, []).append((now, t))
                if len(self.hist[key]) > 2000:
                    del self.hist[key][:1000]
        return on

    def _refresh(self):   # Manual Control releases a held key after 1.5 s without "down"
        while not self._stop.wait(0.3):
            for k in list(self.held):
                self.pub.put(f"down {k}")

    def manual_active(self):
        now = time.monotonic()
        with self.lock:
            rec = [t for t, _ in self.hist.get(THROTTLE_KEY, [])]
            own = list(self.published)
        return manual_driver_active(rec, own, now)

    def _put_frame(self, held):
        f = studio_frame(held)
        for k, v in ((THROTTLE_KEY, f["throttle"]), (BRAKE_KEY, f["brake"]), (STEER_KEY, f["steer"])):
            self.pubs[k].put(str(v))
        with self.lock:
            self.published.append(time.monotonic())
            del self.published[:-200]

    def _frames(self):    # studio: the analog frame at 20 Hz while the driver is open (Studio's bridge rate)
        n = 0
        while not self._stop.wait(FRAME_PERIOD_S):
            self._put_frame(set(self.held))
            n += 1
            if n % 20 == 0 and self.foreign is None and self.manual_active():
                self.foreign = MANUAL_DRIVER
                self.log(f"STOP: {MANUAL_DRIVER}")

    def log(self, msg):
        line = f"{time.strftime('%H:%M:%S')} {msg}"
        print("  " + line, flush=True)
        self.log_f.write(line + "\n")
        self.log_f.flush()

    def tap(self, k):
        if self.mode == "studio":     # Studio driver contract: explicit requests, never toggles on the wire
            if k == "c":
                v = "false" if (self.num(CC_KEY) or 0) > 0.5 else "true"
                self.pubs[CC_REQ_KEY].put(v)
                self.log(f"cruise request {v} ({CC_REQ_KEY})")
            elif k in ("x", "z"):
                v = "5.0" if k == "x" else "-5.0"
                self.pubs[DELTA_KEY].put(v)
                self.log(f"delta speed {v} ({DELTA_KEY})")
            else:
                self.log(f"key {k}: no Studio driver signal, ignored")
            return
        self.pub.put(f"tap {k}")
        self.log(f"key tap {k}")

    def hold(self, k):
        self.held.add(k)
        if self.mode != "studio":       # studio: the 20 Hz frame carries the held pedals
            self.pub.put(f"down {k}")
        self.log(f"key down {k}")

    def release(self, k=None):
        for x in ([k] if k else list(self.held)):
            if x in self.held:
                self.held.discard(x)
                if self.mode != "studio":
                    self.pub.put(f"up {x}")
                self.log(f"key up {x}")

    def num(self, key):
        with self.lock:
            it = self.last.get(key)
        try:
            return float(it[0]) if it else None
        except ValueError:
            return 1.0 if it[0].lower() in TRUE else 0.0 if it[0].lower() in ("false", "off") else None

    def age(self, key):
        with self.lock:
            it = self.last.get(key)
        return time.monotonic() - it[1] if it else math.inf

    def values_since(self, key, t0):
        with self.lock:
            return [v for t, v in self.hist.get(key, []) if t >= t0]

    def speed(self):
        return self.num(SPEED_KEY) or 0.0

    def wait(self, what, cond, timeout, poll=0.05):
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout:
            if self.foreign:
                raise SetupError(self.foreign)
            r = cond()
            if r:
                return r, time.monotonic() - t0
            time.sleep(poll)
        raise SetupError(f"timeout {timeout:.0f} s: {what}")

    def close(self):
        self._stop.set()
        self.release()
        time.sleep(0.3)
        if self.mode == "studio":
            self._put_frame(set())           # leave the pedals released
        self.z.close()

    # ── carla (test setup only: place the ego, read its pose)
    def _world(self):
        import carla
        c = carla.Client(*self.carla)
        c.set_timeout(20)
        return c.get_world()

    def _ego(self, w):
        egos = [a for a in w.get_actors().filter("vehicle.*") if a.attributes.get("role_name") in ("ego_vehicle", "hero")]
        if not egos:
            raise SetupError("no CARLA ego_vehicle")
        return egos[0]

    def place_on_straight(self, need_m):
        import carla
        w = self._world()
        cmap, ego = w.get_map(), self._ego(w)

        def straight(wp, step=2.0, limit=400.0):
            y0, n = wp.transform.rotation.yaw, 0.0
            while n < limit:
                nx = wp.next(step)
                if not nx or abs((nx[0].transform.rotation.yaw - y0 + 180) % 360 - 180) > 4:
                    break
                wp, n = nx[0], n + step
            return n
        length, idx, sp = max(((straight(cmap.get_waypoint(p.location)), i, p)
                               for i, p in enumerate(cmap.get_spawn_points())), key=lambda r: (r[0], -r[1]))
        if length < need_m:
            self.log(f"WARN longest straight lane {length:.0f} m < {need_m:.0f} m needed: the target may sit after a bend")
        ego.set_target_velocity(carla.Vector3D())
        ego.set_target_angular_velocity(carla.Vector3D())
        lane = cmap.get_waypoint(sp.location).transform      # exact lane centre and heading (less drift)
        sp = carla.Transform(carla.Location(lane.location.x, lane.location.y, sp.location.z + 0.3),
                             carla.Rotation(yaw=lane.rotation.yaw))
        ego.set_transform(sp)
        time.sleep(2.5)
        self.log(f"ego placed stopped on spawn point {idx} of {cmap.name.split('/')[-1]} ({length:.0f} m straight)")
        return length

    def lane_offset(self):
        w = self._world()
        ego = self._ego(w)
        loc = ego.get_location()
        wp = w.get_map().get_waypoint(loc)
        return round(loc.distance(wp.transform.location), 2)

    # Steering: Vehicle Manual Control's scripted channel applies W / S only (A / D do not steer), so the driver
    # cannot keep the lane. The ego holds its heading after the start (~1-2 deg off the lane); the target is
    # therefore spawned on the ego's own path (`carla_stim.py spawn_ahead --along heading`).

    def target_geometry(self, actor_id):
        """(longitudinal, lateral) of the target in the ego frame, m."""
        w = self._world()
        ego, tgt = self._ego(w), w.get_actor(actor_id)
        if tgt is None:
            return None
        et = ego.get_transform()
        d = tgt.get_location() - et.location
        f, r = et.get_forward_vector(), et.get_right_vector()
        return d.x * f.x + d.y * f.y, d.x * r.x + d.y * r.y

    # ── scenario phases
    def cruise_off(self):
        if (self.num(CC_KEY) or 0) > 0.5 or self.speed() > 1.0:
            self.hold("s")
            try:
                self.wait("cruise off and ego stopped (S held)",
                          lambda: (self.num(CC_KEY) or 0) < 0.5 and self.speed() < 0.5, 20)
            finally:
                self.release("s")

    def aeb_on(self):
        # Manual Control publishes its switch level every 0.95 s; the arm keep-alive also puts "true".
        # A "false" in 2.5 s means Manual Control's switch is OFF: toggle it with E.
        for attempt in range(3):
            t0 = time.monotonic()
            time.sleep(2.5)
            vals = [v.lower() for v in self.values_since(AEB_EN_KEY, t0)]
            if self.mode == "studio":     # Studio's driver contract has no AEB switch: only report what is seen
                if any(v in ("false", "0", "0.0", "off") for v in vals):
                    raise SetupError("AEB switch OFF and Studio's driver contract has no AEB signal")
                self.log("AEB: no switch in Studio's driver contract (" + ("level " + vals[-1] if vals else "no samples")
                         + ")")
                return
            if not vals:
                raise SetupError(f"no {AEB_EN_KEY} samples: is Manual Control running?")
            if not any(v in ("false", "0", "0.0", "off") for v in vals):
                self.log("AEB switch ON (no false level in 2.5 s)")
                return
            self.tap("e")
        raise SetupError("AEB switch stays OFF after 3 E taps")

    def to_speed_and_cruise(self, kmh):
        self.hold("w")
        try:
            sp, secs = self.wait(f"speed >= {kmh:.0f} km/h with W held", lambda: self.speed() >= kmh - 0.5 and self.speed(), 40)
        finally:
            self.release("w")
        self.log(f"W held: {sp:.1f} km/h after {secs:.1f} s")
        self.tap("c")
        self.wait("VCU cc_engage_sts = 1 after C", lambda: (self.num(CC_KEY) or 0) > 0.5, 5)
        time.sleep(1.0)
        tgt = self.num(CC_TARGET_KEY) if self.age(CC_TARGET_KEY) < 3 else None
        for _ in range(4):           # align the set speed in 5 km/h steps (X / Z)
            if tgt is None or abs(tgt - kmh) < 2.5:
                break
            self.tap("x" if tgt < kmh else "z")
            time.sleep(1.0)
            tgt = self.num(CC_TARGET_KEY)
        self.log(f"cruise engaged, set speed {tgt if tgt is not None else '?'} km/h, now {self.speed():.1f} km/h")
        return tgt

    def run_until_end(self, d, target_id=None):
        rule, braked_at, t0 = d.get("brake_at"), None, time.monotonic()
        stopped_since, reason = None, "max_s"
        geo, last_geo, t_start = [], 0.0, time.monotonic()
        while time.monotonic() - t0 < float(d["max_s"]):
            if self.foreign:
                self.release()
                raise SetupError(self.foreign)
            if target_id is not None and time.monotonic() - last_geo >= 0.5:
                last_geo = time.monotonic()
                try:
                    g = self.target_geometry(target_id)
                    if g:
                        geo.append((round(g[0], 1), round(g[1], 2)))
                        self.log(f"target ahead {g[0]:.1f} m, lateral {g[1]:+.2f} m, speed {self.speed():.1f} km/h")
                except Exception as e:
                    self.log(f"WARN geometry: {e}")
            if rule and braked_at is None:
                v = self.num(rule["key"])
                if v is not None and v not in [float(x) for x in rule.get("ignore", [])] and \
                        {"<=": v <= rule["value"], "<": v < rule["value"], ">=": v >= rule["value"],
                         ">": v > rule["value"]}[rule.get("op", "<=")]:
                    braked_at = v
                    self.log(f"brake rule: {rule['key']} = {v} {rule.get('op', '<=')} {rule['value']} -> S held")
                    self.hold("s")
            if self.speed() < 0.5 and time.monotonic() - t0 > 2:
                stopped_since = stopped_since or time.monotonic()
                if time.monotonic() - stopped_since >= float(d["settle_s"]):
                    reason = "stopped"
                    break
            else:
                stopped_since = None
            time.sleep(0.05)
        self.release()
        self.log(f"scenario end: {reason} after {time.monotonic() - t0:.1f} s")
        near = [abs(lat) for lon, lat in geo if 0 < lon <= 60]
        steer = [abs(float(v)) for v in self.values_since(STEER_KEY, t_start) if v.replace(".", "", 1).replace("-", "", 1).isdigit()]
        return {"end": reason, "braked_at": braked_at, "duration_s": round(time.monotonic() - t0, 1),
                "target_max_lateral_m": round(max(near), 2) if near else None,
                "target_min_ahead_m": min((lon for lon, _ in geo), default=None),
                "max_steer_sts": round(max(steer), 3) if steer else None}
