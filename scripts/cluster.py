"""Own exactly one disposable cluster; never merge or switch the user's kubeconfig."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
PINS = json.loads((ROOT / "cluster/pins.json").read_text(encoding="utf-8"))
NAME = PINS["cluster"]
NODE = f"k3d-{NAME}-server-0"
OWNER = "io.manifest-review.owner"
RUNTIME = ROOT / "runtime/cluster"
K3D = ROOT / ".runtime" / ("k3d.exe" if os.name == "nt" else "k3d")


def run(*args, quiet=False):
    env = dict(
        os.environ,
        KUBECONFIG=str(RUNTIME / "kubeconfig.yaml"),
        K3D_IMAGE_TOOLS=PINS["k3d_tools_image"],
    )
    result = subprocess.run(
        [str(arg) for arg in args],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    if not quiet and result.stdout:
        print(result.stdout.strip())
    return result.stdout


def default_hash():
    path = Path.home() / ".kube/config"
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def inspect_owned():
    node = json.loads(run("docker", "inspect", NODE, quiet=True))[0]
    if node["Config"]["Labels"].get(OWNER) != NAME:
        raise SystemExit("Refusing to operate on a node without our ownership label")
    return node


def verify_port_bindings(node):
    """Validate published ports, not image declarations that Docker leaves unbound."""
    expected = {"6443/tcp": [{"HostIp": "127.0.0.1", "HostPort": "16912"}]}
    if node["HostConfig"].get("PublishAllPorts", False):
        raise ValueError("PublishAllPorts must be disabled")

    def published(value):
        if not isinstance(value, dict):
            raise ValueError("Port bindings must be an object")
        # Docker's nat.Port.Proto defaults an omitted protocol to TCP. k3d's
        # hosted Linux configuration retained "6443"; Windows used "6443/tcp".
        # Normalize only this known alias and reject collisions, even if unbound.
        # https://github.com/docker/go-connections/blob/master/nat/nat.go
        if "6443" in value and "6443/tcp" in value:
            raise ValueError("Duplicate TCP API port aliases")
        # Docker can retain exposed image ports as null or empty lists.
        # Neither representation publishes a host socket. Every nonempty binding
        # still has to match the exact one-port loopback-only contract below.
        return {
            "6443/tcp" if key == "6443" else key: bindings
            for key, bindings in value.items()
            if bindings not in (None, [])
        }

    configured = published(node["HostConfig"]["PortBindings"])
    if configured != expected:
        raise ValueError(f"Unexpected configured published ports: {configured!r}")
    if node.get("State", {}).get("Running"):
        active = published(node["NetworkSettings"]["Ports"])
        if active != expected:
            raise ValueError(f"Unexpected active published ports: {active!r}")
    return configured


def start():
    RUNTIME.mkdir(parents=True, exist_ok=True)
    before = default_hash()
    existing = json.loads(run(K3D, "cluster", "list", "-o", "json", quiet=True))
    if any(item["name"] == NAME for item in existing):
        inspect_owned()
        run(K3D, "cluster", "start", NAME, "--wait", "--timeout", "120s")
    else:
        mounts = {
            "state": "/var/lib/rancher/k3s",
            "kubelet": "/var/lib/kubelet",
            "logs": "/var/log",
            "cni": "/var/lib/cni",
        }
        for suffix in mounts:
            volume = f"{NAME}-{suffix}"
            found = run(
                "docker", "volume", "ls", "--format", "{{.Name}}", quiet=True
            ).splitlines()
            if volume not in found:
                run("docker", "volume", "create", "--label", f"{OWNER}={NAME}", volume)
            details = json.loads(
                run("docker", "volume", "inspect", volume, quiet=True)
            )[0]
            if details.get("Labels", {}).get(OWNER) != NAME:
                raise SystemExit(
                    "Refusing an existing volume without our ownership label"
                )
        args = [
            K3D,
            "cluster",
            "create",
            NAME,
            "--servers",
            "1",
            "--agents",
            "0",
            "--no-lb",
            "--image",
            PINS["k3s_image"],
            "--api-port",
            "127.0.0.1:16912",
            "--servers-memory",
            "2304m",
            "--kubeconfig-update-default=false",
            "--kubeconfig-switch-context=false",
            "--runtime-label",
            f"{OWNER}={NAME}@server:0",
            "--wait=false",
            "--timeout",
            "180s",
            "--k3s-arg",
            "--disable=traefik,servicelb,metrics-server,local-storage@server:0",
        ]
        for suffix, destination in mounts.items():
            args.extend(["--volume", f"{NAME}-{suffix}:{destination}@server:0"])
        run(*args)
    inspect_owned()
    # k3d exposes a memory flag but no CPU flag. Cap the identified node immediately
    # after create; this does not claim a CPU cap during its brief bootstrap interval.
    run("docker", "update", "--cpus", "2", NODE)
    config = run(K3D, "kubeconfig", "get", NAME, quiet=True)
    (RUNTIME / "kubeconfig.yaml").write_text(config, encoding="utf-8", newline="\n")
    if os.name != "nt":
        os.chmod(RUNTIME / "kubeconfig.yaml", 0o600)
    if default_hash() != before:
        raise SystemExit("Default kubeconfig changed; inspect before continuing")
    node = inspect_owned()
    try:
        ports = verify_port_bindings(node)
    except (KeyError, ValueError) as error:
        raise SystemExit(f"Port isolation check failed: {error}") from error
    record = {
        "node_id": node["Id"],
        "name": NODE,
        "memory_bytes": node["HostConfig"]["Memory"],
        "nano_cpus": node["HostConfig"]["NanoCpus"],
        "ports": ports,
        "docker_configured_port_bindings": node["HostConfig"]["PortBindings"],
        "docker_active_port_bindings": node["NetworkSettings"].get("Ports"),
        "networks": list(node["NetworkSettings"]["Networks"]),
        "mounts": [
            {"type": x["Type"], "name": x.get("Name"), "destination": x["Destination"]}
            for x in node["Mounts"]
        ],
        "default_kubeconfig_unchanged": True,
        "created_at": node["Created"],
    }
    (RUNTIME / "isolation.json").write_text(
        json.dumps(record, indent=2) + "\n", encoding="utf-8"
    )
    print(
        "Private kubeconfig written; public isolation metadata saved. No credentials printed."
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("start", "stop", "inspect"))
    command = parser.parse_args().command
    if command == "start":
        start()
    elif command == "stop":
        inspect_owned()
        run(K3D, "cluster", "stop", NAME)
    else:
        node = inspect_owned()
        print(
            json.dumps(
                {
                    "name": NODE,
                    "running": node["State"]["Running"],
                    "memory_limit": node["HostConfig"]["Memory"],
                }
            )
        )


if __name__ == "__main__":
    main()
