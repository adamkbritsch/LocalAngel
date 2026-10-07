"""Phase 7: replacing the plan's estimated minutes-per-film with measured ones.

WHY A HARNESS RATHER THAN A STOPWATCH. The Scale table in the plan has already been wrong once, and
the way it was wrong is the reason this module exists. It claimed "~9.5 min" for decode, tonemap,
sample and proxy, citing a 12.16x-realtime benchmark — but that benchmark did not write a proxy at
all, and extraction WITH one measured 2-7x slower. The number was not a bad guess; it was a real
measurement of a different thing, copied into a row that described something else. So every timing
here records what was actually run alongside how long it took, and a stage that was never run is
ABSENT rather than zero.

A TIMING WITHOUT LOAD IS NOT A MEASUREMENT. Every figure in docs/MEASUREMENTS.md carries the caveat
that the machine was not idle and the numbers are floors. That caveat is the single most important
thing about them and it lives in prose, where it is lost the moment a row is quoted. Here the load
average is captured at the start and end of every stage and a stage that ran above CONTENDED_LOAD is
flagged in the record itself, so a contended figure cannot be quoted as a clean one by someone who
did not read the header. `clean_only=True` is how the report refuses to average the two together.

PER-MINUTE-OF-RUNTIME IS THE COMPARABLE NUMBER, not wall clock. A 95-minute film and a 163-minute
film do not take the same time to scan and never will, so a batch of five reported as five wall
clocks says almost nothing about the sixth. Every stage therefore also reports seconds per minute of
source runtime, which is what actually transfers to a film nobody has run yet.
"""

import json
import os
import time

SCHEMA_VERSION = 1

# Above this 1-minute load average on a 14-core machine the figure is contended. Chosen from a
# measured event rather than a ratio: at load 95.8 the window server starved and the machine became
# unusable, and at load 46 an x265 encode alone was taking 394% CPU. Anything past roughly 1.5x the
# core count is already competing hard enough that the number means nothing.
CONTENDED_LOAD = 21.0

STAGES = ("download", "extract", "asr", "subtitles", "detect", "group", "assets", "upload",
          "review", "pass2_download", "tracks", "render", "mux", "verify", "pass2_upload")

PASS1_STAGES = ("download", "extract", "asr", "subtitles", "detect", "group", "assets", "upload")
PASS2_STAGES = ("pass2_download", "tracks", "render", "mux", "verify", "pass2_upload")


def load_average():
    """The 1-minute load average, or None where it cannot be read.

    None rather than 0.0: a load of zero is a claim about an idle machine, and a failed read must
    not be recorded as the best possible conditions."""
    try:
        return round(os.getloadavg()[0], 2)
    except (OSError, AttributeError):
        return None


def new_run(batch_id, films=None, note=""):
    """PURE-ish. A fresh batch record. `films` is the list of source names in the batch."""
    return {"schema": SCHEMA_VERSION, "batch": str(batch_id), "note": note,
            "films": list(films or []), "stages": [], "started": time.time()}


def record(run, film, stage, seconds, runtime_minutes=None, load_start=None, load_end=None,
           detail=None, ok=True):
    """MUTATES `run`. One stage of one film, with the conditions it ran under.

    `runtime_minutes` is the SOURCE film's runtime, not the stage's duration. Without it the record
    cannot produce the per-minute rate that is the only figure comparable across films, so it is
    recorded as None and the summary says so rather than quietly dividing by a guess."""
    if stage not in STAGES:
        raise ValueError("unknown stage %r (add it to STAGES rather than passing it through)" % stage)
    lo = load_start if load_start is not None else load_average()
    hi = load_end if load_end is not None else load_average()
    peak = max([x for x in (lo, hi) if x is not None], default=None)
    row = {
        "film": film, "stage": stage, "seconds": round(float(seconds), 2),
        "runtime_minutes": (round(float(runtime_minutes), 2)
                            if runtime_minutes is not None else None),
        "load_start": lo, "load_end": hi,
        "contended": bool(peak is not None and peak > CONTENDED_LOAD),
        "load_unknown": peak is None,
        "ok": bool(ok), "detail": detail,
    }
    row["seconds_per_source_minute"] = (
        round(row["seconds"] / row["runtime_minutes"], 2)
        if row["runtime_minutes"] else None)
    run.setdefault("stages", []).append(row)
    return row


