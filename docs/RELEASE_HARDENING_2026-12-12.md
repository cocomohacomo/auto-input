# Release hardening follow-up (2026-12-12)

This document supersedes the implementation-pending statements in the historical
review addendum after the commit and CI identifiers below are filled in.

## Scope

This follow-up covers non-device release risks only. It does not certify DPI,
multi-monitor capture, real SendInput/IME/UIPI behavior, long-duration physical
workstation resource usage, signing, SmartScreen, antivirus, or installer ACLs.

## Changes

- Shutdown now fails closed if InputRecorder cannot prove that its hook thread
  ended and its hooks were removed. The controller retains the recorder and
  recording state, reports a retryable error, does not set its closing flag,
  and does not proceed to stop other resources. The GUI close handler already
  performs the same recorder-stop preflight and keeps the window alive on failure.
- Diagnostic logging now uses a deny-by-default field policy. Only explicitly
  approved scalar metadata, exception type, event identifier, sanitized stack
  frames, and directory-masked file paths are retained. Unknown keys, arbitrary
  strings, containers, payloads, and future fields are redacted.
- Regression tests cover shutdown failure containment, unknown-field secret
  redaction, and dispatcher saturation with a nonblocking producer.
- Existing Excel input complexity limits and image-match timeout/worker-lock
  behavior remain under their existing tests. No database, SQLite, sidecar,
  or temporary database is introduced.

## CI and merge record

- Branch: fix/release-hardening-2026-12-12
- Branch commit: pending
- Linux CI: pending
- Windows CI and EXE self-check: pending
- Main merge commit: pending
- Main post-merge CI: pending

## Remaining physical-device validation

- DPI 100-200%, mixed-DPI multi-monitor, 4K capture accuracy and peak RSS.
- Real application SendInput, Japanese IME, UIPI/admin privilege behavior,
  virtual desktops, and foreground-window tracking.
- Long-running real workstation CPU/RSS/GDI/User handle measurements.
- Signed distribution, SmartScreen, antivirus, install/update/uninstall, and
  installation-directory ACL behavior.
