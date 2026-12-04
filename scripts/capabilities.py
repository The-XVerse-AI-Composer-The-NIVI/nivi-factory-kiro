#!/usr/bin/env python3
"""NIVI Factory capability matrix (audit 2026-11-14, guard "route a finding only to a role whose writes cover the fix").

ROLE_WRITES says which artefacts each Phase B role may change; `who_can_fix(target)` maps a review / integration
finding target to the role that can fix it, else "PO" (a human node at once, no team attempt that cannot succeed:
REQ-001 SCORE-COM and REQ-002 PR-007 sent a builder after test and requirement findings it may not touch).

  capabilities.py who <target>       e.g. code | tests | requirement | environment | harness | ownership
  capabilities.py table              the matrix

How to wire (engineer A, routing in crew()/_crew() and the B11 cause routing, phaseb.py):
    import capabilities
    role = capabilities.who_can_fix(target)          # target from major_targets() / the test analyst's cause
    if role == "PO": raise Human(...)                # environment, ownership, harness known_red: never a team attempt
    elif role == "trs-writer": fast lane (P-004)     # requirement gap
    elif role == "test-writer": C4b return           # tests
    else: builder attempt                            # code
  and `capabilities.may_write(role, artefact)` to refuse e.g. a builder's change to harness.yaml / tests.yaml / TRS
  (audit #9). For a set of targets use `fixers(targets)`: several roles -> run them in ROUTE_ORDER
  (requirement before tests before code), any "PO" -> node first.
"""
import argparse
import sys

# artefact kinds (what a path is classified as by the caller, e.g. phaseb's owned paths / tdir / TRS file)
SRC, TESTS, TESTS_YAML, TRS, CR, HARNESS_KNOWN_RED, HARNESS, OWNED_PATHS, ENVIRONMENT, REVIEW, ARCH = (
    "owned-src", "tests", "tests.yaml", "trs", "changes/CR", "harness.yaml:known_red", "harness.yaml",
    "packages:owned_paths", "environment", "review", "architecture")
# P-006: the SIA's evidence (03-system-architecture/sia/, boundary answers, shared facts, CR drafts for the conductor)
INTEGRATION = "integration-evidence"

ROLE_WRITES = {
    "builder": {SRC},                                       # only the package's owned source paths
    "test-writer": {TESTS, TESTS_YAML},
    "trs-writer": {TRS, CR},
    "sw-architect": {ARCH, TRS, HARNESS},                   # B2: contract, TRS, harness files (before the freeze)
    "code-reviewer": set(),
    "sw-reviewer": set(),
    "test-analyst": set(),
    "system-integration-architect": {INTEGRATION},          # P-006: facts between ECUs; proposes CRs, changes no box
    "PO": {ENVIRONMENT, HARNESS_KNOWN_RED, OWNED_PATHS, HARNESS, CR},
    "conductor": {ENVIRONMENT, HARNESS_KNOWN_RED, OWNED_PATHS, HARNESS},
}

# finding target -> the artefact a fix has to change
TARGET_NEEDS = {
    "code": SRC,
    "tests": TESTS,
    "test": TESTS,
    "requirement": TRS,
    "requirements": TRS,
    "requirement-gap": TRS,
    "environment": ENVIRONMENT,
    "env": ENVIRONMENT,
    "harness": HARNESS,
    "known-red": HARNESS_KNOWN_RED,
    "ownership": OWNED_PATHS,
    "needs-paths": OWNED_PATHS,
    "frozen-tests": TESTS,
    "boundary": INTEGRATION,          # P-006: a question about another ECU / bridge / network / another team's build
    "integration": INTEGRATION,       # P-006: a failure whose evidence spans more than one ECU
    "cross-ecu": INTEGRATION,
}
TEAM_ROLES = ("trs-writer", "test-writer", "builder")       # the roles a crew can route to, also the ROUTE_ORDER
ROUTE_ORDER = TEAM_ROLES
FACTORY_ROLES = ("system-integration-architect",)            # P-006: answers / diagnoses, never a team attempt


def may_write(role, artefact):
    return artefact in ROLE_WRITES.get(role, set())


def who_can_fix(target):
    """The team role whose writes cover a fix of `target`, else "PO" (unknown targets too: a human decides)."""
    need = TARGET_NEEDS.get(str(target or "").strip().lower())
    for role in TEAM_ROLES + FACTORY_ROLES:
        if need and may_write(role, need):
            return role
    return "PO"


def fixers(targets):
    """Roles for a set of targets, in routing order; "PO" first when any target needs the PO."""
    roles = {who_can_fix(t) for t in targets}
    return (["PO"] if "PO" in roles else []) + [r for r in ROUTE_ORDER if r in roles]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("who")
    w.add_argument("target")
    sub.add_parser("table")
    a = ap.parse_args(argv)
    if a.cmd == "who":
        print(who_can_fix(a.target))
    else:
        for r, ws in ROLE_WRITES.items():
            print(f"{r:14} {', '.join(sorted(ws)) or '(none)'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
