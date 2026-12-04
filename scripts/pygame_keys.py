#!/usr/bin/env python3
"""NIVI keyboard driver for Studio's native pygame window (REQ-002 B14, 2026-11-14: the PO cannot drive and talk to the
conductor at once; the platform cards are `native-pygame`, with no driver API and no scripted input channel).

  pygame_keys.py check                         find the window "Vehicle Manual Control" on $DISPLAY (X11)
  pygame_keys.py drive [--speed 40] [--latch]  W to speed, C, X, Z, C, S to stop  (SYS-T-07 / SYS-T-09 driving)
  pygame_keys.py hold  [--speed 40]            W to speed, C, then hold (SYS-T-10: the conductor stops the PVM)

It presses the same keys the PO presses, through the X server's XTest extension into the focused pygame window, so the
ego is driven through the real path (pygame -> Zenoh -> VCU -> ECU). The speed loop reads `vehicle/status/velocity_status`
(km/h) through liverun_drive's one Zenoh client. Nothing in X-Verse is patched, started or stopped. While it drives,
nobody may type into another window (the keys go to the focused window). No LLM.
"""
import argparse
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import liverun_drive as ld  # noqa: E402

TITLE = "Vehicle Manual Control"
LOG = []


def log(msg):
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    LOG.append(line)
    print(line, flush=True)


def find_window(d, title=TITLE):
    """The X window whose WM_NAME is exactly `title` (depth-first from the root), or None."""
    stack = [d.screen().root]
    while stack:
        w = stack.pop()
        try:
            cls = w.get_wm_class() or ()
            if w.get_wm_name() == title or "pygame_manual.py" in cls:    # Studio: WM_NAME empty, class = the script
                return w
            stack.extend(w.query_tree().children)
        except Exception:  # noqa: BLE001  (windows vanish while walking)
            continue
    return None


class Keys:
    def __init__(self, title=TITLE):
        from Xlib import X, XK, display
        from Xlib.ext import xtest
        self.X, self.XK, self.xtest = X, XK, xtest
        self.d = display.Display()
        self.w = find_window(self.d, title)
        if self.w is None:
            raise SystemExit(f"no window '{title}' on {os.environ.get('DISPLAY')}: start the card's run first")

    def focus(self):
        self.w.raise_window()
        self.w.set_input_focus(self.X.RevertToParent, self.X.CurrentTime)
        self.d.sync()
        time.sleep(0.1)

    def _ev(self, key, kind):
        code = self.d.keysym_to_keycode(self.XK.string_to_keysym(key))
        self.xtest.fake_input(self.d, kind, code)
        self.d.sync()

    def down(self, key):
        self.focus()
        self._ev(key, self.X.KeyPress)

    def up(self, key):
        self._ev(key, self.X.KeyRelease)

    def tap(self, key, hold=0.06):
        log(f"tap {key.upper()}")
        self.down(key)
        time.sleep(hold)
        self.up(key)


class Speed:
    def __init__(self):
        self.v, self.cc, self.target = 0.0, None, None
        self.s = ld.zenoh_open()
        self.s.declare_subscriber(ld.SPEED_KEY, lambda m: self._set("v", m))
        self.s.declare_subscriber(ld.CC_KEY, lambda m: self._set("cc", m))
        self.s.declare_subscriber(ld.CC_TARGET_KEY, lambda m: self._set("target", m))

    def _set(self, k, m):
        raw = m.payload.to_string().strip()
        if k == "cc":
            self.cc = raw.lower() in ld.TRUE
            return
        try:
            setattr(self, k, float(raw))
        except ValueError:
            pass


def place():
    """Test setup (as liverun drive): ego placed stopped at the start of the longest straight lane (CARLA API); the
    driver cannot steer, so every run-up starts there."""
    d = ld.Driver.__new__(ld.Driver)
    d.carla, d.log = ("127.0.0.1", 2000), log
    try:
        return d.place_on_straight(250)
    except Exception as e:  # noqa: BLE001
        log(f"WARN ego not placed: {e}")
        return 0


def to_speed(k, sp, kmh, max_s=60):
    place()
    log(f"W held to {kmh} km/h")
    k.down("w")
    t0 = time.time()
    try:
        while sp.v < kmh and time.time() - t0 < max_s:
            k.focus()
            time.sleep(0.1)
    finally:
        k.up("w")
    log(f"W released at {sp.v:.1f} km/h")


def stop(k, sp, max_s=30):
    log("S held to stop")
    k.down("s")
    t0 = time.time()
    try:
        while sp.v > 0.5 and time.time() - t0 < max_s:
            k.focus()
            time.sleep(0.1)
    finally:
        k.up("s")
    log(f"stopped ({sp.v:.1f} km/h)")


def engage(k, sp):
    k.tap("c")
    time.sleep(2)
    log(f"cruise {'ENGAGED' if sp.cc else 'not engaged'}, target {sp.target}")


def drive(k, sp, kmh, latch):
    to_speed(k, sp, kmh)
    engage(k, sp)
    time.sleep(5)
    for key in ("x", "z"):
        k.tap(key)
        time.sleep(4)
        log(f"target {sp.target}, speed {sp.v:.1f}")
    k.tap("c")
    time.sleep(2)
    log(f"cruise {'still engaged' if sp.cc else 'disengaged'}")
    stop(k, sp)
    if latch:
        log("latch variant")
        time.sleep(2)
        to_speed(k, sp, kmh)
        engage(k, sp)
        k.tap("x")
        time.sleep(8)
        log(f"target {sp.target}, speed {sp.v:.1f}")
        k.tap("c")
        time.sleep(2)
        stop(k, sp)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["check", "drive", "hold"])
    ap.add_argument("--speed", type=float, default=40.0)
    ap.add_argument("--latch", action="store_true")
    ap.add_argument("--log", help="write the key log here")
    a = ap.parse_args()
    k = Keys()
    log(f"window '{TITLE}' found (id {k.w.id:#x})")
    if a.cmd == "check":
        return
    sp = Speed()
    time.sleep(1)
    try:
        if a.cmd == "drive":
            drive(k, sp, a.speed, a.latch)
        else:
            to_speed(k, sp, a.speed)
            engage(k, sp)
            log("holding with cruise on (no keys pressed)")
    finally:
        for key in ("w", "s"):
            k.up(key)
        if a.log:
            with open(a.log, "a") as f:
                f.write("\n".join(LOG) + "\n")
        os._exit(0)          # the Zenoh session threads would keep the process alive


if __name__ == "__main__":
    main()
