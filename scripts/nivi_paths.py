"""NIVI Factory v0.20: every machine path in one place, so the factory runs from any clone on any PC.

HOME (the factory) = $NIVI_HOME, else the clone this file is in. Paths come from, in order:
  env NIVI_<KEY>  >  config.local.yaml (this machine only, not in git; `install.sh --autoverse <dir>` writes it)  >  config.yaml
`~` and $VARS are expanded; a relative path is relative to HOME. The autoverse checkout is also searched in the usual
places when the configured one is missing. Nothing here requires a path to exist: callers check and report what is
missing (`install.sh check`, `xdl_bridge.py doctor`).
"""
import os
from pathlib import Path

import yaml

HOME = Path(os.environ.get("NIVI_HOME") or Path(__file__).resolve().parents[1]).expanduser()


def _load(name):
    try:
        return yaml.safe_load((HOME / name).read_text()) or {}
    except OSError:
        return {}


def config():
    """v0.22: config.yaml with the factory's learnt ECU catalogue entries (knowledge/catalogue/<ecu>.yaml, written by
    the harvest step) merged over liverun.ecu_runtime, so config.yaml itself is never rewritten."""
    cfg = _load("config.yaml")
    rt = cfg.setdefault("liverun", {}).setdefault("ecu_runtime", {}) if isinstance(cfg, dict) else {}
    for f in sorted((HOME / "knowledge" / "catalogue").glob("*.yaml")):
        try:
            entry = yaml.safe_load(f.read_text()) or {}
        except (OSError, yaml.YAMLError):
            continue
        rt[f.stem] = {**(rt.get(f.stem) or {}), **entry}
    return cfg


def merged(section):
    """config.yaml <section> with config.local.yaml <section> on top (one level deep)."""
    base, local = _load("config.yaml").get(section) or {}, _load("config.local.yaml").get(section) or {}
    return {**base, **local}


def _expand(v):
    p = Path(os.path.expandvars(str(v))).expanduser()
    return p if p.is_absolute() else HOME / p


def path(key, default):
    """paths.<key>: env NIVI_<KEY>, config.local.yaml, config.yaml, else default."""
    return _expand(os.environ.get(f"NIVI_{key.upper()}") or merged("paths").get(key) or default)


def _vnext_ws():
    return _expand(os.environ.get("XVERSE_WS") or merged("vnext").get("workspace") or "~/xverse-ws")


def is_autoverse(p):
    return (p / "run_autoverse.py").is_file() or (p / "autoverse.repos").is_file()


def _autoverse():
    """The configured checkout if it is one; else the first autoverse found in the usual places; else the configured
    path (reported missing by install.sh)."""
    want = path("autoverse", str(_vnext_ws() / "autoverse"))
    if is_autoverse(want):
        return want
    # v0.26 (P-003, constitution v1.12): the factory works on the new X-Verse only; ~/autoverse is the PO's personal
    # demo tree and never a fallback
    for c in (_vnext_ws() / "autoverse",):
        if is_autoverse(c):
            return c
    return want


VNEXT_WS = _vnext_ws()          # the new X-Verse workspace (constitution v1.12 rule 1b): read + deploy-to-test only
AUTOVERSE = _autoverse()        # its `autoverse` tree (the pinned install), the factory's clone source
DEPLOY_ROOT = VNEXT_WS          # v0.26: delivery targets are relative to the workspace (autoverse/<repo>, xverse-studio)
TRYOUT = path("tryout_root", "~/xverse-tryout")
XVERSE_KB = path("xverse_kb", "~/xverse-kb")
SCORE_KB = path("score_kb", "~/score-kb")
# the factory's own catalog (signal_catalog.py build, from AUTOVERSE); the KB's copy only as a fallback
CATALOG_DIR = Path(os.environ.get("NIVI_CATALOG_OUT") or HOME / "cache" / "catalog")
if not (CATALOG_DIR / "signal-catalog.json").is_file() and (XVERSE_KB / "catalog" / "signal-catalog.json").is_file():
    CATALOG_DIR = XVERSE_KB / "catalog"
SIGNAL_CATALOG_JSON = CATALOG_DIR / "signal-catalog.json"
SIGNAL_CATALOG_MD = CATALOG_DIR / "signal-catalog.md"


if __name__ == "__main__":       # v0.22: shell access, e.g. `python3 nivi_paths.py vnext_ws`
    import sys as _sys
    _keys = {"vnext_ws": lambda: VNEXT_WS, "deploy_root": lambda: DEPLOY_ROOT, "autoverse": lambda: AUTOVERSE, "tryout": lambda: TRYOUT, "home": lambda: HOME}
    if len(_sys.argv) != 2 or _sys.argv[1] not in _keys:
        _sys.exit("usage: nivi_paths.py " + "|".join(_keys))
    print(_keys[_sys.argv[1]]())


def lock_alive(lk):
    """v0.27.1 (audit #16): the single run.lock check of the factory (phaseb.py, fastlane.py, the board). A lock counts
    only while its pid lives AND that process is a Phase B run (`phaseb.py` in its command line): a stopped run leaves
    run.lock behind, and a recycled pid of another program must not look like a live run."""
    lk = Path(lk)
    try:
        t = lk.read_text().strip() if lk.exists() else ""
    except OSError:
        return False
    if not t.isdigit():
        return False
    try:
        return b"phaseb.py" in (Path("/proc") / t / "cmdline").read_bytes()
    except OSError:
        return False
