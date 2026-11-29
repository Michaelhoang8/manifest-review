# Hosted Kubernetes execution

[Run 46325372051](https://github.com/Michaelhoang8/manifest-review/actions/runs/46325372051) passed all five jobs for commit `0a6895bb8af25968a192024d3f42141d5b3d58fd` on 29 November 2026. The [run record](../evidence/ci/run.json) includes job identities and SHA-256 hashes of the original retained artifacts.

Four test jobs ran on Linux with Python 3.11, 3.12 and 3.13, and Windows with Python 3.13. Each passed 57 Python tests and the 11 preserved Node tests. The fifth job created a fresh, resource-bounded local Kubernetes cluster, built and imported the three Go workloads, performed the real delivery qualification, independently reconciled its observations, and ran Chromium against the application.

## Actual cluster outcomes

| Scenario | Observations | Successful / failed HTTP samples | Result |
| --- | ---: | ---: | --- |
| Baseline | 6 | 4 / 2 | Two ready v1 Pods; initial startup failures retained |
| Readiness failure | 41 | 41 / 0 | Deadline after approximately 20.73 seconds; all sampled responses remained v1 |
| Recovery | 9 | 9 / 0 | Healthy v2, approximately 4.17 seconds |
| Rollback | 8 | 8 / 0 | Original v1 ReplicaSet UID reused, approximately 3.69 seconds |
| Lost acknowledgement | 10 | 10 / 0 | Owned observer killed after apply; resume retained generation 5 |

[Qualification metadata](../evidence/ci/qualification.json) and the [independent oracle](../evidence/ci/independent-reconciliation.json) link the five original compressed exports. Reconciliation was repeated after downloading the artifacts. Every result field matched the hosted oracle except the new check timestamp. The retained 74 observations and 72 successful HTTP samples are discrete samples, not a continuous-availability guarantee.

## Browser evidence

The [executed workflow](../evidence/ci/browser/workflow.json) records nine checks and no unexpected JavaScript errors. It verifies source/Pod inspectors, timeline scrubbing, a saved export against its operation and hash chain, observation cancellation, a separate restoring v1 deployment, the mobile layout and fonts, and the preserved static reviewer. A separate controlled response checks that HTML-looking Pod text renders without execution.

The original [browser export](../evidence/ci/browser/browser-export.json), four PNG captures, and [WebM recording](../evidence/ci/browser/workflow.webm) are retained byte-for-byte. The [MP4 copy](../evidence/ci/browser/workflow.mp4) is an H.264 transcode for convenient playback; its [media manifest](../evidence/ci/browser/media.json) records both file hashes and the conversion. Both versions are 1440×1000 and 10.68 seconds. There is no voiceover or staged replacement footage.

## Failed runs and correction

The [initial run](https://github.com/Michaelhoang8/manifest-review/actions/runs/46324043263) rejected Docker's reported ports. An initial change to tolerate unbound exposed-port entries did not fix the [second run](https://github.com/Michaelhoang8/manifest-review/actions/runs/46324735102). Its retained diagnostic showed that configured port bindings used the bare key `6443`, while active bindings used `6443/tcp`.

The final change normalizes that exact default-TCP spelling before checking both maps. It still rejects duplicate aliases, UDP, extra ports, public interfaces, the wrong port and publish-all-ports. The successful qualification retains both original Docker maps, showing the same loopback-only endpoint. No isolation check was disabled.

No private kubeconfig, credentials, default-cluster data or unrelated application state is included. Pre-existing local evidence also present in GitHub's upload was not copied into this hosted evidence directory or described as newly executed.
