"""Spec model REQ-002 (hpc): composite of carla-sim (speed, clock), vcu (engage latch, throttle) and the hpc cruise
controller ported 1:1 from score-adas (reference: cc_s-core/score/cruise_control/src/cruise_control.cpp, SYS-03).
SYS-03 v0.9: hpc applies each ego_delta_speed_sts event ONCE (edge); the bridge (someip_bridge.cpp:301-345, kDeltaResetDelayMs=100)
drops a source 0, drops a duplicate while waiting for the reset, forwards the delta and sends its own 0 reset 100 ms later.
A shadow score-adas reference (re-apply on every input sample until the reset) runs on the same stream and is published on
the non-UC info key ref/score_adas/target_speed (information for the score-adas PR, judged by no criterion).
Driver events (C key -> vcu_cc_engage_sts, Z/X -> ego_delta_speed_sts) come from scenarios.yaml as §4 key values.
Not in the UC (flagged, minimal choices): the plant applies thruttle_req as m/s2 (SIG-06 says only "scalar", the
reference names it throttle_mps2); vcu_throttle_cmd = clamp(thruttle_req, 0, 1) (VCU mapping is not specified, SYS-19)."""
import math

K_ENG = "vcu/control/cc_engage_sts"
K_DLT = "vehicle/control/delta_speed"
K_CLK = "vehicle/status/clock_status"
K_VEL = "vehicle/status/velocity_status"
K_THR = "adas/cruise_control/thruttle_req"
K_TGT = "adas/cruise_control/target_speed"
K_CMD = "vcu/control/throttle_cmd"

INPUTS = {K_ENG: K_ENG, K_DLT: K_DLT, K_CLK: "time_s", K_VEL: "ego_speed_kmh"}   # SIG-04, SIG-03 events; SIG-01, SIG-02 from the world tick (20/s, SYS-16)
OUTPUTS = [K_THR, K_TGT, K_CMD]                  # SIG-06, SIG-07, SIG-09
ACTUATION = {"cruise_off_on_brake": False}

KP, KI, KD = 0.25, 0.03, 0.12      # SYS-03 (reference kController_*)
ACC_MAX, ACC_MIN = 2.0, -3.0       # SIG-06 range -3..2, SYS-02
TGT_MIN, TGT_MAX = 0.0, 1000.0     # SIG-07 range 0..1000
DELTA_LIM = 20.0                   # SIG-03 range -20..20
DEFAULT_DT = 0.02                  # reference kDefaultDtS
HPC_READY_LIMIT_S = 120.0          # SYS-05 / SYS-22 (run starts only after hpc is healthy, SYS-11; not modelled further)


BRIDGE_RESET_S = 0.100             # kDeltaResetDelayMs = 100 (someip_bridge.hpp:60), SIG-03
K_REF = "ref/score_adas/target_speed"   # info only, not a §4 key and not in OUTPUTS


class Core:
    """Cruise controller state. edge=True: hpc (SYS-03 v0.9); edge=False: score-adas reference (latched delta re-applied)."""
    def __init__(self, edge):
        self.edge = edge
        self.enabled = False        # cc_enabled_
        self.target = 0.0           # target_speed_kmh_
        self.req_engage = False
        self.delta = 0.0            # latched delta (reference never clears it; the bridge reset does)
        self.pending = 0.0          # edge: delta event not yet applied
        self.last_t_ns = 0
        self.integral = 0.0
        self.last_err = 0.0

    def _reset(self):
        self.integral, self.last_err, self.last_t_ns = 0.0, 0.0, 0

    def update_state(self, v_kmh):     # UpdateState, on every received input sample (SYS-03)
        if not self.enabled and self.req_engage:
            self.target = min(max(v_kmh, TGT_MIN), TGT_MAX)
            self._reset()
            self.enabled = True
        elif self.enabled and not self.req_engage:
            self.enabled = False
            self.target = 0.0
            self._reset()
        d_in = self.pending if self.edge else self.delta
        self.pending = 0.0
        if self.enabled and d_in != 0.0:
            d = max(-DELTA_LIM, min(DELTA_LIM, d_in))
            self.target = min(max(self.target + d, TGT_MIN), TGT_MAX)

    def pid(self, cur, tgt, t_ns):
        if self.last_t_ns == 0:
            self.last_t_ns, dt = t_ns, DEFAULT_DT
        else:
            el = (t_ns - self.last_t_ns) * 1e-9
            self.last_t_ns = t_ns
            dt = el if 0.0 < el <= 1.0 else DEFAULT_DT
        err = tgt - cur
        self.integral += err * dt
        der = (err - self.last_err) / dt if dt > 0 else 0.0
        self.last_err = err
        return min(max(KP * err + KI * self.integral + KD * der, ACC_MIN), ACC_MAX)


class Model:
    def __init__(self):
        self.v = None               # ego speed m/s (plant, carla-sim)
        self.hpc = Core(True)
        self.ref = Core(False)
        self.src_prev = 0.0         # last source delta value seen
        self.waiting = False        # bridge: delta_waiting_for_reset_
        self.last_sent = 0.0        # bridge: last_delta_sent_
        self.reset_at = None        # bridge: time of the scheduled 0 reset

    def _bridge(self, t, src):
        """-> list of SOME/IP delta values delivered to the controller in this tick (each one is an event sample)."""
        ev = []
        if self.reset_at is not None and t >= self.reset_at - 1e-9:      # reset 100 ms after the delta
            ev.append(0.0)
            self.waiting, self.reset_at = False, None
        if src != self.src_prev:                                          # a source publish
            self.src_prev = src
            if src != 0.0 and not (self.waiting and src == self.last_sent):   # 0 ignored, duplicate dropped
                self.last_sent, self.waiting = src, True
                self.reset_at = t + BRIDGE_RESET_S
                ev.append(src)
        return ev

    def step(self, t, inp):
        if self.v is None:
            self.v = float(inp.get(K_VEL) or 0.0) / 3.6   # initial ego speed from the world (scenario)
        v_kmh = self.v * 3.6                                   # latest ego_velocity_sts received (SYS-04)
        eng = str(inp.get(K_ENG, "false")).lower() == "true"
        events = self._bridge(t, float(inp.get(K_DLT) or 0.0))
        for c in (self.hpc, self.ref):
            if eng != c.req_engage:
                c.req_engage = eng
                c.update_state(v_kmh)                          # the engage event sample itself
        for d in events:                                       # each delivered SOME/IP delta event is one input sample
            self.hpc.delta = self.ref.delta = d
            self.hpc.pending = d
            self.hpc.update_state(v_kmh)
            self.ref.update_state(v_kmh)
        for _ in range(2):                                     # clock + velocity samples per 50 ms tick (SYS-16)
            self.hpc.update_state(v_kmh)
            self.ref.update_state(v_kmh)
        out = {}
        accel = 0.0
        if self.hpc.enabled:                                   # SYS-04: once per 50 ms cycle while engaged
            accel = self.hpc.pid(v_kmh / 3.6, self.hpc.target / 3.6, int(t * 1000.0 * 1e6))
            out[K_THR] = accel
            out[K_TGT] = self.hpc.target
        if self.ref.enabled:
            out[K_REF] = self.ref.target
        out[K_CMD] = min(max(accel, 0.0), 1.0) if self.hpc.enabled else 0.0   # SYS-19: last thruttle_req while engaged
        self.v = max(0.0, self.v + (accel if self.hpc.enabled else 0.0) * 0.05)   # driver holds speed when disengaged
        return out
