# Sources and executed evidence

## Job reference

[Affirm — Software Engineer I, Backend (Continuous Delivery)](https://job-boards.greenhouse.io/affirm/jobs/8181185003), Remote Canada. The official employer body and application form were verified on 2026-11-29. Its API first-published timestamp is 2026-11-12. [job-source.json](job-source.json) retains the source URL, API snapshot hash, concise requirement mapping and scope limits. No employer was contacted.

## Runtime

[cluster/pins.json](../cluster/pins.json) pins k3d 5.9.0, its release checksum file, K3s 1.37.2+k3s1 Linux amd64 image digest and the k3d-tools helper image digest. The bootstrap verifies the official binary checksum. [K3s requirements](https://docs.k3s.io/installation/requirements) informed the two-core/2304 MiB budget. [k3d creation flags](https://k3d.io/stable/usage/commands/k3d_cluster_create/) and the downloaded binary's help were checked for private kubeconfig and no-load-balancer behavior. [Kubernetes Deployment documentation](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/) defines controller revision/readiness/deadline behavior.

The client is the official [Kubernetes Python client](https://github.com/kubernetes-client/python), pinned to 37.0.3. `requirements-lock.txt` retains the executed dependency resolution. Third-party packages are installed, not vendored. The K3s/k3d distributions are downloaded to ignored runtime storage; their source projects retain their own licenses.

## Controlled source and actual observations

The Go HTTP fixture is original project code. Three versions are compiled from the same committed source with explicit release/readiness build variables. These are deliberately authored test workloads, not scraped production applications. Actual Kubernetes reconciles them. Source SHA-256, compiler version, binary SHA-256, Docker image ID, imported manifest digest, config digest and digest-addressed runtime image are kept separately. Docker's reported image ID is not assumed to be its config digest; the latter is read from the actual imported manifest bytes.

[qualification.json](../evidence/qualification.json) binds five actual executions to compressed raw exports, implementation hashes, image identities, server version and isolation metadata. Each JSON.gz uses deterministic compression framing; its internal timestamps and identities are actual observations. The raw events contain no kubeconfig, certificate/key, token or unrelated-cluster data. Earlier exploratory runs remain only in ignored runtime folders.

[independent-reconciliation.json](../evidence/independent-reconciliation.json) is produced by a separate stdlib oracle over these raw objects. Unit fixtures and browser response-injection tests are explicitly separate from real-cluster evidence. The live namespace is retained across local qualification reruns, so a baseline operation may restore v1 from a prior healthy release rather than represent a cold cluster start.

## Visuals and fonts

The interface is original HTML/CSS/SVG. No generated screenshots or invented telemetry are used. Ten screenshots from the running application are bound by the [capture manifest](screenshots/manifest.json). The [actual browser review](../evidence/browser-review.json) records the retained-data inspection and an additional v1 deployment submitted through the UI. Both native browser downloads match every operation field and event in read-only SQLite, independently of application export helpers.

The final mobile capture follows a measured correction to an unbroken controller-condition label that caused four pixels of page overflow. The legacy capture follows dark contrast corrections to its summary, controls, paths and badges. Desktop workflow captures precede these narrow style changes; the review records the source chronology. Hosted CI records its real browser workflow separately; an authored CI script is not evidence of a successful hosted run until that run finishes.

Unbounded and Atkinson Hyperlegible Next are bundled from a pinned [Google Fonts repository](https://github.com/google/fonts) commit. Exact upstream URLs, sizes and hashes are in [font sources](../delivery/static/fonts/sources.json). Their [Unbounded OFL](../delivery/static/fonts/Unbounded-OFL.txt) and [Atkinson OFL](../delivery/static/fonts/AtkinsonHyperlegibleNext-OFL.txt) files are preserved unchanged. The repository MIT license applies to original project code, not a relicensing of these fonts.

The original static-review behavior and tests are preserved in `portfolio/`. [LEGACY.md](LEGACY.md) and `docs/app.png` document the historical interface; they are not screenshots of the rebuilt rollout workbench.
