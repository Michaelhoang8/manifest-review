"""Official client transport, isolated credential boundary, and bounded raw observations."""

import json
from pathlib import Path
import time

from kubernetes import client, config
from kubernetes.client.exceptions import ApiException
import yaml

from .model import Conflict, LABEL, NAME, NAMESPACE, OWNER, owned

CONTEXT = "k3d-manifest-review-lab"
API = "https://127.0.0.1:16912"
ROOT = Path(__file__).resolve().parents[1]


class ClusterError(RuntimeError):
    pass


def credential_boundary(path):
    value = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(value, dict) or value.get("current-context") != CONTEXT:
        raise ValueError("Only the dedicated manifest-review context is accepted")
    contexts, clusters, users = (
        value.get("contexts", []),
        value.get("clusters", []),
        value.get("users", []),
    )
    if len(contexts) != 1 or len(clusters) != 1 or len(users) != 1:
        raise ValueError(
            "Use the dedicated single-context kubeconfig, not a merged configuration"
        )
    if (
        contexts[0].get("name") != CONTEXT
        or contexts[0]["context"].get("cluster") != clusters[0].get("name")
        or contexts[0]["context"].get("user") != users[0].get("name")
    ):
        raise ValueError("Kubeconfig identity mismatch")
    cluster, user = clusters[0]["cluster"], users[0]["user"]
    if (
        set(cluster) != {"server", "certificate-authority-data"}
        or cluster.get("server") != API
        or not cluster.get("certificate-authority-data")
    ):
        raise ValueError("A loopback API and embedded trusted CA are required")
    if set(user) != {"client-certificate-data", "client-key-data"}:
        raise ValueError(
            "Only dedicated embedded client certificates are accepted; no exec plugins or external credentials"
        )
    return value


