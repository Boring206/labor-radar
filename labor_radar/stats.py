"""Anonymous trial counts: how many checks ran and which feedback options were picked. Nothing else
is kept: no record, name, amount, free text, address or time of a single event."""

import json
import logging
import os
import threading
from datetime import date
from pathlib import Path

log = logging.getLogger(__name__)

UNDERSTOOD = ("clear", "partly", "unclear")
STUCK = ("hours", "wage", "holiday", "result", "next_step", "none")


class Store:
    def __init__(self, path: Path | None) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._counts = {"checks": 0, "feedback": dict.fromkeys(UNDERSTOOD, 0),
                        "stuck": dict.fromkeys(STUCK, 0), "since": date.today().isoformat()}
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            self._counts = {
                "checks": int(saved["checks"]),
                "feedback": {k: int(saved["feedback"].get(k, 0)) for k in UNDERSTOOD},
                "stuck": {k: int(saved["stuck"].get(k, 0)) for k in STUCK},
                "since": date.fromisoformat(saved["since"]).isoformat(),
            }
        except (AttributeError, OSError, ValueError, KeyError, TypeError):
            pass

    def count_check(self) -> None:
        with self._lock:
            self._counts["checks"] += 1
            self._save()

    def add_feedback(self, understood: str, stuck: str | None) -> None:
        with self._lock:
            self._counts["feedback"][understood] += 1
            if stuck:
                self._counts["stuck"][stuck] += 1
            self._save()

    def snapshot(self) -> dict:
        with self._lock:
            return json.loads(json.dumps(self._counts))

    def _save(self) -> None:
        if self._path is None:
            return
        partial = self._path.with_suffix(".tmp")
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            partial.write_text(json.dumps(self._counts), encoding="utf-8")
            os.replace(partial, self._path)
        except OSError as error:  # a full disk or a locked file must not cost the worker their result
            log.warning("could not save the trial counts: %s", error)
