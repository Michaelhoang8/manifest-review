# Explain the project

“I built a local deployment workbench around real Kubernetes reconciliation. The interesting part is the boundary between committing a delivery request, Kubernetes accepting it, and my observer knowing that it was accepted. I retained the actual objects and responses so a reviewer can inspect the evidence rather than trust a green status label.”

## Walkthrough

1. Open the readiness-failure operation. The new image returns 503 only from readiness; its liveness endpoint remains healthy. With maxUnavailable zero and maxSurge one, the old two Pods remain while the new one fails readiness.
2. Inspect the unready Pod. Its image ID is a digest of the locally imported manifest. The response from `/version` carries the workload source hash and release. These distinguish build/source identity, desired image and actual runtime identity.
3. Move through the recorded observations. The Deployment eventually reports `ProgressDeadlineExceeded`. The configured deadline is 20 seconds; the observation appears later because controllers and polling are asynchronous.
4. Compare recovery and rollback. Healthy v2 replaces the old Pods. Restoring the v1 template reuses the original ReplicaSet UID while advancing its controller revision; an operation annotation on Deployment metadata does not contaminate the template hash.
5. Open lost acknowledgement. The qualification process kills the exact observer after the API write and before local acknowledgement. Resume recognizes the annotation/spec/UID and does not issue another rollout. Generation before and after resume is retained and equal.

## Engineering choices

**Why SQLite?** It gives the local intent, state transition and observation log a real transaction boundary with durable commits. A hash chain plus immutable-row triggers makes accidental corruption reviewable. It is not a substitute for signatures or distributed consensus.

**What does success mean?** The controller observed the current generation; two owned Pods have the exact runtime image and are ready; EndpointSlices point at those Pods; and an actual sampled response reports the target release/source. A stale status count alone is insufficient.

**What bug did review find?** A spec can change and revert while metadata.generation advances. If a gate compares status.observedGeneration only with the originally applied generation, it can certify stale readiness. I added current-generation checks and rejection of observed generation drift, plus focused regression tests.

**What is measured?** Actual local API snapshots, source condition timestamps, per-attempt monotonic durations, Pod identities and individual HTTP responses. In the retained failure run, every sampled response came from v1 and every sampled Deployment reported two available replicas. That says nothing about unobserved intervals or production traffic.

**How is it independently checked?** A separate stdlib script imports no application code. It verifies the event chain and raw objects, reconstructs success/failure conditions, matches image/source identities, checks rollback ReplicaSet reuse and verifies unchanged-generation recovery. Mutation tests recompute wrapper hashes and still reject wrong image IDs, missing endpoints, wrong source responses and invalid process/generation claims.

**What would production require?** An authenticated multi-user control plane, scoped service identities, policy and artifact trust, queue/retention design, distributed ownership/fencing, operational telemetry and deployment-specific traffic checks. This project intentionally demonstrates one bounded local workflow. It does not claim those production capabilities.

The role reference is Affirm's Engineer I Continuous Delivery posting. Be precise that this is an independently built portfolio project, not work for Affirm or experience operating its systems.