class Timer(object):
    """Context manager that records a stage, including when it raises.

    A stage that failed still took time, and a harness that only records successes reports a batch
    as faster than it was — which is the direction an estimate is always already wrong in."""

    def __init__(self, run, film, stage, runtime_minutes=None):
        self.run, self.film, self.stage = run, film, stage
        self.runtime_minutes = runtime_minutes
        self.t0 = None
        self.load0 = None
        self.row = None

    def __enter__(self):
        self.t0 = time.time()
        self.load0 = load_average()
        return self

    def __exit__(self, exc_type, exc, tb):
        self.row = record(self.run, self.film, self.stage, time.time() - self.t0,
                          runtime_minutes=self.runtime_minutes, load_start=self.load0,
                          detail=(None if exc is None else str(exc)[:200]),
                          ok=exc is None)
        return False                      # never swallow: a timing is not a reason to hide a failure


def rows_for(run, stage=None, film=None, clean_only=False, ok_only=True):
    """PURE. The stage records matching the filters.

    `clean_only` drops every figure taken above CONTENDED_LOAD. It exists because the alternative —
    averaging a contended run with an idle one — produces a number that describes neither, and is
    exactly how "the machine was not idle" stops being visible."""
    out = []
    for r in run.get("stages") or []:
        if stage is not None and r.get("stage") != stage:
            continue
        if film is not None and r.get("film") != film:
            continue
        if ok_only and not r.get("ok"):
            continue
        if clean_only and (r.get("contended") or r.get("load_unknown")):
            continue
        out.append(r)
    return out


def _stats(values):
    """PURE. {n, min, median, max} over a list of numbers, or None when empty."""
    vs = sorted(float(v) for v in values if v is not None)
    if not vs:
        return None
    mid = len(vs) // 2
    median = vs[mid] if len(vs) % 2 else (vs[mid - 1] + vs[mid]) / 2.0
    return {"n": len(vs), "min": round(vs[0], 2), "median": round(median, 2),
            "max": round(vs[-1], 2)}


def summarise(run, clean_only=False):
    """PURE. {stage: {seconds, per_source_minute, contended, films}} across the batch.

    A stage with no clean measurement reports None rather than falling back to the contended figure.
    Falling back is how a caveat gets lost: the number appears, it looks like every other number,
    and nothing on the row says it was taken while an x265 encode had 394% of the CPU."""
    out = {}
    for st in STAGES:
        rows = rows_for(run, stage=st, clean_only=clean_only)
        if not rows:
            continue
        out[st] = {
            "seconds": _stats([r["seconds"] for r in rows]),
            "per_source_minute": _stats([r["seconds_per_source_minute"] for r in rows]),
            "films": len({r["film"] for r in rows}),
            "contended": sum(1 for r in rows if r.get("contended")),
            "failed": len(rows_for(run, stage=st, ok_only=False)) - len(
                rows_for(run, stage=st, ok_only=True)),
        }
    return out


def per_film(run, ok_only=True):
    """PURE. {film: {pass1_seconds, pass2_seconds, total_seconds, runtime_minutes, stages}}.

    Pass 1 and Pass 2 are reported SEPARATELY and never summed into a single "per film" figure,
    because a human review sits between them: the two passes are not consecutive on the clock, and
    Pass 2 deliberately overlaps the review of the next film. Adding them would describe a schedule
    nobody runs."""
    out = {}
    for r in run.get("stages") or []:
        if ok_only and not r.get("ok"):
            continue
        f = out.setdefault(r["film"], {"pass1_seconds": 0.0, "pass2_seconds": 0.0,
                                       "review_seconds": 0.0, "runtime_minutes": None,
                                       "stages": {}, "contended": False})
        f["stages"][r["stage"]] = r["seconds"]
        if r["stage"] in PASS1_STAGES:
            f["pass1_seconds"] += r["seconds"]
        elif r["stage"] in PASS2_STAGES:
            f["pass2_seconds"] += r["seconds"]
        elif r["stage"] == "review":
            f["review_seconds"] += r["seconds"]
        if r.get("runtime_minutes"):
            f["runtime_minutes"] = r["runtime_minutes"]
        if r.get("contended"):
            f["contended"] = True
    for f in out.values():
        for k in ("pass1_seconds", "pass2_seconds", "review_seconds"):
            f[k] = round(f[k], 2)
    return out


