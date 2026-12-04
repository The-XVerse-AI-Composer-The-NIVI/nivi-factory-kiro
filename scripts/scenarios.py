#!/usr/bin/env python3
"""NIVI Factory v0.19: scripted scenarios — parameter sweeps over the operating domain, OpenSCENARIO export and a
coverage table. Shared by liverun.py (live / twin runs) and specsim.py (spec simulation before H1).

A plan scenario may carry a `sweep:` of dotted paths into the scenario; it expands into one concrete variant per
combination (cartesian product), id `<id>-<short values>` (e.g. S8c-v30-d60-walker). The criteria judge maps every
variant back to its §13 scenario (criteria.scenario_of), so the UC's §13 criteria apply to every variant.

    - id: S8c
      sweep:
        drive.speed_kmh: [30, 50]
        stimulus.distance_m: [60, 80]
        stimulus.target: [vehicle, walker]
      stimulus: {type: carla, template: spawn_ahead, target: vehicle, distance_m: 60, say: "..."}

  expand  PLAN.yaml                    print the expanded scenario ids and their parameters
  xosc    PLAN.yaml --out DIR [--town Town10HD_Opt]
                                       one OpenSCENARIO 1.0 file per variant (ego + target, init speed, stop trigger);
                                       for CARLA ScenarioRunner when it is installed (not needed by the factory driver)
  coverage REPORT.json PLAN.yaml       parameter × verdict table (markdown)
"""
import argparse
import copy
import itertools
import json
import re
import sys
from pathlib import Path
from xml.sax.saxutils import escape

import yaml

SHORT = {"drive.speed_kmh": "v", "stimulus.distance_m": "d", "stimulus.target": "", "stimulus.blueprint": "",
         "world.weather": "w", "stimulus.target_speed_kmh": "tv"}
MAX_VARIANTS = 48            # per scenario: a sweep is a sample of the domain, not an exhaustive grid


def _set(d, path, v):
    cur = d
    parts = path.split(".")
    for p in parts[:-1]:
        cur = cur.setdefault(p, {})
    cur[parts[-1]] = v


def _short(path, v):
    s = re.sub(r"[^A-Za-z0-9.]+", "", str(v).split(".")[-1] if "." in str(v) and not re.match(r"^\d", str(v)) else str(v))
    s = s.replace(".", "p")
    return f"{SHORT.get(path, path.split('.')[-1][:2])}{s}"


def expand(scenarios):
    """Scenarios with `sweep:` -> concrete variants; others unchanged. Raises ValueError on a too large sweep."""
    out = []
    for s in scenarios or []:
        sw = s.get("sweep")
        if not sw:
            out.append(s)
            continue
        keys = list(sw)
        combos = list(itertools.product(*[sw[k] if isinstance(sw[k], list) else [sw[k]] for k in keys]))
        if len(combos) > MAX_VARIANTS:
            raise ValueError(f"scenario {s.get('id')}: sweep of {len(combos)} variants > {MAX_VARIANTS}")
        for combo in combos:
            v = copy.deepcopy({k: x for k, x in s.items() if k != "sweep"})
            params = dict(zip(keys, combo))
            for k, x in params.items():
                _set(v, k, x)
            v["id"] = f"{s['id']}-" + "-".join(_short(k, x) for k, x in params.items())
            v["variant_of"], v["params"] = s["id"], params
            out.append(v)
    return out


