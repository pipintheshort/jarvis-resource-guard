# Metrics and units

| Field | Meaning |
|---|---|
| ram_available_bytes / ram_total_bytes | Windows physical available and total pages multiplied by page size; available memory includes reclaimable memory per Windows semantics. |
| commit_committed_bytes | Windows system-wide committed pages times page size. |
| commit_limit_bytes | Windows current commit limit, potentially dynamic with page file changes. |
| commit_headroom_bytes | Exact limit minus committed; not physical RAM and not disk free. |
| disks[].free_bytes | Bytes available to the caller on a fixed local drive (GetDiskFreeSpaceExW). |
| disks[].total_bytes | Total bytes available under caller quota. |
| gpus[].free_bytes / total_bytes / used_bytes | NVIDIA's reported integer MiB converted exactly to bytes. Independent MiB rounding permits at most 1 MiB discrepancy if free plus used exceeds total; reserved memory can make their sum smaller. |
| gpus[].temperature_c | Integer GPU sensor temperature, accepted range 0–150 C. |
| gpus[].utilization_percent | Integer utilization from driver; optional. |
| cpu_utilization_basis_points | System CPU work measured by two GetSystemTimes samples; kernel ticks include idle, so use ((kernel+user)-idle)/(kernel+user). 10,000 = 100%; first observation unavailable. |
| started_monotonic_ns / finished_monotonic_ns | Nanosecond timestamps within one monotonic domain, not absolute time. |
| created_utc | UTC timestamp at capture start. |

All public numeric limits are integral bytes or explicitly suffixed
temperature/percent values; no silent coercion of boolean, string or float.
Unavailable values are null. Byte counters are bounded to signed 64-bit
nonnegative values. Temperature limits are exclusive and memory minima
inclusive. UTC and monotonic age both must be within the policy age;
never reuse stale telemetry or treat unavailable data as zero.

The reported GPU index may change when drivers or devices change. It is not
a serial number, hardware UUID or durable mapping. Check device selection
before accepting a policy with an explicit index.
