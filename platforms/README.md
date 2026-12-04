# Certified ECU platforms (NIVI Factory v0.19)

One folder per platform: `platform.yaml` (definition: components, image name, certification suite) and
`versions/<v>.yaml` (immutable versions; evidence under `versions/<v>/`). Tool: `scripts/nivi_platform.py`.
A feature pins a version (`<spec>/04-readiness/platforms.yaml`) and adds app packages; a change to a platform
component is a platform change: new candidate version + new image tag, re-certified with every consumer feature,
released by the PO only. Applies to every feature of the factory.
