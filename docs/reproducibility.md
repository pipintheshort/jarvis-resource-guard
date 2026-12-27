# Reproducibility

Run deterministic tests from the repository with only the standard library:

```powershell
$env:PYTHONPATH="src"
python -B -m unittest discover -s tests -v
```

To build without downloading any backend:

```powershell
New-Item -ItemType Directory -Name dist
python -B -c "import build_backend; print(build_backend.build_wheel('dist')); print(build_backend.build_sdist('dist'))"
python -m venv .venv
.\.venv\Scripts\python.exe -m pip --isolated install --no-index --no-deps --no-build-isolation --no-cache-dir .
.\.venv\Scripts\python.exe -I -B -m jarvis_resource_guard --version
```

The embedded PEP 517 backend emits a standards-formatted wheel and sdist
from allowlisted files (stable relative names, no platform-specific paths,
wheel RECORD hashes, deterministic timestamps and compression). The build is
not a generic packaging project generator. No editable-install hook.

For an optional live smoke on supported Windows, run
`snapshot --cpu-only --json`, then `snapshot --json` for NVIDIA; compare
available/total RAM and commit with the Windows Task Manager Performance tab
around the same time, and verify selected fixed disks. Expect some temporal
variation; compare units explicitly. Copy an example policy to a separate
local file and replace the fictitious X letter/thresholds with values suited
to the test. Use `check --phase start` and a bounded `watch --interval 1 --count 2`
to verify output. Negative tests should modify synthetic data or policy
thresholds in isolated tests, not exhaust host RAM/VRAM or heat the GPU.

No binary artifacts, telemetry logs or real host configuration belong in
a public source archive. GitHub Actions passed for v0.1.0; the candidate workflow is not yet run;
hardware NVIDIA telemetry is tested separately, not assumed in generic CI.
