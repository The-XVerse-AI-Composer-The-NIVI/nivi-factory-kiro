"""Reference model of the UC-901 fixture AEB (test fixture of specsim.py)."""
import math

INPUTS = {"adas/radar_sensor/near_vehicle_distance": "distance_m", "vehicle/status/velocity_status": "ego_speed_kmh"}
OUTPUTS = ["adas/aeb/status", "adas/aeb/warning_level", "vcu/control/brake_cmd"]
ACTUATION = {"brake": "vcu/control/brake_cmd", "cruise_off_on_brake": True}


class Model:
    def __init__(self):
        self.state = 1                     # STANDBY

    def step(self, t, inp):
        d = inp["adas/radar_sensor/near_vehicle_distance"]
        v = inp["vehicle/status/velocity_status"] / 3.6
        ttc = d / v if d is not None and d >= 0 and v > 0.1 else math.inf
        if self.state == 5 or ttc <= 0.9:
            self.state = 5 if v > 0.1 else 1
        elif ttc <= 2.6:
            self.state = 3
        return {"adas/aeb/status": self.state, "adas/aeb/warning_level": 2 if self.state >= 3 else 0,
                "vcu/control/brake_cmd": 1.0 if self.state == 5 else 0.0}
