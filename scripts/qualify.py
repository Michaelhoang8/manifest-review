"""Execute actual local controller and process-failure scenarios; retain raw observations."""

import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import sysconfig
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from delivery.engine import configured, implementation_binding
from delivery.model import Conflict
from delivery.store import now


def save(path, value):
    raw = (json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n").encode(
        "utf-8"
    )
    path.write_bytes(gzip.compress(raw, mtime=0))
    return {
        "file": path.name,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "json_sha256": hashlib.sha256(raw).hexdigest(),
        "bytes": path.stat().st_size,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", default=str(ROOT / "runtime/qualification.db"))
    parser.add_argument("--output", default=str(ROOT / "evidence"))
    args = parser.parse_args()
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    engine = configured(args.database)
    identity = engine.kube.ensure_namespace()
    engine.kube.ensure_service()
    prefix = uuid.uuid4().hex[:12]
    cases = []
    for label, release, expected in (
        ("baseline", "v1", "succeeded"),
        ("readiness-failure", "v2-unready", "failed"),
        ("recovery", "v2", "succeeded"),
        ("rollback", "v1", "succeeded"),
    ):
        operation, _ = engine.submit(release, prefix + "-" + label)
        result = engine.run(operation["id"])
        if result["status"] != expected:
            raise AssertionError(
                f"{label}: expected {expected}, observed {result['status']}"
            )
        record = engine.store.export(operation["id"])
        cases.append(
            {
                "case": label,
                "operation_id": operation["id"],
                "expected": expected,
                "actual": result["status"],
                **save(output / f"{label}.json.gz", record),
            }
        )
        print(f"{label}: {result['status']}", flush=True)
    operation, _ = engine.submit("v2", prefix + "-lost-ack")
    marker = ROOT / "runtime" / (prefix + "-applied.json")
    command = [
        getattr(sys, "_base_executable", sys.executable),
        str(ROOT / "scripts/delivery.py"),
        "resume",
        "--database",
        args.database,
        "--id",
        operation["id"],
        "--crash-marker",
        str(marker),
    ]
    process = subprocess.Popen(
        command,
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=dict(
            os.environ,
            PYTHONPATH=os.pathsep.join([str(ROOT), sysconfig.get_path("purelib")]),
        ),
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    try:
        deadline = time.monotonic() + 30
        while not marker.exists() and time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(
                    "Controlled observer exited before the crash boundary"
                )
            time.sleep(0.05)
        if not marker.exists():
            raise TimeoutError(
                "Controlled observer did not reach the API-applied boundary"
            )
        applied = json.loads(marker.read_text(encoding="utf-8"))
        if applied["pid"] != process.pid:
            raise AssertionError(
                "Fault marker must come from the exact owned process that will be killed"
            )
        concurrent_rejected = False
        try:
            engine.run(operation["id"])
        except Conflict:
            concurrent_rejected = True
        if not concurrent_rejected:
            raise AssertionError(
                "Second observer acquired the same cluster writer lock"
            )
        process.kill()
        process.wait(timeout=10)
        return_code = process.returncode
    finally:
        if process.poll() is None:
            process.kill()
        process.communicate(timeout=10)
    before = engine.kube.deployment()
    if engine.store.get(operation["id"])["status"] != "applying":
        raise AssertionError(
            "The process was not killed before local API acknowledgement"
        )
    result = engine.run(operation["id"])
    after = engine.kube.deployment()
    if (
        result["status"] != "succeeded"
        or before["metadata"]["generation"] != after["metadata"]["generation"]
        or applied["generation"] != after["metadata"]["generation"]
    ):
        raise AssertionError("Recovery did not preserve the applied generation")
    record = engine.store.export(operation["id"])
    if not any(event["kind"] == "recovered-application" for event in record["events"]):
        raise AssertionError("Recovery was not recorded")
    cases.append(
        {
            "case": "lost-ack-recovery",
            "operation_id": operation["id"],
            "expected": "succeeded",
            "actual": result["status"],
            "killed_pid": process.pid,
            "exit_code": return_code,
            "concurrent_observer_rejected": True,
            "applied_marker": applied,
            "generation_before_resume": before["metadata"]["generation"],
            "generation_after_resume": after["metadata"]["generation"],
            **save(output / "lost-ack-recovery.json.gz", record),
        }
    )
    report = {
        "schema": "manifest-review-qualification/v1",
        "executed_utc": now(),
        "environment": sys.platform,
        "scope": "Actual single-node loopback Kubernetes and owned local observer process; sequential sampled API observations, not continuous uptime evidence",
        "identity": identity,
        "implementation": implementation_binding(),
        "images": engine.images,
        "isolation": json.loads(
            (ROOT / "runtime/cluster/isolation.json").read_text(encoding="utf-8")
        ),
        "server_version": engine.kube.request("GET", "/version"),
        "cases": cases,
    }
    (output / "qualification.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    print(
        "Five actual scenarios retained, including owned process kill and generation-preserving recovery."
    )


if __name__ == "__main__":
    main()