def xosc(v, town="Town10HD_Opt"):
    """A minimal OpenSCENARIO 1.0 document of one variant (ego cruise + target ahead on the ego lane)."""
    st, dr = v.get("stimulus") or {}, v.get("drive") or {}
    speed = float(dr.get("speed_kmh", 30)) / 3.6
    dist = float(st.get("distance_m", 60))
    tspeed = float(st.get("target_speed_kmh", 0)) / 3.6
    target = st.get("target", "vehicle")
    cat = {"walker": "Pedestrian", "static": "MiscObject"}.get(target, "Vehicle")
    bp = st.get("blueprint") or {"vehicle": "vehicle.audi.a2", "two_wheeler": "vehicle.yamaha.yzf",
                                 "walker": "walker.pedestrian.0001", "static": "static.prop.container"}.get(target)
    weather = (v.get("world") or {}).get("weather", "ClearNoon")
    maxs = float(dr.get("max_s", 30))
    if cat == "Pedestrian":
        tgt = (f'<Pedestrian name="{escape(bp)}" model="{escape(bp)}" mass="80" pedestrianCategory="pedestrian">'
               '<ParameterDeclarations/><BoundingBox><Center x="0" y="0" z="0.9"/><Dimensions width="0.6" length="0.6" '
               'height="1.8"/></BoundingBox><Properties/></Pedestrian>')
    elif cat == "MiscObject":
        tgt = (f'<MiscObject name="{escape(bp)}" miscObjectCategory="obstacle" mass="500"><ParameterDeclarations/>'
               '<BoundingBox><Center x="0" y="0" z="1"/><Dimensions width="2" length="2" height="2"/></BoundingBox>'
               '<Properties/></MiscObject>')
    else:
        tgt = (f'<Vehicle name="{escape(bp)}" vehicleCategory="car"><ParameterDeclarations/><Performance maxSpeed="69" '
               'maxAcceleration="10" maxDeceleration="10"/><BoundingBox><Center x="1.5" y="0" z="0.9"/><Dimensions '
               'width="2.1" length="4.5" height="1.8"/></BoundingBox><Axles><FrontAxle maxSteering="0.5" wheelDiameter="0.6" '
               'trackWidth="1.8" positionX="3.1" positionZ="0.3"/><RearAxle maxSteering="0" wheelDiameter="0.6" '
               'trackWidth="1.8" positionX="0" positionZ="0.3"/></Axles><Properties/></Vehicle>')
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!-- NIVI Factory v0.19: scenario {escape(v['id'])} (variant of {escape(str(v.get('variant_of', v['id'])))}); params {escape(json.dumps(v.get('params', {})))} -->
<OpenSCENARIO>
  <FileHeader revMajor="1" revMinor="0" date="2026-01-01T00:00:00" description="{escape(v['id'])}" author="NIVI Factory"/>
  <ParameterDeclarations/>
  <CatalogLocations/>
  <RoadNetwork><LogicFile filepath="{escape(town)}"/><SceneGraphFile filepath=""/></RoadNetwork>
  <Entities>
    <ScenarioObject name="hero"><Vehicle name="vehicle.lincoln.mkz_2020" vehicleCategory="car"><ParameterDeclarations/>
      <Performance maxSpeed="69" maxAcceleration="10" maxDeceleration="10"/><BoundingBox><Center x="1.5" y="0" z="0.9"/>
      <Dimensions width="2.1" length="4.5" height="1.8"/></BoundingBox><Axles><FrontAxle maxSteering="0.5" wheelDiameter="0.6"
      trackWidth="1.8" positionX="3.1" positionZ="0.3"/><RearAxle maxSteering="0" wheelDiameter="0.6" trackWidth="1.8"
      positionX="0" positionZ="0.3"/></Axles><Properties><Property name="type" value="ego_vehicle"/></Properties></Vehicle></ScenarioObject>
    <ScenarioObject name="target">{tgt}</ScenarioObject>
  </Entities>
  <Storyboard>
    <Init><Actions>
      <GlobalAction><EnvironmentAction><Environment name="{escape(weather)}"><TimeOfDay animation="false" dateTime="2026-06-01T12:00:00"/>
        <Weather cloudState="free"><Sun intensity="0.85" azimuth="0" elevation="1.31"/><Fog visualRange="100000.0"/>
        <Precipitation precipitationType="dry" intensity="0.0"/></Weather><RoadCondition frictionScaleFactor="1.0"/></Environment>
      </EnvironmentAction></GlobalAction>
      <Private entityRef="hero"><PrivateAction><LongitudinalAction><SpeedAction>
        <SpeedActionDynamics dynamicsShape="step" value="0" dynamicsDimension="time"/>
        <SpeedActionTarget><AbsoluteTargetSpeed value="{speed:.2f}"/></SpeedActionTarget></SpeedAction></LongitudinalAction></PrivateAction></Private>
      <Private entityRef="target"><PrivateAction><TeleportAction><Position><RelativeLanePosition entityRef="hero" dLane="0"
        ds="{dist:.1f}" offset="0"/></Position></TeleportAction></PrivateAction>
        <PrivateAction><LongitudinalAction><SpeedAction><SpeedActionDynamics dynamicsShape="step" value="0" dynamicsDimension="time"/>
        <SpeedActionTarget><AbsoluteTargetSpeed value="{tspeed:.2f}"/></SpeedActionTarget></SpeedAction></LongitudinalAction></PrivateAction></Private>
    </Actions></Init>
    <Story name="nivi"><Act name="run"><ManeuverGroup maximumExecutionCount="1" name="none"><Actors selectTriggeringEntities="false"/></ManeuverGroup>
      <StartTrigger><ConditionGroup><Condition name="start" delay="0" conditionEdge="rising"><ByValueCondition>
        <SimulationTimeCondition value="0" rule="greaterThan"/></ByValueCondition></Condition></ConditionGroup></StartTrigger></Act></Story>
    <StopTrigger><ConditionGroup><Condition name="end" delay="0" conditionEdge="rising"><ByValueCondition>
      <SimulationTimeCondition value="{maxs:.0f}" rule="greaterThan"/></ByValueCondition></Condition></ConditionGroup></StopTrigger>
  </Storyboard>
