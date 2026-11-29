# Run and investigate

Python 3.11–3.13 and Node 22 are used for checks. Docker and Go 1.27.4 are needed only for a fresh live cluster. The default app is a reader for committed actual-run evidence.

```sh
python -m venv .venv
# Activate the environment using your shell's normal activation command.
python -m pip install -r requirements-lock.txt
python run.py --port 8912
```

Open <http://127.0.0.1:8912/>. Select **Readiness failure**, inspect the unready Pod's runtime image ID, move the observation cursor, then open the source JSON. Qualification links the five scenarios. Export downloads the complete operation and its event chain. `/legacy` preserves the original static Linux Deployment review and does not contact a cluster.

## Create only this cluster

The bootstrap supports Windows/Linux amd64. Docker must already be running. It does not install global tools, merge kubeconfigs, change the user's current context, or contact a cloud cluster.

```sh
python scripts/bootstrap_tools.py
python scripts/cluster.py start
python scripts/build_workload.py
python scripts/delivery.py initialize
python scripts/qualify.py
python scripts/reconcile.py
python run.py --live --port 8912
```

`MANIFEST_GO` can name an existing Go executable. Otherwise `go` must be on PATH. The builder compiles three static Linux workloads from the committed source, imports them directly, verifies imported manifest bytes, and registers digest-addressed local references. Its generated image catalog stays under ignored `runtime/`.

Cluster: `manifest-review-lab`; node: `k3d-manifest-review-lab-server-0`; network: `k3d-manifest-review-lab`; namespace: `manifest-review-study`; context: `k3d-manifest-review-lab`. API: `https://127.0.0.1:16912`. Private kubeconfig: `runtime/cluster/kubeconfig.yaml`. Four named volumes hold state/kubelet/logs/CNI; k3d owns its named image-import volume. There are no user credential or project-directory mounts.

The single server is capped at 2304 MiB. Its CPU cap is set to two immediately after k3d creation because k3d exposes no create-time CPU flag. The brief bootstrap interval has no CPU cap. K3s documents a baseline of two cores and 2 GB before workloads. Three simultaneous controlled Pods each have a 32 MiB memory limit and 100m CPU limit. Traefik, ServiceLB, metrics-server and local-storage are disabled. k3d's privileged node is a local development tool, not an isolation boundary for untrusted workloads.

## Failure handling

| Observation | Action |
| --- | --- |
| `ProgressDeadlineExceeded` with v2-unready | Inspect readiness and old-version samples; deploy v2 or restore v1 explicitly. |
| API timeout / observer-error | Check the dedicated container, then resume the same operation; do not invent a new key merely to retry a lost acknowledgement. |
| UID, generation, spec or namespace drift | Inspect retained source JSON. Do not adopt or overwrite unexpected objects. Use a separately initialized study after resolving ownership manually. |
| Changed processing files | Restart the preview. Active intents bound to old code are rejected; retain their exports. |
| Another local writer owns the lock | Let its bounded run finish or stop that exact owned process. Do not delete the lock file to bypass a live owner. |
| Storage/attempt budget reached | Export evidence and use a separate database after the active operation is terminal. |

CLI recovery and export:

```sh
python scripts/delivery.py list
python scripts/delivery.py resume --id OPERATION_UUID
python scripts/delivery.py export --id OPERATION_UUID --output operation.json
```

Use the same `--database` argument for all commands when choosing a separate ledger. The local file lock is shared through the dedicated cluster directory. External writers bypass that lock; resourceVersion checks and observed drift detection do not constitute a distributed fencing service.

## Stop without deleting evidence

Stop the preview with Ctrl+C, then:

```sh
python scripts/cluster.py stop
```

Only the labeled owned node is stopped. SQLite, kubeconfig and volumes remain. The bootstrap refuses to operate on a pre-existing container or named volume without its ownership label. Do not run these instructions against an unrelated Docker/Kubernetes context.

## Checks

```sh
python -m unittest discover -s tests -v
node --test
python check_js.py
node --check delivery/static/app.js
python scripts/reconcile.py
```

`scripts/qualify.py` performs actual bounded mutations in the dedicated namespace, including an owned process kill. `scripts/reconcile.py` independently reads retained JSON and imports no application code. The hosted browser workflow starts Chromium, verifies actual downloads, deploys/cancels/restores a release and records a WebM. Local screenshots are captured separately through the running app; CI execution status is reported only after the hosted run completes.
