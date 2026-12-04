#!/usr/bin/env python3
"""NIVI Factory CARLA stimulus templates (v0.15, no LLM). Used by `liverun.py stim` for B14 live runs.

  carla_stim.py spawn_ahead --target vehicle|two_wheeler|static|walker --distance 60 [--blueprint BP]
                            [--ego-speed-kmh 30] [--along lane|heading] --out actors.json
  carla_stim.py destroy --ids actors.json
  carla_stim.py ego                                    print the ego actor (role hero/ego_vehicle, else the radar's parent)

Rules: a client only; never changes world settings, never ticks (the X-Verse launcher owns the synchronous tick),
never touches actors it did not spawn, except an optional one-shot speed impulse on the ego (--ego-speed-kmh).
"""
import argparse
import json
import sys
from pathlib import Path

import carla
import yaml

CFG = (yaml.safe_load((Path(__file__).resolve().parent.parent / "config.yaml").read_text()) or {}).get("liverun", {})
CC = CFG.get("carla", {})
TARGETS = {   # first available blueprint wins
    "vehicle": ["vehicle.audi.a2", "vehicle.tesla.model3", "vehicle.lincoln.mkz_2020"],
    "two_wheeler": ["vehicle.yamaha.yzf", "vehicle.kawasaki.ninja", "vehicle.bh.crossbike", "vehicle.diamondback.century"],
    "static": ["static.prop.container", "static.prop.busstop", "static.prop.streetbarrier"],
    "walker": ["walker.pedestrian.0001", "walker.pedestrian.0002"],
}


def client():
    c = carla.Client(CC.get("host", "127.0.0.1"), int(CC.get("port", 2000)))
    c.set_timeout(10.0)
    return c


def find_ego(world):
    acts = world.get_actors()
    roles = CC.get("ego_roles", ["hero", "ego_vehicle"])
    for a in acts.filter("vehicle.*"):
        if a.attributes.get("role_name") in roles:
            return a
    for s in acts.filter("sensor.other.radar"):
        if s.parent and s.parent.type_id.startswith("vehicle."):
            return s.parent
    sys.exit("no ego vehicle found (role hero/ego_vehicle or a radar's parent): is the X-Verse launcher running?")


def cmd_ego(a):
    w = client().get_world()
    e = find_ego(w)
    v = e.get_velocity()
    print(json.dumps({"id": e.id, "type": e.type_id, "role": e.attributes.get("role_name"),
                      "speed_kmh": round(3.6 * (v.x ** 2 + v.y ** 2 + v.z ** 2) ** 0.5, 1),
                      "map": w.get_map().name}))


def cmd_spawn_ahead(a):
    w = client().get_world()
    ego = find_ego(w)
    lib = w.get_blueprint_library()
    names = [a.blueprint] if a.blueprint else TARGETS[a.target]
    bp = next((lib.find(n) for n in names if lib.filter(n)), None)
    if bp is None:
        sys.exit(f"no blueprint for {a.target} among {names}")
    wp = w.get_map().get_waypoint(ego.get_location())
    if a.along == "heading":   # v0.16 auto-driver: on the ego's own path (it cannot steer), not the lane centre
        et = ego.get_transform()
        f = et.get_forward_vector()
        n = (f.x ** 2 + f.y ** 2) ** 0.5 or 1.0
        loc = carla.Location(et.location.x + f.x / n * a.distance, et.location.y + f.y / n * a.distance, et.location.z)
        road = w.get_map().get_waypoint(loc, project_to_road=True, lane_type=carla.LaneType.Any)
        if road is not None and abs(road.transform.location.z - loc.z) < 2.0:
            loc.z = road.transform.location.z      # else keep the ego's height (flat straight)
        tf = carla.Transform(loc, carla.Rotation(yaw=et.rotation.yaw))
    else:
        nxt = wp.next(a.distance)
        if not nxt:
            sys.exit(f"no lane {a.distance} m ahead of the ego: drive to a straight section first")
        et = ego.get_transform()          # several branches after a junction: the one most straight ahead
        f, r = et.get_forward_vector(), et.get_right_vector()

        def lateral(x):
            d = x.transform.location - et.location
            return abs(d.x * r.x + d.y * r.y) if d.x * f.x + d.y * f.y > 0 else 1e9
        tf = min(nxt, key=lateral).transform
    tf.location.z += 0.5 if a.target != "walker" else 1.0
    actor = w.try_spawn_actor(bp, tf)
    if actor is None:
        sys.exit(f"spawn of {bp.id} {a.distance} m ahead failed (occupied?): try another distance")
    if a.target in ("vehicle", "two_wheeler"):
        actor.apply_control(carla.VehicleControl(hand_brake=True, brake=1.0))
    if a.ego_speed_kmh:
        f = ego.get_transform().get_forward_vector()
        ms = a.ego_speed_kmh / 3.6
        ego.set_target_velocity(carla.Vector3D(f.x * ms, f.y * ms, f.z * ms))   # one impulse; cruise/AEB act after
    out = Path(a.out)
    ids = json.loads(out.read_text()) if out.exists() else []
    ids.append({"id": actor.id, "type": bp.id, "target": a.target, "distance_m": a.distance})
    out.write_text(json.dumps(ids, indent=1))
    print(json.dumps({"spawned": bp.id, "id": actor.id, "distance_m": a.distance, "ego": ego.id,
                      "at": [round(tf.location.x, 1), round(tf.location.y, 1)]}))


def cmd_destroy(a):
    p = Path(a.ids)
    if not p.exists():
        print("nothing spawned")
        return
    w = client().get_world()
    for x in json.loads(p.read_text()):
        act = w.get_actor(x["id"])
        print(f"destroy {x['type']} {x['id']}: {'ok' if act and act.destroy() else 'gone'}")
    p.unlink()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("spawn_ahead")
    p.add_argument("--target", required=True, choices=sorted(TARGETS))
    p.add_argument("--distance", type=float, default=60.0)
    p.add_argument("--blueprint")
    p.add_argument("--ego-speed-kmh", type=float)
    p.add_argument("--along", choices=["lane", "heading"], default="lane")
    p.add_argument("--out", required=True)
    p = sp.add_parser("destroy")
    p.add_argument("--ids", required=True)
    sp.add_parser("ego")
    a = ap.parse_args()
    {"spawn_ahead": cmd_spawn_ahead, "destroy": cmd_destroy, "ego": cmd_ego}[a.cmd](a)


if __name__ == "__main__":
    main()
