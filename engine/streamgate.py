"""Never move a film over the NAS while someone is watching Plex.

Adam's rule (universal): "when movies are streaming, every single precaution should be taken on the
nas so that the cpu doesn't spike". The NAS's stream-guard holds a flag file while any Plex session
is active, and a multi-gigabyte download or upload is exactly the kind of load it exists to keep off
the box. The training harvest has honoured that flag since it was written; the app's own pipeline
did not — caught 2026-10-06, when queueing a test film would have pulled ~10 GB off a NAS that was
mid-stream with its swap full and a load average of 200.

The flag is read over the app's own FTP connection (the login lands in the user's home, so it is
/home/stream-guard/ACTIVE there). The listing must also show the guard's state.json: an empty or
wrong directory proves nothing. ANY failure to read it counts as streaming — the rule is about not
hurting a stream, and a check that cannot run must not license heavy NAS work.
"""

import time

FLAG_DIR = "/home/stream-guard"
POLL_SECONDS = 120


def streaming(connect=None):
    """(True|False, reason). True while a stream is on OR when that cannot be established."""
    if connect is None:
        import transfer
        connect = transfer.connect
    try:
        ftp = connect(timeout=60)
    except Exception as e:                       # noqa: BLE001 — any failure is "cannot tell"
        return True, "NAS unreachable (%s) — treated as streaming" % type(e).__name__
    try:
        names = [str(n).rsplit("/", 1)[-1] for n in ftp.nlst(FLAG_DIR)]
    except Exception as e:                       # noqa: BLE001
        return True, "could not read the stream flag (%s) — treated as streaming" % type(e).__name__
    finally:
        try:
            ftp.quit()
        except Exception:                        # noqa: BLE001
            pass
    if "state.json" not in names:
        return True, "stream-guard's state is not where it should be — treated as streaming"
    if "ACTIVE" in names:
        return True, "someone is streaming from Plex"
    return False, "no stream"


def wait_for_no_stream(abort=None, poll=POLL_SECONDS, on_wait=None, check=None, sleep=time.sleep):
    """True once nobody is streaming; False if `abort` was set while waiting (a removed film)."""
    check = check or streaming
    waited = 0
    while True:
        if abort is not None and abort.is_set():
            return False
        busy, why = check()
        if not busy:
            return True
        if on_wait:
            on_wait(why, waited)
        sleep(poll)
        waited += poll