def project(run, runtime_minutes, stages=PASS1_STAGES, clean_only=True):
    """PURE. Estimated seconds for a film of `runtime_minutes` that nobody has run.

    Built from the per-source-minute medians, because that is the only figure that transfers. None
    when no stage has a clean per-minute measurement — an honest refusal, since the whole point of
    this phase is to stop quoting estimates as though they were measurements."""
    total, measured = 0.0, 0
    for st in stages:
        rows = rows_for(run, stage=st, clean_only=clean_only)
        s = _stats([r["seconds_per_source_minute"] for r in rows])
        if s:
            total += s["median"] * float(runtime_minutes)
            measured += 1
    if not measured:
        return None
    return {"seconds": round(total, 1), "minutes": round(total / 60.0, 1),
            "stages_measured": measured, "stages_total": len(stages),
            "complete": measured == len(stages)}


def format_report(run, clean_only=False):
    """PURE. The table that replaces the plan's estimated Scale table."""
    lines = []
    films = per_film(run)
    lines.append("BATCH %s  -  %d film(s)%s"
                 % (run.get("batch"), len(films), "  [clean runs only]" if clean_only else ""))
    if not films:
        return "BATCH %s - nothing measured yet" % run.get("batch")
    lines.append("")
    lines.append("%-34s %9s %9s %9s %8s" % ("FILM", "RUNTIME", "PASS 1", "PASS 2", "LOAD"))
    for name, f in sorted(films.items()):
        lines.append("%-34s %9s %9s %9s %8s" % (
            name[:34],
            "-" if not f["runtime_minutes"] else "%.0f min" % f["runtime_minutes"],
            "%.1f min" % (f["pass1_seconds"] / 60.0),
            "-" if not f["pass2_seconds"] else "%.1f min" % (f["pass2_seconds"] / 60.0),
            "busy" if f["contended"] else "quiet"))
    lines.append("")
    lines.append("%-16s %7s %9s %9s %9s %s" % ("STAGE", "n", "MIN", "MEDIAN", "MAX", "s/source-min"))
    summary = summarise(run, clean_only=clean_only)
    for st in STAGES:
        s = summary.get(st)
        if not s or not s["seconds"]:
            continue
        pm = s["per_source_minute"]
        lines.append("%-16s %7d %9.1f %9.1f %9.1f %s" % (
            st, s["seconds"]["n"], s["seconds"]["min"], s["seconds"]["median"],
            s["seconds"]["max"],
            "-" if not pm else "%.2f" % pm["median"]))
    contended = sum(1 for r in (run.get("stages") or []) if r.get("contended"))
    if contended and not clean_only:
        lines.append("")
        lines.append("%d of %d stage timings were taken above load %.0f and are FLOORS, not "
                     "measurements." % (contended, len(run.get("stages") or []), CONTENDED_LOAD))
    return "\n".join(lines)


# The stage names pass1 and pass2 use in their own reports, mapped to this module's vocabulary.
# Kept as an explicit table rather than matched by string equality: the passes name stages for a
# reader following a log, and this module names them for a row in a table, and the two drifting
# apart silently would drop a stage from every report without failing anything.
REPORT_STAGES = {
    "extract": "extract", "structure": "extract", "asr": "asr", "subtitles": "subtitles", "detect": "detect",
    "audio_events": "detect", "probes": "detect", "veto": "detect", "assets": "assets",
    "download": "download", "upload": "upload",
    "tracks": "tracks", "render": "render", "mux": "mux", "verify": "verify",
}


