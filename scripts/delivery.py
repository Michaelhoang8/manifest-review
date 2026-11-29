"""Initialize, submit, resume or export the dedicated local rollout study."""

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from delivery.engine import configured


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command", choices=("initialize", "submit", "resume", "export", "list")
    )
    parser.add_argument("--database", default=str(ROOT / "runtime/delivery.db"))
    parser.add_argument("--release", choices=("v1", "v2-unready", "v2"))
    parser.add_argument("--key")
    parser.add_argument("--id")
    parser.add_argument("--output")
    parser.add_argument("--crash-marker")
    args = parser.parse_args()
    engine = configured(args.database)
    if args.command == "initialize":
        identity = engine.kube.ensure_namespace()
        engine.kube.ensure_service()
        print(json.dumps(identity))
    elif args.command == "submit":
        operation, created = engine.submit(args.release, args.key)
        print(json.dumps({"id": operation["id"], "created": created}), flush=True)
        print(json.dumps(engine.run(operation["id"], args.crash_marker)))
    elif args.command == "resume":
        print(json.dumps(engine.run(args.id, args.crash_marker)))
    elif args.command == "export":
        result = engine.store.export(args.id)
        if not args.output:
            parser.error("Export requires --output")
        Path(args.output).write_text(
            json.dumps(result, indent=2) + "\n", encoding="utf-8"
        )
        print(f"Exported {len(result['events'])} hash-chained events")
    else:
        print(json.dumps(engine.store.list(), indent=2))


if __name__ == "__main__":
    main()
