"""Local intent ledger with immutable, hash-chained observations and bounded storage."""

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import uuid

from .model import Conflict, Missing, SCHEMA, canonical, digest, key

TERMINAL = ("succeeded", "failed", "rejected", "cancelled")
MAX_EVENTS = 300
MAX_PAYLOAD_BYTES = 128 * 1024 * 1024


class ClosingConnection(sqlite3.Connection):
    def __exit__(self, *args):
        try:
            return super().__exit__(*args)
        finally:
            self.close()


def now():
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS operations (
                    id TEXT PRIMARY KEY, request_key TEXT NOT NULL UNIQUE,
                    request_hash TEXT NOT NULL, definition TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('pending','applying','observing','succeeded','failed','rejected','cancelled')),
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                    revision INTEGER NOT NULL DEFAULT 1,
                    applied TEXT, attempts INTEGER NOT NULL DEFAULT 0,
                    cancel_requested INTEGER NOT NULL DEFAULT 0
                );
                CREATE UNIQUE INDEX IF NOT EXISTS one_active ON operations((1))
                    WHERE status IN ('pending','applying','observing');
                CREATE TABLE IF NOT EXISTS events (
                    operation_id TEXT NOT NULL REFERENCES operations(id),
                    sequence INTEGER NOT NULL, observed_at TEXT NOT NULL,
                    kind TEXT NOT NULL, payload TEXT NOT NULL,
                    previous_hash TEXT NOT NULL, hash TEXT NOT NULL,
                    PRIMARY KEY(operation_id, sequence)
                );
                CREATE TRIGGER IF NOT EXISTS fixed_definition BEFORE UPDATE OF id,request_key,request_hash,definition,created_at ON operations
                    BEGIN SELECT RAISE(ABORT,'immutable operation definition'); END;
                CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events
                    BEGIN SELECT RAISE(ABORT,'immutable event'); END;
                CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events
                    BEGIN SELECT RAISE(ABORT,'immutable event'); END;
            """)

    def connect(self):
        db = sqlite3.connect(self.path, timeout=5, factory=ClosingConnection)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        return db

    @contextmanager
    def transaction(self):
        db = self.connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def _append(self, db, operation_id, kind, payload):
        previous = db.execute(
            "SELECT sequence,hash FROM events WHERE operation_id=? ORDER BY sequence DESC LIMIT 1",
            (operation_id,),
        ).fetchone()
        sequence = previous["sequence"] + 1 if previous else 1
        if sequence > MAX_EVENTS - (10 if kind == "observation" else 0):
            raise Conflict("Observation limit reached for this operation")
        raw = canonical(payload)
        total = db.execute(
            "SELECT coalesce(sum(length(CAST(payload AS BLOB))),0) FROM events"
        ).fetchone()[0]
        if total + len(raw.encode("utf-8")) > MAX_PAYLOAD_BYTES - (
            1_000_000 if kind == "observation" else 0
        ):
            raise Conflict(
                "Study storage budget exhausted; export and start a separate database"
            )
        observed_at = now()
        parent = previous["hash"] if previous else "0" * 64
        record = {
            "operation_id": operation_id,
            "sequence": sequence,
            "observed_at": observed_at,
            "kind": kind,
            "payload": payload,
            "previous_hash": parent,
        }
        db.execute(
            "INSERT INTO events VALUES (?,?,?,?,?,?,?)",
            (operation_id, sequence, observed_at, kind, raw, parent, digest(record)),
        )

    @staticmethod
    def _object(row):
        if row is None:
            raise Missing("Operation not found")
        value = dict(row)
        value["definition"] = json.loads(value["definition"])
        value["applied"] = json.loads(value["applied"]) if value["applied"] else None
        return value

    def create(self, request_key, request, definition):
        key(request_key)
        with self.transaction() as db:
            prior = db.execute(
                "SELECT * FROM operations WHERE request_key=?", (request_key,)
            ).fetchone()
            if prior:
                if prior["request_hash"] != digest(request):
                    raise Conflict("Request key was already bound to different content")
                return self._object(prior), False
            if db.execute("SELECT count(*) FROM operations").fetchone()[0] >= 100:
                raise Conflict("This bounded database holds at most 100 operations")
            if db.execute(
                "SELECT 1 FROM operations WHERE status IN ('pending','applying','observing')"
            ).fetchone():
                raise Conflict("One operation is already active")
            identifier = str(uuid.uuid4())
            created = now()
            db.execute(
                "INSERT INTO operations(id,request_key,request_hash,definition,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
                (
                    identifier,
                    request_key,
                    digest(request),
                    canonical(definition),
                    "pending",
                    created,
                    created,
                ),
            )
            self._append(
                db,
                identifier,
                "intent",
                {
                    "schema": SCHEMA,
                    "definition": definition,
                    "request_hash": digest(request),
                },
            )
            return (
                self._object(
                    db.execute(
                        "SELECT * FROM operations WHERE id=?", (identifier,)
                    ).fetchone()
                ),
                True,
            )

    def get(self, identifier):
        with self.connect() as db:
            return self._object(
                db.execute(
                    "SELECT * FROM operations WHERE id=?", (identifier,)
                ).fetchone()
            )

    def list(self):
        with self.connect() as db:
            return [
                self._object(row)
                for row in db.execute(
                    "SELECT * FROM operations ORDER BY created_at DESC,id DESC"
                )
            ]

    def append(self, identifier, kind, payload):
        with self.transaction() as db:
            self._object(
                db.execute(
                    "SELECT * FROM operations WHERE id=?", (identifier,)
                ).fetchone()
            )
            self._append(db, identifier, kind, payload)

    def transition(self, identifier, status, detail, applied=None):
        with self.transaction() as db:
            current = self._object(
                db.execute(
                    "SELECT * FROM operations WHERE id=?", (identifier,)
                ).fetchone()
            )
            allowed = {
                "pending": {"applying", "rejected", "cancelled"},
                "applying": {"observing", "rejected", "failed", "cancelled"},
                "observing": {"succeeded", "failed", "rejected", "cancelled"},
            }
            if status not in allowed.get(current["status"], set()):
                raise Conflict(f"Invalid transition {current['status']} → {status}")
            self._append(
                db,
                identifier,
                "transition",
                {
                    "from": current["status"],
                    "to": status,
                    "detail": detail,
                    "applied": applied,
                },
            )
            db.execute(
                "UPDATE operations SET status=?,updated_at=?,revision=revision+1,applied=coalesce(?,applied) WHERE id=?",
                (status, now(), canonical(applied) if applied else None, identifier),
            )

    def attempt(self, identifier):
        with self.transaction() as db:
            row = self._object(
                db.execute(
                    "SELECT * FROM operations WHERE id=?", (identifier,)
                ).fetchone()
            )
            if row["status"] in TERMINAL:
                return False
            if row["attempts"] >= 3:
                raise Conflict(
                    "Three observer attempts exhausted; inspect retained evidence"
                )
            self._append(
                db, identifier, "observer-start", {"attempt": row["attempts"] + 1}
            )
            db.execute(
                "UPDATE operations SET attempts=attempts+1 WHERE id=?", (identifier,)
            )
            return True

    def cancel(self, identifier, revision):
        if type(revision) is not int or not 1 <= revision <= 1000:
            raise ValueError("Revision must be a positive integer")
        with self.transaction() as db:
            current = self._object(
                db.execute(
                    "SELECT * FROM operations WHERE id=?", (identifier,)
                ).fetchone()
            )
            if (
                current["revision"] != revision
                or current["status"] in TERMINAL
                or current["cancel_requested"]
            ):
                raise Conflict("Operation changed or is already terminal")
            self._append(
                db,
                identifier,
                "cancel-request",
                {
                    "revision": revision,
                    "meaning": "Stop local observation; Kubernetes continues reconciling",
                },
            )
            db.execute(
                "UPDATE operations SET cancel_requested=1,revision=revision+1,updated_at=? WHERE id=?",
                (now(), identifier),
            )

    def export(self, identifier):
        with self.connect() as db:
            db.execute("BEGIN")
            operation = self._object(
                db.execute(
                    "SELECT * FROM operations WHERE id=?", (identifier,)
                ).fetchone()
            )
            events = []
            parent = "0" * 64
            for row in db.execute(
                "SELECT * FROM events WHERE operation_id=? ORDER BY sequence",
                (identifier,),
            ):
                item = dict(row)
                item["payload"] = json.loads(item["payload"])
                claimed = item.pop("hash")
                if (
                    item["sequence"] != len(events) + 1
                    or item["previous_hash"] != parent
                    or digest(item) != claimed
                ):
                    raise Conflict("Stored event chain failed integrity validation")
                item["hash"] = claimed
                parent = claimed
                events.append(item)
            if (
                not events
                or events[0]["kind"] != "intent"
                or events[0]["payload"]["definition"] != operation["definition"]
                or events[0]["payload"]["request_hash"] != operation["request_hash"]
            ):
                raise Conflict("Operation definition is not bound to its first event")
            state, applied = "pending", None
            for event in events:
                if event["kind"] == "transition":
                    transition = event["payload"]
                    if transition["from"] != state:
                        raise Conflict("Transition history is discontinuous")
                    state = transition["to"]
                    applied = transition.get("applied") or applied
            if operation["status"] != state or operation["applied"] != applied:
                raise Conflict(
                    "Operation projection differs from immutable transition history"
                )
            return {
                "schema": SCHEMA,
                "operation": operation,
                "events": events,
                "chain_head": parent,
            }
