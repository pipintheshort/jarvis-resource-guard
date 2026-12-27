# JARVIS Resource Guard

A small, offline resource guard for admission and runtime observation of
memory-intensive workloads on Windows x64. It makes the distinction between
**START** eligibility and **FLOOR** runtime limits explicit. No model, agent,
network API or workload manager is needed.

**v0.1.1 candidate (not yet published).** Version 0.1.0 was published as a preview on 2026-12-25. Hardware validation below refers to v0.1.0. Demonstrated on Windows 10 x64, CPython 3.11.8,
with the installed NVIDIA command-line telemetry utility. CPU-only mode was
exercised on the same computer (not on separate GPU-less hardware).
Windows 11, other Python versions, non-NVIDIA adapters and different GPU or
driver combinations have not yet been independently tested. This is not a
security sandbox, hard resource reservation, or guarantee against OOM.

## Install locally

Use a fresh virtual environment with a maintained x64 Python interpreter
(3.11 or newer required by the package metadata). From this checked-out source
directory, no downloadable build/runtime dependencies are needed:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip --isolated install --no-index --no-deps --no-build-isolation --no-cache-dir .
.\.venv\Scripts\jarvis-resource-guard.exe --version
```

If the Python launcher is unavailable, substitute your installed Python
executable. No administrator rights, driver installation, or system Python
changes are required by this package. Python supplied by the user must already
include pip (or a compatible wheel installer). For a reproducible local build,
see [docs/reproducibility.md](docs/reproducibility.md).

## Quickstart

```powershell
# Observe RAM, commit, CPU and system drive; skip NVIDIA explicitly.
jarvis-resource-guard snapshot --cpu-only --json
# Observe all NVIDIA devices plus specifically selected local fixed disks.
jarvis-resource-guard snapshot --disk C --json
# Copy one of the fictitious example policies into a local file.
Copy-Item examples/policy.cpu-only.json local-policy.json
# Edit its X disk label to the desired fixed local drive, and set real thresholds.
jarvis-resource-guard check --policy local-policy.json --phase start
jarvis-resource-guard check --policy local-policy.json --phase floor --json
jarvis-resource-guard watch --policy local-policy.json --interval 1 --count 30 --json
```

Alternatively use `python -m jarvis_resource_guard`. Select NVIDIA mode in
a policy to require a GPU. If several GPUs are reported, specify `gpu_index`;
the device index is a driver-reported ephemeral index, not a durable identity.
CPU-only policies never call NVIDIA and never assert GPU readiness.

## Policy format

See [examples/policy.cpu-only.json](examples/policy.cpu-only.json) and
[examples/policy.nvidia.json](examples/policy.nvidia.json). These are **invented
examples**, not hardware recommendations. Every byte value is an integer
(1 MiB = 1,048,576 bytes); GPU temperature is integer degrees Celsius;
limits are inclusive minimums, while temperature is an exclusive maximum.
START minimums must be at least FLOOR minimums and START maximum temperature
must be no higher than FLOOR maximum temperature. Use the same fixed local
drive letters in both phases. `max_age_s` is 1–60 seconds; the capture's
start time is used so slow/stale samples cannot pass. GPU-only values and
`gpu_index` must be null in CPU-only policies. JSON rejects duplicates,
unknown keys, floating-point limits, NaN, infinity, booleans and inconsistent
telemetry. No automatic disk/driver discovery beyond the system drive default
and known NVIDIA installation locations.

## Decisions and return codes

| Code | Meaning |
|---:|---|
| 0 | All required checks pass (ALLOW), or a complete snapshot. |
| 10 | Threshold violation: BLOCK for START, STOP_REQUIRED for FLOOR. |
| 11 | Required telemetry unavailable, invalid, stale or unsupported: deny. |
| 12 | Invalid policy/arguments. |
| 130 | Interrupted. |

The text output identifies each tested metric. JSON decision output includes
schema version, policy ID, phase, decision, exit code and observed/threshold
values with PASS / VIOLATED / UNAVAILABLE statuses. Example (fictional):

```json
{"schema_version":1,"policy_id":"example","phase":"start","decision":"BLOCK","exit_code":10,"checks":[{"metric":"ram_available_bytes","observed":500,"limit":1000,"comparator":">=","status":"VIOLATED"}]}
```

`watch` evaluates only FLOOR, reports one observation per line in JSON
Lines mode, waits the requested interval between captures, and stops on the
first denial. Count defaults to 60 and is bounded to 1–10,000; interval is
0.25–60 seconds. It **does not stop any running workload or third-party
process**. A wrapper may call START before launching work and choose how to
handle the runtime notification. START is not an atomic resource reservation.

## Safety and privacy

The Windows adapter reads documented Win32 counters. NVIDIA queries use an
installed vendor executable in a known system location (no PATH search,
shell, argument injection or network requests; bounded output and timeout).
Neither driver nor model weights are included. Only the telemetry helper
process created by this program can be cleaned up if it times out.
Policy files must reside on a local fixed drive; drive-root measurements
do not read user files. The program emits observations only to stdout/stderr,
does not log persistently, and emits no host names, GPU UUIDs, serial numbers,
or user paths. Output can still reveal local capacity and chosen drive
letters; retain it privately unless appropriate to share.

Windows Commit is system-wide reserved memory, not physical RAM or the
current file size of the page file. GPU driver memory accounting can differ
under WDDM. CPU utilization is unavailable on the first capture, as a
second time sample is required. See [metrics](docs/metrics.md),
[architecture](docs/architecture.md), [limitations](docs/limitations.md),
and [reproducibility](docs/reproducibility.md).

## Development

```powershell
$env:PYTHONPATH="src"
python -B -m unittest discover -s tests -v
```

These tests use synthetic fixtures for edge cases and an optional separate
live smoke test is described in the reproducibility document. CI configuration
for v0.1.0 passed Windows jobs on Python 3.11, 3.12 and 3.13. The updated candidate workflow has not run remotely.

MIT license for the application source: see
[LICENSE](LICENSE). Copyright-holder confirmation and provenance review remain owner responsibilities. No third-party binary is licensed
or redistributed by this repository. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
