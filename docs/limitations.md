# Limitations

The tested platform is Windows 10 x64 with CPython 3.11.8 and one installed
NVIDIA GPU/driver. CPU-only policy behavior was tested on the same machine;
a physically GPU-less system, Windows 11, additional devices and other
Python versions are not independently verified. No Linux/macOS backend
is implemented. A pure-Python wheel tag does not imply OS support.

OS and GPU samples are not simultaneous, resource reservations, or
enforcement actions. Memory usage may change between a successful check and
workload creation, and between runtime observations. Commit Limit can grow
or change. WDDM driver data may be incomplete; N/A is unknown. Temperature
is one driver-reported sensor, not full hardware safety coverage. Mapped
network drives, removable drives and reparse policy files are intentionally
unsupported. Local filesystem and trusted OS/driver binaries are part of the
trust boundary; no signature verification or tamper-proof security claim.
The policy parser validates syntax/semantics, not the adequacy of values
chosen by the user.

No automatic actions on third-party processes, no sandbox, no job controls
or forced termination of workloads. NVIDIA query timeout/overflow cleanup
applies only to the child process started for measurement. The trusted
helper is not sandboxed against an already compromised OS or driver.

Source, wheel and sdist may contain a clean license draft; final publication
rights and any third-party compatibility require independent review.
Local testing is not independent audit or a guarantee on other platforms.
