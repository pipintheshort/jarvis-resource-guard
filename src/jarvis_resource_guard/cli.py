"""Resource Guard command-line interface. Emits explicit decision exit codes."""
from __future__ import annotations
import argparse
import json
import math
import os
from pathlib import Path
import sys
from . import __version__
from .types import Snapshot, ValidationError, disk_label
from .policy import Phase, parse_policy, evaluate
from .monitor import watch, get_snapshot
from .backends.windows import WindowsBackend, WinApi, default_disk_label

class Parser(argparse.ArgumentParser):
    def error(self, message):
        # Avoid echoing arbitrary input (paths, policy values or invalid flags).
        self.print_usage(sys.stderr)
        self.exit(12, "invalid arguments; run --help\n")

def build_parser():
    parser = Parser(prog="jarvis-resource-guard",
                    description="Offline observation-based resource guard")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True, parser_class=Parser)
    snap = commands.add_parser("snapshot", help="observe local resource counters")
    snap.add_argument("--json", action="store_true")
    snap.add_argument("--disk", action="append", metavar="LETTER",
                      help="fixed local disk letter; repeat for multiple")
    snap.add_argument("--cpu-only", action="store_true", help="skip NVIDIA telemetry")
    check = commands.add_parser("check", help="evaluate a START/FLOOR policy")
    check.add_argument("--policy", required=True, metavar="FILE")
    check.add_argument("--phase", required=True, choices=[item.value for item in Phase])
    check.add_argument("--json", action="store_true")
    monitor = commands.add_parser("watch", help="report bounded runtime FLOOR observations")
    monitor.add_argument("--policy", required=True, metavar="FILE")
    monitor.add_argument("--interval", type=float, default=1.0, metavar="SECONDS")
    monitor.add_argument("--count", type=int, default=60, metavar="COUNT")
    monitor.add_argument("--json", action="store_true")
    return parser

