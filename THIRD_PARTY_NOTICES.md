# Third-party notices

Application code is a new implementation of the public interfaces described
below; no third-party library source or binary is bundled. The MIT
license covers only the independently implemented application and does not
grant rights to third-party programs. Final provenance/rights review is
required before publishing the next version.

- Python standard library and interpreter: Python Software Foundation
  license and associated licenses, see
  https://docs.python.org/3.11/license.html . Python is an external prerequisite
  and is not redistributed.
- Microsoft Windows API: K32GetPerformanceInfo, GetSystemTimes,
  GetDriveTypeW and GetDiskFreeSpaceExW. The program declares the documented
  native ABI using ctypes; Windows DLLs are external prerequisites.
  https://learn.microsoft.com/windows/win32/api/psapi/ns-psapi-performance_information
  https://learn.microsoft.com/windows/win32/api/psapi/nf-psapi-getperformanceinfo
  https://learn.microsoft.com/windows/win32/api/sysinfoapi/nf-sysinfoapi-getsystemtimes
  https://learn.microsoft.com/windows/win32/api/fileapi/nf-fileapi-getdrivetypew
  https://learn.microsoft.com/windows/win32/api/fileapi/nf-fileapi-getdiskfreespaceexw
- NVIDIA System Management Interface: external read-only utility provided by
  an installed NVIDIA driver; users must obtain it themselves under its
  applicable terms. NVIDIA driver, DLLs and executable are not included.
  https://docs.nvidia.com/deploy/nvidia-smi/
- GitHub Actions and pip are development/install infrastructure only; the
  package's zero-runtime-dependency claim does not include them or the OS.
