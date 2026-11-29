"""Controlled fixtures: state-machine boundaries, not live Kubernetes evidence."""

import copy
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest

from delivery.engine import Engine, writer_lock
from delivery.kube import credential_boundary
from delivery.model import (
    Conflict,
    Missing,
    NAME,
    OPERATION,
    deployment,
    digest,
    normalized_spec,
    rollout_gate,
    spec_digest,
)
from delivery.store import Store

IMAGE = {
    "release": "v1",
    "image": "docker.io/library/manifest-review-workload@sha256:" + "a" * 64,
    "source_sha256": "b" * 64,
}


def ready_snapshot(current):
    value = copy.deepcopy(current)
    value["status"] = {
        "observedGeneration": value["metadata"]["generation"],
        "updatedReplicas": 2,
        "readyReplicas": 2,
        "availableReplicas": 2,
        "replicas": 2,
    }
    pods = [
        {
            "metadata": {
                "uid": f"pod-{i}",
                "ownerReferences": [{"uid": "rs", "controller": True}],
            },
            "status": {
                "containerStatuses": [{"ready": True, "imageID": IMAGE["image"]}]
            },
        }
        for i in range(2)
    ]
    return {
        "deployment": value,
        "replica_sets": [
            {
                "metadata": {
                    "uid": "rs",
                    "ownerReferences": [
                        {"uid": value["metadata"]["uid"], "controller": True}
                    ],
                }
            }
        ],
        "pods": pods,
        "endpoint_slices": [
            {
                "metadata": {"labels": {"kubernetes.io/service-name": NAME}},
                "endpoints": [
                    {"conditions": {"ready": True}, "targetRef": {"uid": f"pod-{i}"}}
                    for i in range(2)
                ],
            }
        ],
    }


