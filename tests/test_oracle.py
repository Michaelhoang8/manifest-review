"""Corrupt retained evidence, recompute wrapper hashes, and require semantic rejection."""

import copy
import gzip
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "independent_reconcile", ROOT / "scripts/reconcile.py"
)
ORACLE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ORACLE)


class OracleMutationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.report = json.loads(
            (ROOT / "evidence/qualification.json").read_text(encoding="utf-8")
        )
        for case in self.report["cases"]:
            shutil.copyfile(ROOT / "evidence" / case["file"], self.root / case["file"])
        self.save_report()

    def save_report(self):
        (self.root / "qualification.json").write_text(
            json.dumps(self.report), encoding="utf-8"
        )

    def mutate(self, name, change):
        case = next(item for item in self.report["cases"] if item["case"] == name)
        path = self.root / case["file"]
        record = json.loads(gzip.decompress(path.read_bytes()))
        change(record)
        previous = "0" * 64
        for event in record["events"]:
            event["previous_hash"] = previous
            event["hash"] = ORACLE.json_hash(
                {key: value for key, value in event.items() if key != "hash"}
            )
            previous = event["hash"]
        record["chain_head"] = previous
        raw = json.dumps(record, ensure_ascii=False).encode("utf-8")
        compressed = gzip.compress(raw, mtime=0)
        path.write_bytes(compressed)
        case.update(
            sha256=ORACLE.sha(compressed),
            json_sha256=ORACLE.sha(raw),
            bytes=len(compressed),
        )
        self.save_report()

    @staticmethod
    def last(record):
        return [
            event["payload"]
            for event in record["events"]
            if event["kind"] == "observation"
        ][-1]

    def test_unmodified_retained_evidence_passes(self):
        self.assertEqual(ORACLE.reconcile(self.root)["status"], "passed")

    def test_missing_case_rejected(self):
        self.report["cases"].pop()
        self.save_report()
        with self.assertRaisesRegex(ValueError, "inventory"):
            ORACLE.reconcile(self.root)

    def test_generic_failure_cannot_replace_controller_deadline(self):
        def change(record):
            for condition in self.last(record)["snapshot"]["deployment"]["status"][
                "conditions"
            ]:
                if condition["type"] == "Progressing":
                    condition["reason"] = "GenericFailure"

        self.mutate("readiness-failure", change)
        with self.assertRaisesRegex(ValueError, "deadline evidence"):
            ORACLE.reconcile(self.root)

    def test_wrong_runtime_image_rejected_after_rehash(self):
        self.mutate(
            "recovery",
            lambda record: self.last(record)["snapshot"]["pods"][0]["status"][
                "containerStatuses"
            ][0].update(imageID="wrong"),
        )
        with self.assertRaisesRegex(ValueError, "image identity"):
            ORACLE.reconcile(self.root)

    def test_missing_ready_endpoint_rejected_after_rehash(self):
        def change(record):
            groups = self.last(record)["snapshot"]["endpoint_slices"]
            for group in groups:
                if group.get("endpoints"):
                    group["endpoints"].pop()
                    break

        self.mutate("recovery", change)
        with self.assertRaisesRegex(ValueError, "ready endpoints"):
            ORACLE.reconcile(self.root)

    def test_wrong_http_source_rejected_after_rehash(self):
        self.mutate(
            "recovery",
            lambda record: self.last(record)["traffic"]["body"].update(
                source_sha256="0" * 64
            ),
        )
        with self.assertRaisesRegex(ValueError, "HTTP sample source"):
            ORACLE.reconcile(self.root)

    def test_killed_process_identity_must_match_marker(self):
        case = next(
            item for item in self.report["cases"] if item["case"] == "lost-ack-recovery"
        )
        case["killed_pid"] += 1
        self.save_report()
        with self.assertRaisesRegex(ValueError, "Killed PID"):
            ORACLE.reconcile(self.root)

    def test_generation_change_cannot_count_as_recovered_ack(self):
        case = next(
            item for item in self.report["cases"] if item["case"] == "lost-ack-recovery"
        )
        case["generation_after_resume"] += 1
        self.save_report()
        with self.assertRaisesRegex(ValueError, "another generation"):
            ORACLE.reconcile(self.root)


if __name__ == "__main__":
    unittest.main()
