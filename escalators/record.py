"""Swap four running copies of a program for a new version on a real Kubernetes cluster, 32 different ways,
while a steady crowd keeps using it. Needs the cluster from scripts/cluster.py.

python -m escalators.record                    # every combination, about 20 minutes
python -m escalators.record --only 11110 11111 # just these
python -m escalators.record --only 11111 --compare   # and check they come out like the recorded ones
"""

import argparse
import itertools
import json
import os
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent
SPACE, IMAGE = "escalators", "escalators-lab:1"
K3D = ROOT / ".runtime" / ("k3d.exe" if os.name == "nt" else "k3d")
COPIES, WARM_UP, RIDE, EVERY, LENGTH, SWAP_AT = 4, 3000, 1600, 125, 32000, 3000
#          check: wait until a new one says it's ready    turns: one at a time    finish: let riders reach the top
#          pause: stop sending people a moment before stopping it                 works: the new version isn't broken
SWITCHES = ("check", "turns", "finish", "pause", "works")


def build():
    subprocess.run(
        ["go", "build", "-trimpath", "-ldflags", "-s -w", "-o", "workload", "main.go"],
        cwd=HERE / "app", check=True, env=dict(os.environ, CGO_ENABLED="0", GOOS="linux", GOARCH="amd64"),
    )
    label = "io.manifest-review.owner=manifest-review-lab"
    subprocess.run(["docker", "build", "-q", "--provenance=false", "--label", label, "-t", IMAGE, "."], cwd=HERE / "app", check=True)
    (HERE / "app/workload").unlink()
    subprocess.run([str(K3D), "image", "import", IMAGE, "-c", "manifest-review-lab", "--mode", "direct"], check=True)


def container(env, **more):
    return {
        "name": "app", "image": IMAGE, "imagePullPolicy": "Never",
        "env": [{"name": k, "value": str(v)} for k, v in env.items()],
        "resources": {"limits": {"cpu": "250m", "memory": "48Mi"}, "requests": {"cpu": "10m", "memory": "16Mi"}},
        **more,
    }


def deployment(on, version):
    more = {}
    if on["check"]:
        more["readinessProbe"] = {"httpGet": {"path": "/ready", "port": 8080}, "periodSeconds": 1, "failureThreshold": 1}
    if on["pause"]:
        more["lifecycle"] = {"preStop": {"sleep": {"seconds": 3}}}
    env = {
        "PART": "ride", "VERSION": version, "WARM_UP_MS": WARM_UP, "RIDE_MS": RIDE,
        "BROKEN": "yes" if version == "new" and not on["works"] else "no",
        "LET_RIDERS_FINISH": "yes" if on["finish"] else "no",
    }
    turns = {"type": "RollingUpdate", "rollingUpdate": {"maxSurge": 1, "maxUnavailable": 0}}
    return {
        "apiVersion": "apps/v1", "kind": "Deployment", "metadata": {"name": "escalators", "namespace": SPACE},
        "spec": {
            "replicas": COPIES, "selector": {"matchLabels": {"app": "escalators"}},
            "strategy": turns if on["turns"] else {"type": "Recreate"},
            "template": {
                "metadata": {"labels": {"app": "escalators", "version": version}},
                "spec": {"terminationGracePeriodSeconds": 12, "containers": [container(env, **more)]},
            },
        },
    }


def stamp(text):
    return int(text.timestamp() * 1000) if text else None


