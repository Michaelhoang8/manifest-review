# Manifest Review

A Kubernetes rollout workbench with real controller observations, source-bound workload images, durable delivery intents, and recovery after a lost API acknowledgement.

Built around the responsibilities in [Affirm's Software Engineer I, Backend — Continuous Delivery posting](https://job-boards.greenhouse.io/affirm/jobs/8181185003), Remote Canada, first published November 12, 2026. This is an independent local project; it does not access Affirm infrastructure.

![Actual failed readiness rollout, retained Pod states and sampled responses](docs/screenshots/rollout-failure.jpg)

<details>
<summary>Running application: nine more workflow views</summary>

Pod identity and exact runtime image:

![Pod identity inspector](docs/screenshots/pod-identity.jpg)

Raw hash-chained source observation:

![Source observation inspector](docs/screenshots/source-observation.jpg)

Healthy recovery and explicit rollback:

![Healthy v2 recovery](docs/screenshots/recovery.jpg)

![Restored v1 controller revision](docs/screenshots/rollback.jpg)

Five actual qualification cases:

![Qualification history](docs/screenshots/qualification.jpg)

Fixed release controls and a new v1 deployment completed through the browser:

![Live release controls](docs/screenshots/deploy-controls.jpg)

![Actual browser-submitted v1 deployment](docs/screenshots/browser-deployment.jpg)

Mobile rollout inspection and the preserved static reviewer:

![Mobile workbench](docs/screenshots/mobile.jpg)

![Static manifest review](docs/screenshots/legacy.jpg)

</details>

These are screenshots of the running application. The [capture manifest](docs/screenshots/manifest.json) binds their exact bytes and decoded dimensions. The [browser review](evidence/browser-review.json) distinguishes retained qualification observations from the additional browser-submitted deployment.

## What runs

- A pinned single-node K3s cluster inside one dedicated k3d container, exposed only on loopback.
- Three compiled Go workloads: healthy v1, v2 with deliberately failing readiness, and healthy v2. Images are imported and deployed by verified manifest digest.
- A Python/SQLite intent ledger with idempotency keys, a cluster-wide local writer lock, UID/resourceVersion/spec checks, immutable hash-chained observations, and revision-checked cancellation.
- Revision lanes, Pod identity inspection, an observation timeline, raw source events, full evidence downloads, and the preserved static manifest reviewer at `/legacy`.

## Executed qualification

| Scenario | Required evidence |
| --- | --- |
| Baseline | Two ready target-image Pods, controller generation, matching ready endpoints and target-version response |
| Readiness failure | Actual `ProgressDeadlineExceeded`; old-version responses and available-replica observations retained |
| Recovery | Healthy v2 replaces the failed template and passes the full gate |
| Rollback | Original v1 ReplicaSet UID reused with an advancing controller revision |
| Lost acknowledgement | Exact owned observer PID killed after API apply; resume preserves the already-applied generation |

[The actual run](evidence/qualification.json) and [independent reconciliation](evidence/independent-reconciliation.json) contain measured counts and timings. These are sequential local observations and individual Service-proxy HTTP samples, **not continuous uptime or production-scale evidence**. The separate oracle imports no application code. Corruption tests recompute wrapper hashes and still reject invalid image, endpoint, controller and recovery claims.

## Run the recorded study

Requires Python 3.11–3.13. No cluster is needed to browse the committed actual-run evidence.

```sh
python -m venv .venv
# Activate .venv for your shell.
python -m pip install -r requirements-lock.txt
python run.py --port 8912
```

Open <http://127.0.0.1:8912/>. Start at **Readiness failure**, inspect the unready Pod, scrub the timeline, and open its source observation. The original Linux Deployment static review remains available at `/legacy`.

For fresh live delivery, see the [runbook](docs/RUNBOOK.md). It uses a dedicated kubeconfig/context/namespace and named Docker resources; it does not modify the default Kubernetes context. The server is capped at 2304 MiB and two CPUs after bootstrap. No cloud account, paid API or external deployment target is used.

## Verify

```sh
python -m unittest discover -s tests -v
node --test
python check_js.py
node --check delivery/static/app.js
python scripts/reconcile.py
```

The tests preserve the original review checks and add state-machine/concurrency, credential-boundary, actual loopback HTTP, corruption, and deferred-response regressions. Hosted CI passed all five jobs, including a fresh Kubernetes cluster, real failure/recovery qualification, and a recorded Chromium workflow with an actual saved export. [The retained hosted evidence](docs/CI.md) identifies the tested commit, preserves the original artifacts, and explains two earlier failed isolation checks.

[Local validation](evidence/local-validation.json) records the initial 49 passing Python cases and 11 passing Node cases. After the Docker port-isolation regressions, hosted Linux Python 3.11–3.13 and Windows Python 3.13 each pass **57 Python cases and 11 Node cases**. [Independent source review](evidence/independent-review.json) documents the controller-generation regression and the repeated-cancellation guard, with its narrower review scope stated separately from the actual cluster qualification.

The actual hosted browser workflow is available as [MP4](evidence/ci/browser/workflow.mp4) and [original WebM](evidence/ci/browser/workflow.webm), lasting 10.68 seconds. It includes an observation cancellation followed by a separate v1 deployment. These additional screenshots come from that run:

<details>
<summary>Hosted Kubernetes workflow captures</summary>

![Hosted readiness failure](evidence/ci/browser/readiness-failure.png)

![Hosted five-case qualification](evidence/ci/browser/qualification.png)

![Actual cancellation of local observation](evidence/ci/browser/cancelled-observation.png)

![Hosted mobile rollout view](evidence/ci/browser/mobile.png)

</details>

Two actual browser downloads were independently compared against every event and operation field in read-only SQLite: the [failed-rollout export verification](evidence/browser-export-verification.json) and the [browser-submitted v1 verification](evidence/browser-deploy-verification.json). Both hash chains also recompute exactly.

## Design and limits

[Architecture and state machine](docs/ARCHITECTURE.md) · [Runbook](docs/RUNBOOK.md) · [Threat model](docs/THREAT_MODEL.md) · [Interview walkthrough](docs/INTERVIEW.md) · [Sources and licenses](docs/PROVENANCE.md) · [Job mapping](docs/job-source.json)

This is one local writer coordinating one bounded namespace. It does not implement distributed consensus, multi-cluster delivery, production authentication, artifact attestation or a replacement Kubernetes controller. The deliberate unready workload keeps liveness healthy. Cancellation stops observation; rollback is a separate explicit action.

Original code: [MIT](LICENSE). Bundled fonts retain their SIL Open Font License files. [Historical static-review documentation](docs/LEGACY.md) preserves the original project's scope and extraction history.