class Kube:
    def __init__(self, path=ROOT / "runtime/cluster/kubeconfig.yaml"):
        credential_boundary(path)
        settings = client.Configuration()
        config.load_kube_config(
            config_file=str(path),
            context=CONTEXT,
            client_configuration=settings,
            persist_config=False,
        )
        settings.retries = 0
        self.client = client.ApiClient(settings)
        self.identity_path = Path(path).parent / "identity.json"
        self.lock_path = Path(path).parent / "writer.lock"

    def request(self, method, path, body=None, missing=False):
        if not (
            path in ("/version", f"/api/v1/namespaces/{NAMESPACE}")
            or path.startswith(
                (
                    f"/api/v1/namespaces/{NAMESPACE}/",
                    f"/apis/apps/v1/namespaces/{NAMESPACE}/",
                    f"/apis/discovery.k8s.io/v1/namespaces/{NAMESPACE}/",
                )
            )
            or (
                path == "/api/v1/namespaces"
                and method == "POST"
                and body.get("metadata", {}).get("name") == NAMESPACE
            )
        ):
            raise ValueError("Request escaped the dedicated namespace")
        response = self.client.call_api(
            method,
            API + path,
            header_params={
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
            body=body,
            _request_timeout=(2, 5),
        )
        raw = response.read()
        if len(raw) > 8_000_000:
            raise ClusterError("Cluster response exceeds the bounded local study")
        if response.status == 404 and missing:
            return None
        if response.status == 409:
            raise Conflict(
                "Kubernetes rejected a stale resource version or existing identity"
            )
        if not 200 <= response.status < 300:
            raise ClusterError(f"Kubernetes returned HTTP {response.status}")
        return json.loads(raw)

    def ensure_namespace(self):
        path = f"/api/v1/namespaces/{NAMESPACE}"
        namespace = self.request("GET", path, missing=True)
        if namespace is None:
            namespace = self.request(
                "POST",
                "/api/v1/namespaces",
                {
                    "apiVersion": "v1",
                    "kind": "Namespace",
                    "metadata": {
                        "name": NAMESPACE,
                        "labels": {
                            LABEL: OWNER,
                            "pod-security.kubernetes.io/enforce": "restricted",
                        },
                    },
                },
            )
        if not owned(namespace):
            raise Conflict("Refusing an unowned namespace")
        identity = {
            "namespace": NAMESPACE,
            "namespace_uid": namespace["metadata"]["uid"],
            "api": API,
            "context": CONTEXT,
        }
        if (
            self.identity_path.exists()
            and json.loads(self.identity_path.read_text(encoding="utf-8")) != identity
        ):
            raise Conflict(
                "Namespace identity changed; use a separate study database after explicit reinitialization"
            )
        self.identity_path.write_text(
            json.dumps(identity, indent=2) + "\n", encoding="utf-8"
        )
        return identity

    def verify_namespace(self):
        expected = json.loads(self.identity_path.read_text(encoding="utf-8"))
        current = self.request("GET", f"/api/v1/namespaces/{NAMESPACE}")
        if (
            not owned(current)
            or current["metadata"]["uid"] != expected["namespace_uid"]
        ):
            raise Conflict("Namespace ownership or identity changed")

    def deployment(self):
        return self.request(
            "GET",
            f"/apis/apps/v1/namespaces/{NAMESPACE}/deployments/{NAME}",
            missing=True,
        )

    def apply(self, value, previous):
        self.verify_namespace()
        base = f"/apis/apps/v1/namespaces/{NAMESPACE}/deployments"
        if previous:
            value["metadata"].update(
                {
                    "uid": previous["metadata"]["uid"],
                    "resourceVersion": previous["metadata"]["resourceVersion"],
                }
            )
            return self.request("PUT", base + "/" + NAME, value)
        return self.request("POST", base, value)

    def ensure_service(self):
        path = f"/api/v1/namespaces/{NAMESPACE}/services/{NAME}"
        service = self.request("GET", path, missing=True)
        desired = {
            "apiVersion": "v1",
            "kind": "Service",
            "metadata": {
                "name": NAME,
                "namespace": NAMESPACE,
                "labels": {LABEL: OWNER},
            },
            "spec": {
                "type": "ClusterIP",
                "selector": {"app": NAME},
                "ports": [
                    {
                        "name": "http",
                        "port": 8080,
                        "targetPort": "http",
                        "protocol": "TCP",
                    }
                ],
            },
        }
        if not service:
            self.request("POST", f"/api/v1/namespaces/{NAMESPACE}/services", desired)
        elif (
            not owned(service)
            or service["spec"]["selector"] != desired["spec"]["selector"]
            or service["spec"].get("type") != "ClusterIP"
            or service["spec"]["ports"] != desired["spec"]["ports"]
        ):
            raise Conflict("Service ownership or delivery route changed")

    def snapshot(self):
        self.verify_namespace()
        objects = {"deployment": self.deployment()}
        endpoints = {
            "replica_sets": f"/apis/apps/v1/namespaces/{NAMESPACE}/replicasets",
            "pods": f"/api/v1/namespaces/{NAMESPACE}/pods",
            "endpoint_slices": f"/apis/discovery.k8s.io/v1/namespaces/{NAMESPACE}/endpointslices",
            "events": f"/api/v1/namespaces/{NAMESPACE}/events",
        }
        for name, path in endpoints.items():
            objects[name] = self.request("GET", path)["items"]
        # Sequential API reads are retained as observations, not an atomic cluster snapshot.
        return objects

    def traffic(self):
        started = time.perf_counter_ns()
        try:
            value = self.request(
                "GET",
                f"/api/v1/namespaces/{NAMESPACE}/services/{NAME}:http/proxy/version",
            )
            return {
                "ok": True,
                "body": value,
                "elapsed_ms": (time.perf_counter_ns() - started) / 1e6,
            }
        except (ClusterError, OSError, ValueError) as error:
            return {
                "ok": False,
                "error": type(error).__name__,
                "elapsed_ms": (time.perf_counter_ns() - started) / 1e6,
            }
