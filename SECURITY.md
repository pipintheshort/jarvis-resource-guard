# Security

This 0.1.0 release candidate is an observation and decision tool, not an
isolation boundary, scheduler, hard memory limit or malware defense. Its
NVIDIA backend invokes only an installed vendor read-only telemetry helper.
Unknown or stale required telemetry denies admission. Never provide a
privileged policy file, credentials, user logs, host identifiers or model data
when reporting a bug.

Before public release the maintainer must configure a private security
disclosure channel. After publication, prefer the repository's **Security /
Report a vulnerability** feature if enabled; do not post exploitable details
or private system observations in a public issue. There are no previous
supported releases. Independent audit and owner approval remain required.

Include a minimal synthetic reproduction, package version, interpreter and OS
version, expected and observed decision, and sanitized error status.
