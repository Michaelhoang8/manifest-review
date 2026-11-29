"""Independent stdlib oracle over raw retained Kubernetes JSON; imports no app code."""

import argparse
import gzip
import hashlib
import json
from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
REQUIRED = {
    "baseline": "succeeded",
    "readiness-failure": "failed",
    "recovery": "succeeded",
    "rollback": "succeeded",
    "lost-ack-recovery": "succeeded",
}


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def json_hash(value):
    return sha(
        json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    )


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_case(case, record, images):
    operation = record["operation"]
    identifier = operation["id"]
    require(identifier == case["operation_id"], "Case operation identity mismatch")
    require(
        operation["status"] == REQUIRED[case["case"]] == case["actual"],
        "Case terminal outcome mismatch",
    )
    require(
        operation["definition"]["image"] == images[operation["definition"]["release"]],
        "Image catalog binding mismatch",
    )
    events = record["events"]
    require(events and events[0]["kind"] == "intent", "Missing initial intent")
    require(
        events[0]["payload"]["definition"] == operation["definition"],
        "Immutable definition mismatch",
    )
    parent, state = "0" * 64, "pending"
    observations = []
    for index, event in enumerate(events, 1):
        raw = {key: value for key, value in event.items() if key != "hash"}
        require(
            event["sequence"] == index and event["operation_id"] == identifier,
            "Event identity/order mismatch",
        )
        require(
            event["previous_hash"] == parent and json_hash(raw) == event["hash"],
            "Event hash chain mismatch",
        )
        parent = event["hash"]
        if event["kind"] == "transition":
            require(event["payload"]["from"] == state, "State history discontinuity")
            state = event["payload"]["to"]
        if event["kind"] == "observation":
            observations.append(event["payload"])
    require(
        parent == record["chain_head"] and state == operation["status"],
        "State/chain projection mismatch",
    )
    require(observations, "No actual observations")
    valid_responses = 0
    releases = {}
    for observation in observations:
        snapshot = observation["snapshot"]
        deployment = snapshot["deployment"]
        metadata, spec = deployment["metadata"], deployment["spec"]
        require(metadata["uid"] == operation["applied"]["uid"], "Deployment UID drift")
        require(
            metadata["generation"] == operation["applied"]["generation"],
            "Deployment generation drift",
        )
        require(
            metadata.get("annotations", {}).get("manifest-review.local/operation")
            == identifier,
            "Operation annotation drift",
        )
        require(
            spec["replicas"] == 2
            and spec["strategy"]
            == {
                "type": "RollingUpdate",
                "rollingUpdate": {"maxSurge": 1, "maxUnavailable": 0},
            },
            "Rollout policy mismatch",
        )
        require(
            spec["progressDeadlineSeconds"] == 20 and spec["minReadySeconds"] == 2,
            "Deadline/readiness policy mismatch",
        )
        require(
            spec["template"]["spec"]["containers"][0]["image"]
            == operation["definition"]["image"]["image"],
            "Target image mismatch",
        )
        replica_sets = {
            item["metadata"]["uid"]: item for item in snapshot["replica_sets"]
        }
        for replica in replica_sets.values():
            require(
                any(
                    owner.get("uid") == metadata["uid"] and owner.get("controller")
                    for owner in replica["metadata"].get("ownerReferences", [])
                ),
                "Foreign ReplicaSet",
            )
        for pod in snapshot["pods"]:
            owner = next(
                (
                    item["uid"]
                    for item in pod["metadata"].get("ownerReferences", [])
                    if item.get("controller")
                ),
                None,
            )
            require(
                owner in replica_sets,
                "Pod is not owned by a captured Deployment ReplicaSet",
            )
            release = pod["metadata"]["labels"]["manifest-review.local/release"]
            require(
                pod["spec"]["containers"][0]["image"] == images[release]["image"],
                "Pod image is not the source-bound release",
            )
            for status in pod.get("status", {}).get("containerStatuses", []):
                if status.get("imageID"):
                    require(
                        status["imageID"] == images[release]["image"],
                        "Runtime image identity mismatch",
                    )
        traffic = observation["traffic"]
        require(0 <= traffic["elapsed_ms"] < 10000, "Invalid sample duration")
        if traffic["ok"]:
            body = traffic["body"]
            require(
                body["release"] in images
                and body["source_sha256"] == images[body["release"]]["source_sha256"],
                "HTTP sample source identity mismatch",
            )
            require(
                isinstance(body["pod"], str)
                and body["pod"].startswith("delivery-probe-"),
                "Sample Pod name missing",
            )
            valid_responses += 1
            releases[body["release"]] = releases.get(body["release"], 0) + 1
    last = observations[-1]
    snapshot = last["snapshot"]
    deployment = snapshot["deployment"]
    status = deployment["status"]
    require(
        status.get("observedGeneration", 0) >= operation["applied"]["generation"],
        "Terminal claim precedes controller observation",
    )
    if operation["status"] == "failed":
        require(
            any(
                item.get("type") == "Progressing"
                and item.get("status") == "False"
                and item.get("reason") == "ProgressDeadlineExceeded"
                for item in status.get("conditions", [])
            ),
            "Failure does not have controller deadline evidence",
        )
        unready = [
            pod
            for pod in snapshot["pods"]
            if pod["metadata"]["labels"].get("manifest-review.local/release")
            == "v2-unready"
        ]
        require(
            unready
            and all(
                not any(
                    item.get("ready")
                    for item in pod.get("status", {}).get("containerStatuses", [])
                )
                for pod in unready
            ),
            "Deliberate unready image was not observed unready",
        )
        require(
            all(
                item["snapshot"]["deployment"]
                .get("status", {})
                .get("availableReplicas", 0)
                >= 2
                for item in observations
            ),
            "Readiness-failure availability claim is not supported by all observations",
        )
        require(
            set(releases) == {"v1"},
            "Failed rollout unexpectedly sampled another release",
        )
    else:
        require(
            [
                status.get(key, 0)
                for key in (
                    "updatedReplicas",
                    "readyReplicas",
                    "availableReplicas",
                    "replicas",
                )
            ]
            == [2, 2, 2, 2],
            "Successful controller counts mismatch",
        )
        active = [
            pod
            for pod in snapshot["pods"]
            if not pod["metadata"].get("deletionTimestamp")
        ]
        require(len(active) == 2, "Successful operation lacks exactly two active Pods")
        for pod in active:
            require(
                len(pod["status"]["containerStatuses"]) == 1,
                "Unexpected container count",
            )
            item = pod["status"]["containerStatuses"][0]
            require(
                item["ready"]
                and item["imageID"] == operation["definition"]["image"]["image"],
                "Success Pod readiness/image mismatch",
            )
        endpoints = {
            endpoint.get("targetRef", {}).get("uid")
            for group in snapshot["endpoint_slices"]
            if group["metadata"]["labels"].get("kubernetes.io/service-name")
            == "delivery-probe"
            for endpoint in group.get("endpoints", [])
            if endpoint.get("conditions", {}).get("ready") is True
        }
        require(
            endpoints == {pod["metadata"]["uid"] for pod in active},
            "Success ready endpoints differ from the two owned Pods",
        )
        require(
            last["traffic"]["ok"]
            and last["traffic"]["body"]["release"]
            == operation["definition"]["release"],
            "Success lacks a target-version sample",
        )
    if case["case"] == "lost-ack-recovery":
        require(
            case["killed_pid"] == case["applied_marker"]["pid"],
            "Killed PID is not the marker-writing observer",
        )
        require(
            case["generation_before_resume"]
            == case["generation_after_resume"]
            == case["applied_marker"]["generation"],
            "Recovery created another generation",
        )
        require(
            case["concurrent_observer_rejected"]
            and any(event["kind"] == "recovered-application" for event in events),
            "Missing lock/recovery evidence",
        )
    return {
        "case": case["case"],
        "status": operation["status"],
        "observations": len(observations),
        "successful_http_samples": valid_responses,
        "failed_http_samples": len(observations) - valid_responses,
        "sampled_releases": releases,
        "minimum_observed_available": min(
            item["snapshot"]["deployment"].get("status", {}).get("availableReplicas", 0)
            for item in observations
        ),
        "first_received_at": next(
            event["observed_at"] for event in events if event["kind"] == "observation"
        ),
        "last_elapsed_ms": last["elapsed_ms"],
        "generation": operation["applied"]["generation"],
        "chain_head": parent,
    }


