"""onnxruntime, loaded the one way the worker loads it: with its telemetry off.

    from quiet_ort import onnxruntime as ort

WHY (live-caught 2026-12-28, onnxruntime 1.30.0 on the Mac). The library starts a telemetry
thread the moment it is imported and posts to mobile.events.data.microsoft.com from a film
filter nobody asked to report anything. And when the answer to that post lands while Python
is shutting down, the thread takes a lock the shutdown has already destroyed and the process
ABORTS (exit 134), after its work is done and written: every one of that day's five crash
reports ends in Microsoft::Applications::Events::...::onHttpResponse -> recursive_mutex::lock.
The answer comes about ten seconds after the import, so it only shows in a process that lives
about that long: the worker suite did the day the fill's tests made it nine seconds long,
and the deploy script reads a suite that exits 134 as a suite that failed.

MEASURED with a six-line script (import it, sleep 9.5 to 10.2 s, exit), forty runs a row:
  as shipped                                   3 aborted
  onnxruntime.disable_telemetry_events()       7 aborted   (it does not stop the thread)
  ORT_DISABLE_TELEMETRY=1 before the import    0 aborted, set outside or by the script itself
The variable is the library's own (core/platform/posix/telemetry.cc) and is read when the
library loads, never again: so it is set HERE, above the import, and nothing in this folder
imports onnxruntime any other way (test_quiet_ort holds every file to that).
"""

import os

os.environ["ORT_DISABLE_TELEMETRY"] = "1"

import onnxruntime  # noqa: E402,F401  (after the switch, on purpose)
