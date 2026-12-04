# NIVI harness image for vecu/s-core (Bazel). Context: the clone's cc_s-core/.
# Dependencies are fetched and the code is built at IMAGE BUILD time (network allowed),
# so `bazel test` in the harness test step runs with --network none.
FROM ghcr.io/eclipse-score/devcontainer:v1.11.0
USER root
WORKDIR /home/source/cc_s-core
COPY . .
# score_devcontainer 1.11.1: the GitHub archive no longer matches the registry checksum. The original archive is seeded
# into a repository cache from the deployed eclipse-s-core-bazel-cache volume (copied read-only into the clone's
# untracked .nivi-repo-cache/); Bazel still verifies it against the locked sha256.
RUN mkdir -p /opt/repo-cache && cp -r .nivi-repo-cache/. /opt/repo-cache/ && rm -rf .nivi-repo-cache \
 && echo 'common --repository_cache=/opt/repo-cache' >> /root/.bazelrc
# //score/tests (feature integration tests) is not built by make.sh and is excluded.
RUN bazel build --build_tests_only -- //score/... -//score/tests/...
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