def reconcile(directory):
    directory = Path(directory)
    report = json.loads((directory / "qualification.json").read_text(encoding="utf-8"))
    require(
        {item["case"] for item in report["cases"]} == set(REQUIRED)
        and len(report["cases"]) == len(REQUIRED),
        "Exact scenario inventory required",
    )
    results, records = [], {}
    for case in report["cases"]:
        require(Path(case["file"]).name == case["file"], "Unsafe artifact path")
        raw = (directory / case["file"]).read_bytes()
        require(sha(raw) == case["sha256"], "Compressed artifact hash mismatch")
        decoded = gzip.decompress(raw)
        require(sha(decoded) == case["json_sha256"], "Raw JSON hash mismatch")
        record = json.loads(decoded)
        require(
            record["operation"]["definition"]["implementation"]
            == report["implementation"],
            "Implementation binding differs across qualification",
        )
        records[case["case"]] = record
        results.append(check_case(case, record, report["images"]))

    def final_replica(record, release):
        last = [
            event["payload"]["snapshot"]
            for event in record["events"]
            if event["kind"] == "observation"
        ][-1]
        return next(
            item
            for item in last["replica_sets"]
            if item["spec"]["template"]["metadata"]["labels"].get(
                "manifest-review.local/release"
            )
            == release
        )

    original = final_replica(records["baseline"], "v1")
    rollback = final_replica(records["rollback"], "v1")
    require(
        original["metadata"]["uid"] == rollback["metadata"]["uid"],
        "Rollback did not reuse the original ReplicaSet identity",
    )
    require(
        int(rollback["metadata"]["annotations"]["deployment.kubernetes.io/revision"])
        > int(original["metadata"]["annotations"]["deployment.kubernetes.io/revision"]),
        "Rollback revision did not advance",
    )
    return {
        "schema": "manifest-review-independent-oracle/v1",
        "checked_utc": datetime.now(timezone.utc).isoformat(),
        "status": "passed",
        "imports_application_code": False,
        "scope": "Hash-chain, source identity, raw controller/Pod/EndpointSlice/response agreement, explicit failure and unchanged-generation recovery. Sequential snapshots do not prove continuous availability.",
        "cases": results,
        "rollback_reused_replicaset_uid": original["metadata"]["uid"],
        "qualification_sha256": sha((directory / "qualification.json").read_bytes()),
        "oracle_sha256": sha(Path(__file__).read_bytes().replace(b"\r\n", b"\n")),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", default=str(ROOT / "evidence"))
    args = parser.parse_args()
    result = reconcile(args.evidence)
    destination = Path(args.evidence) / "independent-reconciliation.json"
    destination.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
