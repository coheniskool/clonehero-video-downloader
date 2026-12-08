"""Cache keys, cache dirs, atomic JSON and the download budget (SPEC D5)."""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from pathlib import Path

HARD_CAP = 50
CACHE_VERSION = "v2"


def file_key(path) -> str:
    """sha1(abs_path | mtime_ns | size); changes when the file changes."""
    p = os.path.abspath(path)
    st = os.stat(p)
    return hashlib.sha1(f"{p}|{st.st_mtime_ns}|{st.st_size}".encode("utf-8")).hexdigest()


def pair_key(path_a, path_b, algo_version: str) -> str:
    return hashlib.sha1(
        f"{file_key(path_a)}|{file_key(path_b)}|{algo_version}".encode("utf-8")
    ).hexdigest()


def atomic_write_json(path, obj) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def read_json(path, default=None):
    """Return parsed JSON, or ``default`` if the file is absent/corrupt."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


class CacheDirs:
    def __init__(self, root=".cache"):
        self.root = Path(root)
        base = self.root / CACHE_VERSION
        self.feat = base / "feat"
        self.fp = base / "fp"
        self.win = base / "win"
        for d in (self.feat, self.fp, self.win):
            d.mkdir(parents=True, exist_ok=True)

    def feat_path(self, key: str) -> Path:
        return self.feat / f"{key}.npz"

    def fp_path(self, key: str) -> Path:
        return self.fp / f"{key}.json"

    def win_path(self, key: str) -> Path:
        return self.win / f"{key}.json"

    @property
    def budget_path(self) -> Path:
        return self.root / "download_budget.json"


class BudgetExhausted(RuntimeError):
    pass


class BudgetCorrupt(RuntimeError):
    pass


class DownloadBudget:
    """Persisted fetch budget.  ``reserve`` counts a fetch *before* it runs, so
    a crash between reserve and commit can only under-spend, never overspend.
    ``refund`` is for fetches known not to have happened.  Single writer."""

    def __init__(self, path, cap: int = HARD_CAP):
        if cap > HARD_CAP:
            raise ValueError(f"cap {cap} exceeds hard cap {HARD_CAP}")
        self.path = Path(path)
        self._lock = threading.Lock()
        if self.path.exists():
            data = read_json(self.path)
            if not isinstance(data, dict) or "used" not in data:
                raise BudgetCorrupt(f"unreadable budget file {self.path}")
            self.cap = min(int(data.get("cap", cap)), cap, HARD_CAP)
            self.used = int(data["used"])
            self.fetches = list(data.get("fetches", []))
        else:
            self.cap, self.used, self.fetches = cap, 0, []
            self._save()

    def _save(self) -> None:
        atomic_write_json(self.path, {"cap": self.cap, "used": self.used,
                                      "fetches": self.fetches})

    @property
    def remaining(self) -> int:
        return max(0, self.cap - self.used)

    def attempted(self, folder: str) -> bool:
        return any(f.get("folder") == folder for f in self.fetches)

    def reserve(self, folder: str, url: str, kind: str = "video") -> int:
        with self._lock:
            if self.used >= self.cap:
                raise BudgetExhausted(f"download budget exhausted ({self.used}/{self.cap})")
            token = max((f.get("id", 0) for f in self.fetches), default=0) + 1
            self.used += 1
            self.fetches.append({"id": token, "ts": time.time(), "folder": folder,
                                 "url": url, "kind": kind, "result": "pending"})
            self._save()
            return token

    def _find(self, token: int) -> dict:
        for f in self.fetches:
            if f.get("id") == token:
                return f
        raise KeyError(f"unknown reservation {token}")

    def commit(self, token: int, result: str = "ok") -> None:
        with self._lock:
            self._find(token)["result"] = result
            self._save()

    def refund(self, token: int) -> None:
        with self._lock:
            f = self._find(token)
            if f["result"] != "pending":
                raise ValueError("only a pending reservation can be refunded")
            self.fetches.remove(f)
            self.used -= 1
            self._save()
