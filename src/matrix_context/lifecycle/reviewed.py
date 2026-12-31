"""Private, opt-in ledger of scoped episodes and evidence-backed procedures."""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
import time
from collections.abc import Callable
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path


def _digest(value: object) -> str:
    data = json.dumps(value, sort_keys=True, allow_nan=False).encode()
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _text(value: object, size: int = 256) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > size:
        raise ValueError("invalid text")
    return value


@dataclass(frozen=True)
class Member:
    """One exact scope returned by the host's validated membership resolver."""

    tenant: str
    project: str
    scope: str
    actor: str
    writer: bool = False

    def partition(self) -> str:
        _text(self.actor)
        if not re.fullmatch(r"(/[A-Za-z0-9_-]+)+", _text(self.scope)):
            raise ValueError("explicit non-root scope required")
        return json.dumps([_text(self.tenant), _text(self.project), self.scope])


class Lessons:
    """Evidence comes from the operator's checked store, never from a POST body."""

    def __init__(
        self,
        path: Path,
        evidence: Callable[[str], dict | None],
        clock: Callable[[], float] = time.time,
    ):
        self.path = path
        self.evidence = evidence
        self.clock = clock
        self.procedures = False
        with self._db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS lessons(
                    part TEXT, event TEXT, author TEXT, expert TEXT, content TEXT,
                    version INTEGER, supersedes TEXT, evidence_id TEXT, proof TEXT,
                    reviewer TEXT, expires_at REAL, revoked INTEGER DEFAULT 0,
                    PRIMARY KEY(part,event));
                CREATE TABLE IF NOT EXISTS active(
                    part TEXT, event TEXT, PRIMARY KEY(part,event));
            """)

    @contextmanager
    def _db(self):
        with closing(sqlite3.connect(self.path, timeout=2)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN IMMEDIATE")
            yield db

    @staticmethod
    def _get(db, part, event):
        return db.execute(
            "SELECT * FROM lessons WHERE part=? AND event=?", (part, event)
        ).fetchone()

    @staticmethod
    def _item(row):
        return {
            "id": row["event"],
            "source_event": row["event"],
            "expert": row["expert"],
            "content": row["content"],
            "version": row["version"],
            "supersedes": row["supersedes"],
            "evidence_id": row["evidence_id"],
            "expires_at": row["expires_at"],
            "revoked": bool(row["revoked"]),
        }

    def remember(
        self, member: Member, event: str, content: str, expert: str, supersedes: str | None = None
    ) -> dict:
        if member.writer is not True:
            raise PermissionError
        part = member.partition()
        _text(event)
        _text(content, 4096)
        if expert not in ("episodic", "procedural"):
            raise ValueError("unsupported expert")
        with self._db() as db:
            prior = self._get(db, part, event)
            if prior:
                if (prior["author"], prior["expert"], prior["content"], prior["supersedes"]) != (
                    member.actor,
                    expert,
                    content,
                    supersedes,
                ):
                    raise ValueError("event conflict")
                return self._item(prior)
            version = 1
            if supersedes is not None:
                old = self._get(db, part, _text(supersedes))
                if not old or old["expert"] != expert or expert != "procedural":
                    raise ValueError("invalid predecessor")
                version = old["version"] + 1
            db.execute(
                """INSERT INTO lessons(part,event,author,expert,content,version,supersedes)
                VALUES(?,?,?,?,?,?,?)""",
                (part, event, member.actor, expert, content, version, supersedes),
            )
            return self._item(self._get(db, part, event))

    def _support(self, member, event, evidence_id):
        # The resolver must already have independently assessed the bundle.
        bundle = self.evidence(evidence_id)
        if not isinstance(bundle, dict):
            return None
        provenance = bundle.get("provenance")
        if (
            bundle.get("schema_version") != "2.0"
            or bundle.get("run_id") != event
            or bundle.get("status") != "passed"
            or bundle.get("verdict") != "pass"
            or not isinstance(provenance, dict)
            or provenance.get("tenant_id") != member.tenant
            or provenance.get("workspace_id") != member.project
            or bundle.get("independent_reviews")
            != [{"reviewer": "isolated-stdio-oracle", "verdict": "pass"}]
        ):
            return None
        return _digest(bundle)

    def grant(
        self,
        member: Member,
        event: str,
        *,
        reviewer: str,
        content: str,
        evidence_id: str,
        expires_at: float,
    ) -> None:
        """Trusted operator entry point. Never registered as an HTTP handler."""
        part = member.partition()
        if (
            not math.isfinite(expires_at)
            or expires_at <= self.clock()
            or _text(reviewer) == "isolated-stdio-oracle"
        ):
            raise ValueError("invalid grant")
        proof = self._support(member, event, _text(evidence_id))
        with self._db() as db:
            row = self._get(db, part, event)
            if (
                not proof
                or not row
                or row["author"] in (reviewer, "isolated-stdio-oracle")
                or row["content"] != content
                or row["expert"] != "procedural"
                or row["revoked"]
                or row["proof"]
                or expires_at <= self.clock()
            ):
                raise ValueError("unsupported grant")
            if row["supersedes"]:
                changed = db.execute(
                    "DELETE FROM active WHERE part=? AND event=?", (part, row["supersedes"])
                )
                if not changed.rowcount:
                    raise ValueError("stale predecessor")
            db.execute(
                """UPDATE lessons SET evidence_id=?,proof=?,reviewer=?,expires_at=?
                WHERE part=? AND event=?""",
                (evidence_id, proof, reviewer, expires_at, part, event),
            )
            db.execute("INSERT INTO active VALUES(?,?)", (part, event))

    def revoke(self, member: Member, event: str) -> None:
        with self._db() as db:
            pair = (member.partition(), event)
            db.execute("DELETE FROM active WHERE part=? AND event=?", pair)
            db.execute("UPDATE lessons SET revoked=1 WHERE part=? AND event=?", pair)

    def history(self, member: Member) -> list[dict]:
        with self._db() as db:
            return [
                self._item(row)
                for row in db.execute(
                    "SELECT * FROM lessons WHERE part=? ORDER BY rowid", (member.partition(),)
                )
            ]

    def recall(
        self, member: Member, query: str, *, experts: tuple[str, ...], max_tokens: int = 600
    ) -> list[dict]:
        part = member.partition()
        words = set(_text(query, 1024).casefold().split())
        if type(max_tokens) is not int or not 1 <= max_tokens <= 8192:
            raise ValueError("invalid budget")
        items: list[dict] = []
        with self._db() as db:
            for row in db.execute(
                """SELECT l.* FROM lessons l LEFT JOIN active a
                ON l.part=a.part AND l.event=a.event
                WHERE l.part=? AND l.revoked=0 AND
                (l.expert='episodic' OR (a.event IS NOT NULL AND l.expires_at>?))
                ORDER BY l.rowid DESC""",
                (part, self.clock()),
            ):
                if row["expert"] not in experts or not words.intersection(
                    row["content"].casefold().split()
                ):
                    continue
                if row["expert"] == "procedural":
                    if not self.procedures or row["proof"] != self._support(
                        member, row["event"], row["evidence_id"]
                    ):
                        continue
                    if row["expires_at"] <= self.clock():
                        continue
                cost = len(row["content"].encode())
                if cost <= max_tokens:
                    items.append(self._item(row))
                    max_tokens -= cost
                if len(items) >= 20:
                    break
        return items
