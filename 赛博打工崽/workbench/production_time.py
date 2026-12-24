"""Elapsed production time. The store calls these methods while holding its lock."""
from datetime import datetime
import math
import time


def _duration(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def _timestamp(value):
    try:
        if type(value) in (int, float):
            return value / 1000 if value > 1e11 else value
        return datetime.fromisoformat(value).timestamp()
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def _legacy(job, directory):
    """No writes or guesses based on archive mtimes. Keep wall spans distinct."""
    unknown = ("unknown", None, {})
    if job.get("historical"):
        return unknown
    parts = job["parts"]
    preparation = job.get("prepareSeconds")
    durations = {k: (p.get("timing") or {}).get("totalSeconds") for k, p in parts.items()}
    first = not job.get("runStarted") and all(
        p.get("revision", 0) <= 1 and not any(h.get("role") == "user" for h in p.get("history", ()))
        for p in parts.values()
    )
    if first and durations and _duration(preparation) and all(map(_duration, durations.values())):
        # These workers were launched together. No exact start offsets survive.
        quality = "measured" if len(durations) == 1 else "estimated"
        return quality, preparation + max(durations.values()), {"prepare": preparation, **durations}

    start = _timestamp(job.get("created"))
    finish = _timestamp(job.get("completed"))
    if not start:
        return unknown
    if finish and finish > start:
        # A first-preview directory is made by the workbench after validation.
        # The copied output file's own timestamps may predate the actual preview.
        if parts and all(p.get("revision") == 1 for p in parts.values()):
            try:
                ends = []
                for key in parts:
                    folder = directory / "previews" / key / "1"
                    if not folder.resolve().is_relative_to(directory.resolve()):
                        return unknown
                    ends.append(folder.stat().st_birthtime)
                if all(start < end <= finish + 1 for end in ends):
                    return "toPreview", max(ends) - start, {}
            except (AttributeError, OSError, RuntimeError):
                pass
        return "toSave", finish - start, {}
    end = _timestamp(job.get("updated"))
    if first and job["status"] == "failed" and end and end > start:
        return "toFailure", end - start, {}
    return unknown


def _active(job):
    if job["status"] == "processing" and not job.get("prepared"):
        return ("prepare",)
    return tuple(k for k, p in job["parts"].items()
                 if p["status"] == "running" and not p.get("cancelRequested"))


class ProductionTime:
    """Count the union of active phases, plus the time in each individual phase.

    Persist elapsed seconds, never monotonic timestamps. A restart retains the last
    checkpoint and does not add the gap between processes to a production run.
    """
    def __init__(self, job, directory, *, new=False):
        self.active = ()
        self.since = None
        saved = job.get("workTime")
        if new:
            self.quality, self.seconds, self.phases = "measured", 0.0, {}
        elif saved:
            self.quality, self.seconds = saved["quality"], saved["seconds"]
            self.phases = dict(saved["phases"])
            if _active(job):
                self.quality = "partial"
        else:
            self.quality, self.seconds, self.phases = _legacy(job, directory)

    def _advance(self, now):
        elapsed = max(0.0, now - self.since) if self.active else 0.0
        phases = dict(self.phases)
        for key in self.active:
            phases[key] = phases.get(key, 0.0) + elapsed
        return (None if self.seconds is None else self.seconds + elapsed), phases

    def checkpoint(self, job):
        active = _active(job)
        if not self.active and not active:
            if self.quality == "partial" and job.get("workTime"):
                job["workTime"]["quality"] = "partial"
            return
        now = time.monotonic()
        if self.quality not in ("measured", "estimated", "partial"):
            # A revision of an uninstrumented project can only report new work.
            self.quality, self.seconds, self.phases = "partial", 0.0, {}
        self.seconds, self.phases = self._advance(now)
        self.active, self.since = active, now
        job["workTime"] = {"quality": self.quality, "seconds": round(self.seconds, 3),
                           "phases": {k: round(t, 3) for k, t in self.phases.items()}}

    def snapshot(self):
        seconds, phases = self._advance(time.monotonic())
        return {"quality": self.quality, "seconds": None if seconds is None else round(seconds, 3),
                "phases": {k: round(t, 3) for k, t in phases.items()}, "active": list(self.active)}