class FakeKube:
    def __init__(self, root):
        self.current = None
        self.lock_path = root / "cluster-writer.lock"
        self.writes = 0

    def verify_namespace(self):
        pass

    def deployment(self):
        return copy.deepcopy(self.current)

    def apply(self, value, previous):
        self.writes += 1
        value["metadata"].update(
            {
                "uid": "deployment-uid",
                "generation": self.writes,
                "resourceVersion": str(self.writes),
            }
        )
        self.current = copy.deepcopy(value)
        return value

    def snapshot(self):
        return ready_snapshot(self.current)

    def traffic(self):
        return {
            "ok": True,
            "body": {"release": "v1", "source_sha256": IMAGE["source_sha256"]},
            "elapsed_ms": 1,
        }


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = Store(self.root / "study.db")
        self.kube = FakeKube(self.root)
        self.engine = Engine(self.store, self.kube, {"v1": IMAGE})

    def submit(self, key="request-0001"):
        return self.engine.submit("v1", key)[0]

    def test_full_transition_and_exact_replay(self):
        operation = self.submit()
        result = self.engine.run(operation["id"])
        self.assertEqual(result["status"], "succeeded")
        replay, created = self.engine.submit("v1", "request-0001")
        self.assertFalse(created)
        self.engine.run(replay["id"])
        self.assertEqual(self.kube.writes, 1)
        self.assertEqual(len(self.store.export(operation["id"])["events"]), 6)

    def test_changed_key_content_conflicts(self):
        self.submit()
        with self.assertRaises(Conflict):
            self.store.create("request-0001", {"release": "other"}, {})

    def test_only_one_active_intent_across_connections(self):
        outcomes = []
        barrier = threading.Barrier(2)

        def create(number):
            barrier.wait()
            try:
                Store(self.store.path).create(f"request-{number}", {}, {})
                outcomes.append("accepted")
            except Conflict:
                outcomes.append("conflict")

        threads = [threading.Thread(target=create, args=(i,)) for i in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertCountEqual(outcomes, ["accepted", "conflict"])

    def test_applied_but_unacknowledged_recovers_without_write(self):
        operation = self.submit()
        self.store.transition(operation["id"], "applying", "fixture crash boundary")
        self.kube.apply(deployment(IMAGE, operation["id"]), None)
        self.engine.run(operation["id"])
        self.assertEqual(self.kube.writes, 1)
        self.assertIn(
            "recovered-application",
            [e["kind"] for e in self.store.export(operation["id"])["events"]],
        )

    def test_same_annotation_wrong_spec_rejected(self):
        operation = self.submit()
        self.store.transition(operation["id"], "applying", "fixture")
        value = deployment(IMAGE, operation["id"])
        value["spec"]["replicas"] = 3
        self.kube.apply(value, None)
        self.assertEqual(self.engine.run(operation["id"])["status"], "rejected")
        self.assertEqual(self.kube.writes, 1)

    def test_changed_after_intent_is_not_overwritten(self):
        operation = self.submit()
        self.kube.apply(deployment(IMAGE, "external"), None)
        self.assertEqual(self.engine.run(operation["id"])["status"], "rejected")
        self.assertEqual(self.kube.writes, 1)

    def test_lock_shared_by_different_databases(self):
        with writer_lock(self.kube.lock_path):
            with self.assertRaises(Conflict):
                with writer_lock(self.kube.lock_path):
                    self.fail("Second observer entered")

    def test_cancel_revision_and_terminal_transition(self):
        operation = self.submit()
        with self.assertRaises(Conflict):
            self.store.cancel(operation["id"], 9)
        self.store.cancel(operation["id"], 1)
        with self.assertRaises(Conflict):
            self.store.cancel(operation["id"], 2)
        self.assertEqual(
            sum(
                event["kind"] == "cancel-request"
                for event in self.store.export(operation["id"])["events"]
            ),
            1,
        )
        self.assertEqual(self.engine.run(operation["id"])["status"], "cancelled")
        self.assertEqual(self.kube.writes, 0)
        with self.assertRaises(Conflict):
            self.store.transition(operation["id"], "applying", "invalid")

    def test_unknown_id_and_invalid_inputs(self):
        with self.assertRaises(Missing):
            self.store.get("absent")
        for value in (None, [], True, "short", "x" * 65, "bad/key!"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.store.create(value, {}, {})

    def test_immutable_definitions_and_events(self):
        operation = self.submit()
        with self.store.connect() as db:
            for query in (
                "UPDATE operations SET definition='{}'",
                "UPDATE events SET payload='{}'",
                "DELETE FROM events",
            ):
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute(query)
        self.assertEqual(
            self.store.export(operation["id"])["events"][0]["kind"], "intent"
        )

    def test_tampered_projection_fails_export(self):
        operation = self.submit()
        with self.store.connect() as db:
            db.execute("UPDATE operations SET status='succeeded'")
        with self.assertRaises(Conflict):
            self.store.export(operation["id"])

    def test_tampered_event_fails_hash(self):
        operation = self.submit()
        with self.store.connect() as db:
            db.execute("DROP TRIGGER events_no_update")
            db.execute("UPDATE events SET payload='{}'")
        with self.assertRaises(Conflict):
            self.store.export(operation["id"])

    def test_defaults_normalize_but_unknown_fields_do_not(self):
        wanted = deployment(IMAGE, "id")
        actual = copy.deepcopy(wanted)
        actual["spec"]["template"]["spec"]["dnsPolicy"] = "ClusterFirst"
        self.assertEqual(spec_digest(wanted), spec_digest(actual))
        actual["spec"]["template"]["spec"]["hostNetwork"] = True
        self.assertNotEqual(spec_digest(wanted), spec_digest(actual))

    def test_readiness_requires_generation_pods_images_and_endpoints(self):
        current = self.kube.apply(deployment(IMAGE, "id"), None)
        snapshot = ready_snapshot(current)
        self.assertEqual(rollout_gate(snapshot, IMAGE["image"], 1)[0], "succeeded")
        mutations = [
            lambda x: x["deployment"]["status"].update(observedGeneration=0),
            lambda x: x["pods"][0]["status"]["containerStatuses"][0].update(
                imageID="wrong"
            ),
            lambda x: x["endpoint_slices"][0]["endpoints"][0]["conditions"].update(
                ready=False
            ),
            lambda x: x["replica_sets"][0]["metadata"]["ownerReferences"][0].update(
                uid="foreign"
            ),
        ]
        for mutate in mutations:
            changed = copy.deepcopy(snapshot)
            mutate(changed)
            self.assertEqual(rollout_gate(changed, IMAGE["image"], 1)[0], "observing")

    def test_controller_failure_is_distinct_from_old_status(self):
        current = self.kube.apply(deployment(IMAGE, "id"), None)
        snapshot = ready_snapshot(current)
        snapshot["deployment"]["status"]["conditions"] = [
            {
                "type": "Progressing",
                "status": "False",
                "reason": "ProgressDeadlineExceeded",
            }
        ]
        self.assertEqual(rollout_gate(snapshot, IMAGE["image"], 1)[0], "failed")
        self.assertEqual(rollout_gate(snapshot, IMAGE["image"], 2)[0], "observing")

    def test_current_generation_requires_fresh_controller_observation(self):
        current = self.kube.apply(deployment(IMAGE, "id"), None)
        snapshot = ready_snapshot(current)
        snapshot["deployment"]["metadata"]["generation"] = 2
        self.assertEqual(rollout_gate(snapshot, IMAGE["image"], 1)[0], "observing")

    def test_spec_revert_with_new_generation_is_rejected(self):
        operation = self.submit()
        original_snapshot = self.kube.snapshot

        def newer_generation():
            snapshot = original_snapshot()
            snapshot["deployment"]["metadata"]["generation"] += 1
            return snapshot

        self.kube.snapshot = newer_generation
        result = self.engine.run(operation["id"])
        self.assertEqual(result["status"], "rejected")
        self.assertEqual(self.kube.writes, 1)

    def test_credential_boundary_rejects_plugins_proxy_and_external_host(self):
        import yaml

        value = {
            "current-context": "k3d-manifest-review-lab",
            "contexts": [
                {
                    "name": "k3d-manifest-review-lab",
                    "context": {"cluster": "local", "user": "local"},
                }
            ],
            "clusters": [
                {
                    "name": "local",
                    "cluster": {
                        "server": "https://127.0.0.1:16912",
                        "certificate-authority-data": "fixture",
                    },
                }
            ],
            "users": [
                {
                    "name": "local",
                    "user": {
                        "client-certificate-data": "fixture",
                        "client-key-data": "fixture",
                    },
                }
            ],
        }
        path = self.root / "config.yaml"
        path.write_text(yaml.safe_dump(value), encoding="utf-8")
        credential_boundary(path)
        mutations = [
            lambda x: x["users"][0]["user"].update(exec={"command": "untrusted"}),
            lambda x: x["clusters"][0]["cluster"].update(
                {"proxy-url": "https://example.com"}
            ),
            lambda x: x["clusters"][0]["cluster"].update(server="https://example.com"),
            lambda x: x["clusters"].append(x["clusters"][0]),
        ]
        for mutate in mutations:
            changed = copy.deepcopy(value)
            mutate(changed)
            path.write_text(yaml.safe_dump(changed), encoding="utf-8")
            with self.assertRaises(ValueError):
                credential_boundary(path)


if __name__ == "__main__":
    unittest.main()