def absorb(run, film, report, runtime_minutes=None, stages=REPORT_STAGES):
    """MUTATES `run`. Fold a finished pass1/pass2 report into the batch record.

    The passes already time themselves — they have to, so their logs can say where an hour went —
    so this reads what they measured rather than wrapping them again and measuring it twice. It also
    reads the per-stage `load_start` and `load_end` the passes now record, so a stage that ran while
    an x265 encode had 394% of the CPU is flagged in the batch record rather than in a paragraph
    above the table.

    A stage the report does not carry is SKIPPED, not recorded as zero: a pass that was run with
    --skip-asr did not do ASR in no time, it did not do it at all. Returns the rows added."""
    added = []
    for name, payload in (report.get("stages") or {}).items():
        if not isinstance(payload, dict) or payload.get("seconds") is None:
            continue
        stage = stages.get(name)
        if stage is None:
            continue
        added.append(record(run, film, stage, payload["seconds"],
                            runtime_minutes=runtime_minutes,
                            load_start=payload.get("load_start"),
                            load_end=payload.get("load_end"),
                            detail=name if name != stage else None,
                            ok=not payload.get("error")))
    return added


def batch_path(state_dir, batch_id):
    return os.path.join(state_dir, "batches", "%s.json" % batch_id)


def save(run, path):
    """Atomic. A half-written batch record would read as a batch that ran faster than it did."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".part"
    with open(tmp, "w") as fh:
        json.dump(run, fh, indent=1, sort_keys=True)
    os.replace(tmp, path)
    return path


def load(path):
    """(run, reason). A missing or unreadable record is (None, why), never an exception."""
    try:
        with open(path) as fh:
            run = json.load(fh)
    except FileNotFoundError:
        return None, "no batch record at %s" % path
    except (OSError, ValueError) as e:
        return None, "unreadable batch record: %s" % e
    if not isinstance(run, dict) or run.get("schema") != SCHEMA_VERSION:
        return None, "batch record is schema %r, not %d" % (
            (run or {}).get("schema") if isinstance(run, dict) else None, SCHEMA_VERSION)
    return run, "ok"


def latest(state_dir):
    """(run, path, reason) for the most recent batch record on disk.

    Most recent by NAME, which is the date, not by mtime: a record touched by a late-finishing
    render is not a later batch than one from the following day."""
    d = os.path.join(state_dir, "batches")
    try:
        names = sorted(n for n in os.listdir(d) if n.endswith(".json"))
    except OSError:
        return None, None, "no batches directory at %s" % d
    if not names:
        return None, None, "no batch records in %s" % d
    path = os.path.join(d, names[-1])
    run, why = load(path)
    return run, path, why


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(
        description="Phase 7: what a real batch actually cost, per stage and per film")
    ap.add_argument("--state-dir", default=os.path.expanduser("~/.expurgate"))
    ap.add_argument("--batch", help="a batch id (default: the most recent)")
    ap.add_argument("--clean-only", action="store_true",
                    help="drop every timing taken while the machine was contended")
    ap.add_argument("--project", type=float, metavar="MINUTES",
                    help="estimate Pass 1 for a film of this runtime from the measured medians")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    if a.batch:
        path = batch_path(a.state_dir, a.batch)
        run, why = load(path)
    else:
        run, path, why = latest(a.state_dir)
    if run is None:
        print(why)
        return 1
    if a.json:
        print(json.dumps({"batch": run.get("batch"), "path": path,
                          "summary": summarise(run, clean_only=a.clean_only),
                          "per_film": per_film(run)}, indent=1, sort_keys=True))
        return 0
    print(format_report(run, clean_only=a.clean_only))
    if a.project:
        p = project(run, a.project)
        print("")
        if p is None:
            print("no projection: nothing was measured on a quiet machine, and projecting from a "
                  "contended figure is how an estimate becomes a quoted fact")
        else:
            print("projected Pass 1 for a %.0f-minute film: %.1f min (from %d of %d stages%s)"
                  % (a.project, p["minutes"], p["stages_measured"], p["stages_total"],
                     "" if p["complete"] else " - INCOMPLETE, the rest were never measured"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
