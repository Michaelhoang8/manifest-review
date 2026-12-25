# Sources and executed evidence

## Runtime

[cluster/pins.json](../cluster/pins.json) pins k3d 5.9.0, its release checksum file, K3s 1.37.2+k3s1 Linux amd64 image digest and the k3d-tools helper image digest. The bootstrap verifies the official binary checksum. [K3s requirements](https://docs.k3s.io/installation/requirements) informed the two-core/2304 MiB budget. [k3d creation flags](https://k3d.io/stable/usage/commands/k3d_cluster_create/) and the downloaded binary's help were checked for private kubeconfig and no-load-balancer behavior. [Kubernetes Deployment documentation](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/) defines controller revision/readiness/deadline behavior.

The client is the official [Kubernetes Python client](https://github.com/kubernetes-client/python), pinned to 37.0.3. `requirements-lock.txt` retains the executed dependency resolution. Third-party packages are installed, not vendored. The K3s/k3d distributions are downloaded to ignored runtime storage; their source projects retain their own licenses.

## Controlled source and actual observations

The Go HTTP fixture is original project code. Three versions are compiled from the same committed source with explicit release/readiness build variables. These are deliberately authored test workloads, not scraped production applications. Actual Kubernetes reconciles them. Source SHA-256, compiler version, binary SHA-256, Docker image ID, imported manifest digest, config digest and digest-addressed runtime image are kept separately. Docker's reported image ID is not assumed to be its config digest; the latter is read from the actual imported manifest bytes.

[qualification.json](../evidence/qualification.json) binds five actual executions to compressed raw exports, implementation hashes, image identities, server version and isolation metadata. Each JSON.gz uses deterministic compression framing; its internal timestamps and identities are actual observations. The raw events contain no kubeconfig, certificate/key, token or unrelated-cluster data. Earlier exploratory runs remain only in ignored runtime folders.

[independent-reconciliation.json](../evidence/independent-reconciliation.json) is produced by a separate stdlib oracle over these raw objects. Unit fixtures and browser response-injection tests are explicitly separate from real-cluster evidence. The live namespace is retained across local qualification reruns, so a baseline operation may restore v1 from a prior healthy release rather than represent a cold cluster start.

## Escalators

[recorded.json](../escalators/recorded.json) holds the 32 runs behind `escalators/index.html`, recorded on 25 December 2026 on GitHub's Linux machines with the same pinned K3s version. The shoppers and escalators are one small Go program, [main.go](../escalators/app/main.go). "Record the escalators again" under Actions repeats all 32.

## Fonts

Limelight and Jost, both under the SIL Open Font License. The licence files are beside the fonts, and [sources.json](../delivery/static/fonts/sources.json) has their fingerprints.

The file checker in `classic/` came first and keeps its own tests. See [LEGACY.md](LEGACY.md).
