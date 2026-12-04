# NIVI harness BASE image for vecu/s-core (design §21.5): toolchain + seeded repository cache + junit-merge, but
# no sources and no build. `harness.py check` copies the working tree in at run time and builds with a persistent
# Bazel cache volume, so a check is incremental (only changed targets rebuild) and no 20+ GB image is exported.
# Context: the clone's cc_s-core/ (only .nivi-repo-cache is copied).
FROM ghcr.io/eclipse-score/devcontainer:v1.11.0
USER root
WORKDIR /home/source/cc_s-core
COPY .nivi-repo-cache /opt/repo-cache
RUN cat > /usr/local/bin/junit-merge.py <<'PY'
# Merge Bazel per-target test.xml into one JUnit file (A7 r3 m-22: ElementTree, whole <testcase> elements;
# errors are counted as failures; a target whose test.xml is missing or unparsable counts as 1 failure).
import sys, pathlib, xml.etree.ElementTree as ET
root, out = pathlib.Path(sys.argv[1]).resolve(), pathlib.Path(sys.argv[2])
suite = ET.Element("testsuite", name="vecu-s-core")
tests = fails = 0
for f in sorted(root.rglob("test.xml")):
    target = str(f.parent.relative_to(root))
    try:
        x = ET.parse(f).getroot()
    except ET.ParseError as e:
        tc = ET.SubElement(suite, "testcase", classname=target, name="test.xml")
        ET.SubElement(tc, "failure", message=f"unparsable test.xml: {e}")
        tests += 1; fails += 1; continue
    for tc in x.iter("testcase"):
        tests += 1
        bad = tc.findall("failure") + tc.findall("error")
        for b in tc.findall("error"):
            b.tag = "failure"
        if bad:
            fails += 1
        suite.append(tc)
suite.set("tests", str(tests)); suite.set("failures", str(fails))
out.parent.mkdir(parents=True, exist_ok=True)
ET.ElementTree(suite).write(out, encoding="utf-8", xml_declaration=True)
PY
