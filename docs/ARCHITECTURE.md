# Delivery and observation protocol

The Python service controls one named local Deployment through the official Kubernetes client. Kubernetes performs rollout reconciliation; this project records and checks the resulting objects. It does not implement a scheduler or a replacement Deployment controller.

```text
Browser → bounded local HTTP adapter → SQLite intent ledger
                                          ↓
                              one cluster-wide file lock
                                          ↓
                              TLS Kubernetes API write
                                          ↓
          Deployment → ReplicaSet → Pods → ready EndpointSlices
                                          ↓
                    sequential API reads + one /version sample
                                          ↓
                        immutable hash-chained observations
```

## State and crash boundary

| State | Meaning | Next states |
| --- | --- | --- |
| pending | Immutable intent committed; no API write acknowledged | applying, rejected, cancelled |
| applying | Intent may or may not have reached Kubernetes | observing, rejected, failed, cancelled |
| observing | Exact API UID, generation and normalized spec acknowledged locally | succeeded, failed, rejected, cancelled |
| terminal | Outcome retained; replay does not deploy again | none |

Each request key binds the requested release. Repeating the same key returns its original operation; different request content conflicts. One active operation is admitted per ledger. A cluster-directory file lock excludes this application's concurrent writers even when they point at different ledgers. This is local coordination, not distributed consensus or protection against an administrator using another client.

Before replacement, the observer checks the expected Deployment UID and exact controlled spec. The API `PUT` carries the read resourceVersion and UID. A conflicting API write is rejected. The operation annotation is on Deployment metadata, not its Pod template, so retry bookkeeping does not create ReplicaSets or prevent reuse of an earlier template.

If the process dies after the API write but before SQLite acknowledgement, restart checks its annotation, UID and spec before recording `recovered-application`. The actual fault drill kills the exact PID that writes the post-apply marker. Recovery must preserve the observed generation. This is an idempotent reconciliation protocol within the exclusive-writer assumption, not an unlimited exactly-once network guarantee.

After acknowledgement, changes to UID, generation, operation annotation or spec fail closed. Generation checks also detect a spec change followed by a revert. A new release submission rejects a current spec outside the three controlled templates. The source-file binding is captured when the process imports the engine; changed processing files require a process restart. An older active intent cannot silently resume under changed implementation hashes.

## Success and failure gates

Success requires the current generation to be observed; two updated, ready and available replicas with total replicas two; two active Pods owned through the captured ReplicaSets; matching runtime image IDs; the same two ready EndpointSlice target UIDs; and a sampled response carrying the target release and workload source hash. This is stricter than a status count alone.

The deliberate failure case requires the actual controller condition `Progressing=False / ProgressDeadlineExceeded`. A local 90-second observer timeout is reported separately. The controller's deadline can be observed after its configured 20 seconds because reconciliation and polling are not instantaneous.

Stopping observation records a cancellation and releases local coordination. It does not issue a rollback and does not prevent a write already in flight. Kubernetes continues reconciling. Restoring v1 is a separate explicit operation. After a transport error, the committed state is retained and the operator can resume, with at most three observer attempts.

Cancellation uses a revision check and accepts only one request per operation. Repeated requests cannot consume the event space reserved for the terminal transition.

## Evidence, clocks and bounds

API resources are read sequentially, so an observation is not an atomic cluster snapshot. Kubernetes conditions carry their own source timestamps. `observed_at` is the local UTC receipt time. `elapsed_ms` uses a monotonic clock within one observer attempt. The UI charts one selected attempt and does not connect elapsed clocks across process restarts.

Each event includes its operation, sequence, kind, payload, receipt time and previous hash. SQLite triggers prevent ordinary updates/deletes to events and changes to operation definitions. Exports verify the chain, initial intent and terminal projection. Hash chains detect accidental corruption; they are not signatures and cannot resist a privileged writer rewriting the database and hashes together.

Limits: 100 operations per database; 300 total events per operation with terminal-event reserve; 128 MiB of event payloads with an observation reserve; 8 MB API response limit; one 90-second observation budget per attempt; 4 KB new API request body. Live mutation accepts only three locally built image identities. There is no arbitrary manifest, namespace, image, URL or shell-command input.
