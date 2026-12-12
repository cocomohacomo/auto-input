# Release hardening follow-up (2026-12-12)

This document is the current status entry for non-device release hardening.
It supersedes the implementation-pending statements in the historical review
addendum. The historical review remains unchanged as an audit trail.

## Scope

This follow-up covers non-device release risks only. It does not certify DPI,
multi-monitor capture, real SendInput/IME/UIPI behavior, long-duration physical
workstation resource usage, signing, SmartScreen, antivirus, or installer ACLs.

## Changes merged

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
  behavior remain covered by their existing boundary and lifecycle tests.
- No database, SQLite, sidecar, or temporary database is introduced.

## Merge and CI evidence

- Branch: fix/release-hardening-2026-12-12
- Branch head / fast-forward main commit: 244993804a19474ab4986c6e195bb96306b92362
- Main previous head: cc24e590258184610b71129d4d8673a50e9db1a3
- Branch CI Run #286: success (Linux and Windows)
  https://github.com/cocomohacomo/auto-input/actions/runs/48979911944
- Main post-merge CI Run #287: success (Linux and Windows)
  https://github.com/cocomohacomo/auto-input/actions/runs/48980310369
- Linux gates: pyflakes, mypy, full pytest, CSV 100k/500k/1m benchmarks,
  adversarial Excel merge-origin benchmark, build-manifest verification,
  runtime and build dependency vulnerability audits.
- Windows gates: full pytest, clean PyInstaller EXE build, --self-check,
  and ProductVersion verification.
- Follow-up branch CI Run #293: success (Linux and Windows), including the
  console-encoding regression test and strict build-script exit-code guard.
  https://github.com/cocomohacomo/auto-input/actions/runs/48981442447
- Final main CI Run #294: success (Linux and Windows) after the Windows build
  correction was merged.
  https://github.com/cocomohacomo/auto-input/actions/runs/48981748021
- Windows build output now uses a non-failing encoding fallback for console
  streams. The PowerShell workflow explicitly checks the build script exit
  code before proceeding, preventing a later successful self-check from
  masking an earlier build-script failure.
- An earlier Windows CI log exposed a CP1252 UnicodeEncodeError in build
  progress output. The subsequent successful Run #293 confirms the corrected
  build path completes without that exception.

The first branch CI attempt exposed an incorrect assumption in the newly added
dispatcher saturation test: owner-thread posts intentionally execute inline
when the reserved queue is full. The test was corrected to fill the primary and
overflow queues from distinct worker contexts. The corrected branch run and the
post-merge main run both passed. No product behavior was changed for this test
correction.

## Remaining physical-device validation

These are intentionally not represented as CI-complete:

- DPI 100-200%, mixed-DPI multi-monitor, 4K capture accuracy and peak RSS.
- Real application SendInput, Japanese IME, UIPI/admin privilege behavior,
  virtual desktops, and foreground-window tracking.
- Long-running real workstation CPU/RSS/GDI/User handle measurements.
- Signed distribution, SmartScreen, antivirus, install/update/uninstall, and
  installation-directory ACL behavior.
