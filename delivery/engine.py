"""One local writer; recover an applied intent by identity instead of replaying it."""

from contextlib import contextmanager
import json
import hashlib
import os
from pathlib import Path
import time

from .kube import Kube, ClusterError, ROOT
from .model import (
    Conflict,
    OPERATION,
    RELEASES,
    deployment,
    digest,
    owned,
    rollout_gate,
    spec_digest,
)
from .store import Store, TERMINAL


@contextmanager
def writer_lock(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream:
        try:
            stream.seek(0)
            if stream.read(1) == b"":
                stream.write(b"0")
                stream.flush()
            stream.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise Conflict("A local observer already owns the writer lock") from error
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


class Engine:
    def __init__(self, store, kube, images):
        self.store, self.kube, self.images = store, kube, images

    def submit(self, release, request_key):
        check_loaded()
        if release not in RELEASES:
            raise ValueError("Release must be v1, v2-unready or v2")
        self.kube.verify_namespace()
        previous = self.kube.deployment()
        if previous and not owned(previous):
            raise Conflict("Refusing to adopt an unowned Deployment")
        if previous and spec_digest(previous) not in {
            spec_digest(deployment(image, "unused")) for image in self.images.values()
        }:
            raise Conflict(
                "Existing Deployment spec is outside the controlled release catalog"
            )
        definition = {
            "release": release,
            "image": self.images[release],
            "implementation": LOADED_IMPLEMENTATION,
            "expected": (
                {
                    "uid": previous["metadata"]["uid"],
                    "spec_sha256": spec_digest(previous),
                }
                if previous
                else None
            ),
            "target_spec_sha256": spec_digest(
                deployment(self.images[release], "unused")
            ),
            "sampling": {
                "poll_seconds": 0.5,
                "observer_budget_seconds": 90,
                "traffic_path": "authenticated Kubernetes Service proxy /version",
                "atomic_snapshot": False,
            },
        }
        return self.store.create(request_key, {"release": release}, definition)

    def run(self, identifier, crash_marker=None):
        check_loaded()
        with writer_lock(self.kube.lock_path):
            try:
                current = self.store.get(identifier)
                if current["status"] in TERMINAL:
                    return current
                if current["cancel_requested"]:
                    self.store.transition(
                        identifier,
                        "cancelled",
                        "Observation cancelled; Kubernetes continues reconciling",
                    )
                    return self.store.get(identifier)
                if not self.store.attempt(identifier):
                    return self.store.get(identifier)
                self._run(identifier, crash_marker)
            except Conflict as error:
                operation = self.store.get(identifier)
                if operation["status"] not in TERMINAL:
                    self.store.transition(identifier, "rejected", str(error))
            except Exception as error:
                # Transport failures remain resumable; never write credentials/response bodies.
                self.store.append(
                    identifier,
                    "observer-error",
                    {"type": type(error).__name__, "resumable": True},
                )
                raise
            return self.store.get(identifier)

    def _run(self, identifier, crash_marker):
        operation = self.store.get(identifier)
        definition = operation["definition"]
        if operation["cancel_requested"]:
            self.store.transition(
                identifier,
                "cancelled",
                "Observation cancelled; no Kubernetes rollback was issued",
            )
            return
        if definition.get("implementation") != LOADED_IMPLEMENTATION:
            raise Conflict(
                "Implementation changed after this intent; export and submit a new operation"
            )
        if operation["status"] == "pending":
            self.store.transition(
                identifier,
                "applying",
                "Durable intent committed before the Kubernetes write",
            )
        operation = self.store.get(identifier)
        if operation["status"] == "applying":
            current = self.kube.deployment()
            if (
                current
                and owned(current)
                and current["metadata"].get("annotations", {}).get(OPERATION)
                == identifier
            ):
                if spec_digest(current) != definition["target_spec_sha256"]:
                    raise Conflict(
                        "Applied operation annotation exists but its template or strategy drifted"
                    )
                expected = definition["expected"]
                if expected and current["metadata"]["uid"] != expected["uid"]:
                    raise Conflict("Applied operation has a different Deployment UID")
                self.store.append(
                    identifier,
                    "recovered-application",
                    {
                        "uid": current["metadata"]["uid"],
                        "generation": current["metadata"]["generation"],
                        "meaning": "Observed the committed API write after a missing local acknowledgement",
                    },
                )
            else:
                expected = definition["expected"]
                if (expected is None and current is not None) or (
                    expected is not None
                    and (
                        not current
                        or not owned(current)
                        or current["metadata"]["uid"] != expected["uid"]
                        or spec_digest(current) != expected["spec_sha256"]
                    )
                ):
                    raise Conflict(
                        "Deployment changed after intent capture; refusing to overwrite it"
                    )
                current = self.kube.apply(
                    deployment(definition["image"], identifier), current
                )
                if spec_digest(current) != definition["target_spec_sha256"]:
                    raise Conflict(
                        "API-defaulted object differs from the bounded workload contract"
                    )
                if crash_marker:
                    Path(crash_marker).write_text(
                        json.dumps(
                            {
                                "id": identifier,
                                "uid": current["metadata"]["uid"],
                                "generation": current["metadata"]["generation"],
                                "pid": os.getpid(),
                            }
                        ),
                        encoding="utf-8",
                    )
                    while True:
                        time.sleep(0.1)
            self.store.transition(
                identifier,
                "observing",
                "API write bound to exact UID, generation and spec",
                {
                    "uid": current["metadata"]["uid"],
                    "generation": current["metadata"]["generation"],
                    "spec_sha256": spec_digest(current),
                },
            )
        operation = self.store.get(identifier)
        started = time.monotonic()
        while time.monotonic() - started < 90:
            fresh = self.store.get(identifier)
            if fresh["cancel_requested"]:
                self.store.transition(
                    identifier,
                    "cancelled",
                    "Observation cancelled; Kubernetes continues reconciling",
                )
                return
            snapshot = self.kube.snapshot()
            current = snapshot["deployment"]
            applied = operation["applied"]
            if (
                not current
                or not owned(current)
                or current["metadata"]["uid"] != applied["uid"]
                or current["metadata"]["generation"] != applied["generation"]
                or current["metadata"].get("annotations", {}).get(OPERATION)
                != identifier
                or spec_digest(current) != applied["spec_sha256"]
            ):
                raise Conflict(
                    "Observed Deployment ownership, identity or spec drifted"
                )
            traffic = self.kube.traffic()
            self.store.append(
                identifier,
                "observation",
                {
                    "elapsed_ms": (time.monotonic() - started) * 1000,
                    "observer_attempt": operation["attempts"],
                    "snapshot": snapshot,
                    "traffic": traffic,
                },
            )
            state, reason = rollout_gate(
                snapshot, definition["image"]["image"], applied["generation"]
            )
            if state == "succeeded" and (
                not traffic["ok"]
                or traffic.get("body", {}).get("release") != definition["release"]
                or traffic.get("body", {}).get("source_sha256")
                != definition["image"]["source_sha256"]
            ):
                state, reason = (
                    "observing",
                    "Waiting for a sampled response with the target release and workload source hash",
                )
            if state != "observing":
                self.store.transition(identifier, state, reason)
                return
            time.sleep(0.5)
        self.store.transition(
            identifier,
            "failed",
            "Local 90-second observation budget elapsed; this is not a controller deadline claim",
        )


def configured(database=ROOT / "runtime/delivery.db"):
    kube = Kube()
    images = json.loads((ROOT / "runtime/images.json").read_text(encoding="utf-8"))
    return Engine(Store(database), kube, images)


def implementation_binding():
    return {
        name: hashlib.sha256(
            (ROOT / "delivery" / name).read_bytes().replace(b"\r\n", b"\n")
        ).hexdigest()
        for name in ("model.py", "kube.py", "store.py", "engine.py")
    }


LOADED_IMPLEMENTATION = implementation_binding()


def check_loaded():
    if implementation_binding() != LOADED_IMPLEMENTATION:
        raise Conflict(
            "Processing files changed after this process started; restart before submitting or resuming"
        )
