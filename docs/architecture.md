# Architecture

The pure policy engine consumes immutable snapshots, not ambient process
state. An observation consists of a UTC timestamp, same-process monotonic
start and completion times, provider, RAM, commit, explicit fixed local disks,
optional GPU metrics, CPU utilization and finite error code set. All required
values must be present, bounded and internally consistent. Freshness is
checked against both clocks; snapshots are not transferable across different
monotonic clock domains for admission.

The policy schema requires both START and FLOOR and enforces stricter START
conditions. Evaluation emits per-metric PASS / VIOLATED / UNAVAILABLE and
a decision (ALLOW / BLOCK / STOP_REQUIRED). Missing required telemetry has
exit code 11, even if another known threshold is violated; all checks are
retained. The engine is pure except for reading clocks when not injected.

WindowsBackend obtains installed OS counters with ctypes. The optional NVIDIA
adapter restricts the executable search to known installed vendor locations
and a fixed query. FakeBackend is a synthetic library provider for tests; the
CLI never selects it. Capture results are validated before evaluation.

CLI snapshot prints observations; check performs a single evaluation; watch
runs a bounded sequence of FLOOR evaluations and stops after the first
denial. A monitor signal is not permission to stop any process. A separately
approved application may decide how to handle that signal. There is no
manager, process supervisor, network listener or persistent configuration
service.

Python's standard library supplies the pure-Python package and the small
PEP 517 build backend. The backend allowlists exact source files for the
wheel and source distribution and uses relative archive members with
deterministic timestamps. It supports only this project's fixed metadata
and intentionally does not implement editable/dependency builds.
