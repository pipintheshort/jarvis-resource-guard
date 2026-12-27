# Changelog

## 0.1.1 (unpublished candidate)

- Deny contradictory disk telemetry in START and FLOOR.
- Reject snapshot disk/GPU request mismatches.
- Add 15 synthetic regression tests.
- Update documentation and pin CI actions to verified release commits.
- Disable persisted checkout credentials in CI.

## 0.1.0 (public preview, 2026-12-25)

- Immutable snapshots and strict byte-based two-phase resource policies.
- Native Windows x64 RAM/commit/disk/CPU observations and optional installed
  NVIDIA GPU telemetry; explicit CPU-only and unavailable states.
- Explainable START/FLOOR decisions, human and JSON/JSON Lines CLI modes,
  bounded observation-only watch loop.
- Synthetic validation tests, offline package builder, installation
  instructions and Windows CI (Python 3.11–3.13 passed). No universal platform
  compatibility claim.
- No workload launch, termination of other processes, model management,
  persistent log, network telemetry, or external runtime dependencies.