def record(api, apps, on):
    from kubernetes.client.exceptions import ApiException

    for delete in (lambda: apps.delete_namespaced_deployment("escalators", SPACE, grace_period_seconds=0),
                   lambda: api.delete_collection_namespaced_pod(SPACE, grace_period_seconds=0)):
        try:
            delete()
        except ApiException as error:
            if error.status != 404:
                raise
    while api.list_namespaced_pod(SPACE).items:
        time.sleep(0.3)
    apps.create_namespaced_deployment(SPACE, deployment(on, "old"))

    def pods():
        return [p for p in api.list_namespaced_pod(SPACE).items if (p.metadata.labels or {}).get("app") == "escalators"]

    # Without the check, Kubernetes calls them ready long before they are. Give them time to really start.
    while sum(bool(p.status.container_statuses and p.status.container_statuses[0].ready) for p in pods()) < COPIES:
        time.sleep(0.2)
    time.sleep(WARM_UP / 1000 + 1.5)
    target = api.read_namespaced_service("escalators", SPACE).spec.cluster_ip
    env = {"PART": "crowd", "TARGET": f"http://{target}:8080", "EVERY_MS": EVERY, "FOR_MS": LENGTH}
    api.create_namespaced_pod(SPACE, {
        "apiVersion": "v1", "kind": "Pod", "metadata": {"name": "crowd", "labels": {"app": "crowd"}},
        "spec": {"restartPolicy": "Never", "containers": [container(env)]},
    })
    while api.read_namespaced_pod("crowd", SPACE).status.phase == "Pending":
        time.sleep(0.05)
    opened = time.time() * 1000
    swapped, seen, finished = None, {}, None
    while True:
        now = time.time() * 1000
        if swapped is None and now - opened >= SWAP_AT:
            apps.replace_namespaced_deployment("escalators", SPACE, deployment(on, "new"))
            swapped = now
        here = set()
        for p in pods():
            name = p.metadata.name
            here.add(name)
            it = seen.setdefault(name, {"version": p.metadata.labels["version"], "seen": now})
            state = p.status.container_statuses[0] if p.status.container_statuses else None
            if state and state.state.running and "started" not in it:
                it["started"] = now
            if state and state.ready and "open" not in it:
                it["open"] = now
            if p.metadata.deletion_timestamp and "closing" not in it:
                it["closing"] = now
        for name, it in seen.items():
            if name not in here and "gone" not in it:
                it["gone"] = now
        if api.read_namespaced_pod("crowd", SPACE).status.phase in ("Succeeded", "Failed"):
            finished = now
            break
        time.sleep(0.1)
    lines = [x.split() for x in api.read_namespaced_pod_log("crowd", SPACE).splitlines()]
    assert lines[-1] == ["DONE"], lines[-1:]
    riders = sorted([int(x[2]), int(x[3]), x[4], x[5]] for x in lines[:-1])
    zero = riders[0][0]
    names = list(seen)
    return {
        "swap": round(swapped - zero), "end": round(finished - zero),
        "pods": [{k: v if k == "version" else round(v - zero) for k, v in it.items()} for it in seen.values()],
        "riders": [[at - zero, took, result, names.index(who) if who in names else -1] for at, took, result, who in riders],
    }


def main():
    from kubernetes import client, config
    from kubernetes.client.exceptions import ApiException
    from delivery.kube import CONTEXT, credential_boundary

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", nargs="*")
    parser.add_argument("--compare", action="store_true")
    parser.add_argument("--part", help="like 1/4, to split the work")
    parser.add_argument("--output", type=Path, default=ROOT / "runtime/escalators.json")
    args = parser.parse_args()
    path = ROOT / "runtime/cluster/kubeconfig.yaml"
    credential_boundary(path)
    config.load_kube_config(str(path), context=CONTEXT, persist_config=False)
    api, apps = client.CoreV1Api(), client.AppsV1Api()
    build()
    try:
        api.create_namespace({"metadata": {"name": SPACE}})
        api.create_namespaced_service(SPACE, {
            "metadata": {"name": "escalators"},
            "spec": {"selector": {"app": "escalators"}, "ports": [{"port": 8080}]},
        })
    except ApiException as error:
        if error.status != 409:
            raise
    keys = args.only or ["".join(x) for x in itertools.product("10", repeat=len(SWITCHES))]
    if args.part:
        part, of = map(int, args.part.split("/"))
        keys = keys[part - 1 :: of]
    runs = {}
    for key in keys:
        runs[key] = record(api, apps, {name: bit == "1" for name, bit in zip(SWITCHES, key)})
        results = [r[2] for r in runs[key]["riders"]]
        print(key, {x: results.count(x) for x in ("up", "closed", "cut", "stuck")}, flush=True)
    if args.compare:
        before = json.loads((HERE / "recorded.json").read_text(encoding="utf-8"))
        lost = lambda run: sum(r[2] != "up" for r in run["riders"])  # noqa: E731
        for key, run in runs.items():
            if abs(lost(run) - lost(before[key])) > 25:
                raise SystemExit(f"{key}: lost {lost(run)}, but {lost(before[key])} when it was recorded")
    args.output.parent.mkdir(exist_ok=True)
    args.output.write_text(json.dumps(runs, separators=(",", ":")) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