</OpenSCENARIO>
"""


def coverage(verdicts, variants):
    """Markdown: one table per swept scenario, a row per variant with its parameters and verdict."""
    by = {}
    for v in variants:
        if v.get("variant_of"):
            by.setdefault(v["variant_of"], []).append(v)
    out = []
    for sid, vs in by.items():
        keys = list(vs[0]["params"])
        out += [f"### {sid}: {len(vs)} variants", "", "| variant | " + " | ".join(keys) + " | verdict |",
                "|---|" + "---|" * len(keys) + "---|"]
        for v in vs:
            out.append(f"| {v['id']} | " + " | ".join(str(v['params'][k]) for k in keys) +
                       f" | {verdicts.get(v['id'], 'NOT RUN')} |")
        n = sum(1 for v in vs if verdicts.get(v["id"]) == "PASS")
        out += ["", f"{n}/{len(vs)} variants PASS", ""]
    return "\n".join(out)


def load_plan(p):
    c = yaml.safe_load(Path(p).read_text()) or {}
    return c, expand(c.get("scenarios", []))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("expand"); p.add_argument("plan")
    p = sp.add_parser("xosc"); p.add_argument("plan"); p.add_argument("--out", required=True); p.add_argument("--town", default="Town10HD_Opt")
    p = sp.add_parser("coverage"); p.add_argument("report"); p.add_argument("plan")
    a = ap.parse_args()
    c, vs = load_plan(a.plan)
    if a.cmd == "expand":
        for v in vs:
            print(f"{v['id']:<36} {json.dumps(v.get('params', {}))}")
        print(f"{len(vs)} scenarios")
    elif a.cmd == "xosc":
        out = Path(a.out)
        out.mkdir(parents=True, exist_ok=True)
        town = (c.get("world") or {}).get("town") or a.town
        for v in vs:
            if (v.get("stimulus") or {}).get("type") == "carla":
                (out / f"{v['id']}.xosc").write_text(xosc(v, town))
        print(f"{len(list(out.glob('*.xosc')))} OpenSCENARIO files in {out}")
    elif a.cmd == "coverage":
        print(coverage(json.loads(Path(a.report).read_text()).get("scenarios", {}), vs))


if __name__ == "__main__":
    main()