def _read_policy(path):
    """Only a user-supplied policy on a fixed local Windows drive."""
    if os.name != "nt":
        raise ValidationError("policy file requires supported Windows platform")
    try:
        raw = Path(path)
        # Evaluate the lexical drive before resolving to avoid an UNC lookup.
        full = Path(os.path.abspath(raw))
        api = WinApi()
        if (len(full.drive) != 2 or full.drive[1] != ":" or
                not api.is_local_fixed_disk(full.drive[0].upper())):
            raise ValidationError("policy must be on a fixed local drive")
        # No alternate data streams or reparse hops in a policy path.
        import stat
        if any(":" in part for part in full.parts[1:]):
            raise ValidationError("alternate streams not allowed")
        for candidate in (*reversed(full.parents), full):
            attrs = candidate.lstat()
            if getattr(attrs, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise ValidationError("policy reparse point rejected")
        if not full.is_file():
            raise ValidationError("policy must be a regular file")
        with full.open("rb") as stream:
            data = stream.read(65537)
        return parse_policy(data)
    except (OSError, ValueError, RuntimeError) as exc:
        raise ValidationError("invalid policy file or schema") from exc

def _dump(obj, stream):
    print(json.dumps(obj, ensure_ascii=True, allow_nan=False, sort_keys=True,
                     separators=(",", ":")), file=stream, flush=True)

def _metric(name, value, stream, unit="bytes"):
    print(name + ": " + ("UNAVAILABLE" if value is None else str(value) + " " + unit), file=stream)

def print_snapshot(snapshot, stream):
    print("Provider: " + snapshot.provider + " | UTC " + snapshot.created_utc.isoformat(), file=stream)
    for metric in ("ram_available_bytes", "ram_total_bytes", "commit_committed_bytes",
                   "commit_limit_bytes", "commit_headroom_bytes"):
        _metric(metric, getattr(snapshot, metric), stream)
    _metric("cpu_utilization", snapshot.cpu_utilization_basis_points, stream, "basis points")
    for disk in snapshot.disks:
        _metric("disk." + disk.label + ".free", disk.free_bytes, stream)
        _metric("disk." + disk.label + ".total", disk.total_bytes, stream)
    if not snapshot.gpu_requested:
        print("NVIDIA: not requested (CPU-only)", file=stream)
    elif not snapshot.gpus:
        print("NVIDIA: UNAVAILABLE", file=stream)
    for gpu in snapshot.gpus:
        prefix = "gpu." + str(gpu.index)
        for metric in ("free_bytes", "total_bytes", "used_bytes", "temperature_c", "utilization_percent"):
            unit = "C" if metric == "temperature_c" else "%" if metric == "utilization_percent" else "bytes"
            _metric(prefix + "." + metric, getattr(gpu, metric), stream, unit)
    if snapshot.errors:
        print("Source status: " + ", ".join(snapshot.errors), file=stream)

def print_decision(decision, stream):
    print(decision.status + " | " + decision.policy_id + " | " + decision.phase.value.upper(),
          file=stream)
    for check in decision.checks:
        if check.limit is None:
            print(check.metric + ": " + check.status, file=stream)
        else:
            val = "UNAVAILABLE" if check.observed is None else str(check.observed)
            print(check.metric + ": " + val + " " + check.comparator + " " +
                  str(check.limit) + " -> " + check.status, file=stream)
    stream.flush()

def snapshot_exit(snapshot):
    if any(code not in ('nvidia_not_requested', 'windows_cpu_unavailable') for code in snapshot.errors):
        return 11
    if (any(getattr(snapshot, key) is None for key in
           ("ram_available_bytes", "ram_total_bytes", "commit_committed_bytes",
            "commit_limit_bytes", "commit_headroom_bytes")) or
        any(disk.total_bytes is None or disk.free_bytes is None for disk in snapshot.disks)):
        return 11
    if snapshot.gpu_requested:
        if not snapshot.gpus or any(any(getattr(gpu, metric) is None for metric in
                                         ("free_bytes", "total_bytes", "used_bytes", "temperature_c"))
                                    for gpu in snapshot.gpus):
            return 11
    return 0

def main(argv=None, *, backend_factory=WindowsBackend, policy_reader=_read_policy,
         stdout=None, stderr=None, watch_fn=watch):
    out = sys.stdout if stdout is None else stdout
    err = sys.stderr if stderr is None else stderr
    args = build_parser().parse_args(argv)
    def show_error():
        if args.json:
            _dump({"schema_version": 1, "decision": "INVALID_INPUT", "exit_code": 12}, out)
        else:
            print("INVALID_INPUT: policy or command parameters invalid", file=err)
        return 12
    try:
        if args.command == "snapshot":
            labels = tuple(args.disk or [default_disk_label()])
            for label in labels:
                disk_label(label)
            if len(labels) > 26 or len(set(labels)) != len(labels):
                raise ValidationError("invalid disk selection")
            try:
                snap = backend_factory().capture(labels, not args.cpu_only)
                snap.validate()
                if ({disk.label for disk in snap.disks} != set(labels) or
                        snap.gpu_requested != (not args.cpu_only)):
                    raise ValidationError("provider request mismatch")
            except ValidationError as exc:
                raise RuntimeError('invalid provider result') from exc
            if args.json:
                _dump(snap.as_dict(), out)
            else:
                print_snapshot(snap, out)
            return snapshot_exit(snap)
        policy = policy_reader(args.policy)
        policy.validate()
        if args.command == "check":
            snap = get_snapshot(backend_factory(), policy)
            result = evaluate(snap, policy, Phase(args.phase))
            if args.json:
                _dump(result.as_dict(), out)
            else:
                print_decision(result, out)
            return result.exit_code
        if (not math.isfinite(args.interval) or not 0.25 <= args.interval <= 60 or
                not 1 <= args.count <= 10000):
            raise ValidationError("invalid watch parameters")
        exit_code = 0
        for snap, result in watch_fn(backend_factory(), policy, args.interval, args.count):
            exit_code = result.exit_code
            if args.json:
                # JSON Lines, one record per observation.
                payload = result.as_dict()
                payload["sample_utc"] = snap.created_utc.isoformat()
                _dump(payload, out)
            else:
                print_decision(result, out)
        return exit_code
    except ValidationError:
        return show_error()
    except KeyboardInterrupt:
        if args.json:
            _dump({"schema_version": 1, "decision": "INTERRUPTED", "exit_code": 130}, out)
        else:
            print("Interrupted", file=err)
        return 130
    except (OSError, RuntimeError, ValueError, TypeError, AttributeError):
        # Avoid traceback/workspace disclosure; an unexpected inability to
        # collect/interpret telemetry never produces ALLOW.
        decision = "STOP_REQUIRED" if args.command == "watch" or (
            args.command == "check" and args.phase == "floor") else "BLOCK"
        if args.json:
            _dump({"schema_version": 1, "decision": decision, "exit_code": 11,
                   "error": "UNAVAILABLE"}, out)
        else:
            print(decision + ": telemetry unavailable", file=err)
        return 11
