"""Compare an actual saved browser download to read-only SQLite, without app helpers."""

import argparse
import hashlib
import json
from pathlib import Path
import sqlite3


def canonical(value):
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, required=True)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument(
        "--output", type=Path, default=Path("evidence/browser-export-verification.json")
    )
    args = parser.parse_args()
    raw = args.file.read_bytes()
    export = json.loads(raw)
    identifier = export["operation"]["id"]
    db = sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    try:
        db.execute("BEGIN")
        row = db.execute(
            "SELECT * FROM operations WHERE id=?", (identifier,)
        ).fetchone()
        if row is None:
            raise ValueError(
                "Downloaded operation does not exist in the reviewed ledger"
            )
        operation = dict(row)
        operation["definition"] = json.loads(operation["definition"])
        operation["applied"] = (
            json.loads(operation["applied"]) if operation["applied"] else None
        )
        if operation != export["operation"]:
            raise ValueError(
                "Downloaded operation differs from the current retained SQLite projection"
            )
        events = []
        previous = "0" * 64
        for row in db.execute(
            "SELECT * FROM events WHERE operation_id=? ORDER BY sequence", (identifier,)
        ):
            event = dict(row)
            event["payload"] = json.loads(event["payload"])
            core = {key: value for key, value in event.items() if key != "hash"}
            if (
                event["sequence"] != len(events) + 1
                or event["previous_hash"] != previous
                or hashlib.sha256(canonical(core)).hexdigest() != event["hash"]
            ):
                raise ValueError("Stored event chain is inconsistent")
            previous = event["hash"]
            events.append(event)
        if events != export["events"] or export["chain_head"] != previous:
            raise ValueError(
                "Downloaded events differ from exact SQLite payloads or chain head"
            )
    finally:
        db.close()
    result = {
        "status": "passed",
        "scope": "Actual downloaded bytes compared to read-only SQLite operation and every exact event; independent hash-chain recomputation; no app helpers imported",
        "file": args.file.name,
        "bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "operation_id": identifier,
        "events": len(events),
        "observations": sum(item["kind"] == "observation" for item in events),
        "chain_head": previous,
        "database": args.database.name,
    }
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
