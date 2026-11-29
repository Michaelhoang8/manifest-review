"""Compile/import three controlled local images; retain distinct config/manifest digests."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
NODE = "k3d-manifest-review-lab-server-0"
K3D = ROOT / ".runtime" / ("k3d.exe" if os.name == "nt" else "k3d")
RELEASES = {"v1": True, "v2-unready": False, "v2": True}


def run(args, **kwargs):
    return subprocess.run(
        [str(arg) for arg in args],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        **kwargs,
    ).stdout


def main():
    go = os.environ.get("MANIFEST_GO", "go")
    source = (ROOT / "workload/main.go").read_bytes().replace(b"\r\n", b"\n")
    digest = hashlib.sha256(source).hexdigest()
    output = {}
    for release, ready in RELEASES.items():
        directory = ROOT / "build" / release
        directory.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / "workload/Dockerfile", directory / "Dockerfile")
        env = dict(os.environ, CGO_ENABLED="0", GOOS="linux", GOARCH="amd64")
        flags = f"-s -w -buildid= -X main.release={release} -X main.sourceSHA={digest} -X main.ready={str(ready).lower()}"
        run(
            [
                go,
                "build",
                "-trimpath",
                "-ldflags",
                flags,
                "-o",
                directory / "workload",
                ROOT / "workload/main.go",
            ],
            env=env,
        )
        tag = f"manifest-review-workload:{digest[:12]}-{release}"
        run(
            [
                "docker",
                "build",
                "--provenance=false",
                "--label",
                "io.manifest-review.owner=manifest-review-lab",
                "-t",
                tag,
                directory,
            ]
        )
        image = json.loads(run(["docker", "image", "inspect", tag]))[0]
        print(f"Importing {release}: {image['Id']}", flush=True)
        run(
            [
                K3D,
                "image",
                "import",
                tag,
                "-c",
                "manifest-review-lab",
                "--mode",
                "direct",
            ]
        )
        listing = run(["docker", "exec", NODE, "ctr", "-n", "k8s.io", "images", "ls"])
        row = next(
            line.split()
            for line in listing.splitlines()
            if line.startswith("docker.io/library/" + tag + " ")
        )
        manifest = row[2]
        manifest_raw = subprocess.run(
            ["docker", "exec", NODE, "ctr", "-n", "k8s.io", "content", "get", manifest],
            check=True,
            capture_output=True,
        ).stdout
        if "sha256:" + hashlib.sha256(manifest_raw).hexdigest() != manifest:
            raise RuntimeError("Imported manifest bytes do not match their digest")
        manifest_object = json.loads(manifest_raw)
        reference = f"docker.io/library/manifest-review-workload@{manifest}"
        run(
            [
                "docker",
                "exec",
                NODE,
                "ctr",
                "-n",
                "k8s.io",
                "images",
                "tag",
                "--force",
                "docker.io/library/" + tag,
                reference,
            ]
        )
        output[release] = {
            "release": release,
            "ready": ready,
            "source_sha256": digest,
            "binary_sha256": hashlib.sha256(
                (directory / "workload").read_bytes()
            ).hexdigest(),
            "image_tag": tag,
            "docker_image_id": image["Id"],
            "config_digest": manifest_object["config"]["digest"],
            "manifest_digest": manifest,
            "image": reference,
            "go": run([go, "version"]).strip(),
        }
    path = ROOT / "runtime/images.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
