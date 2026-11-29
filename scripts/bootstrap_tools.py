"""Download the task-local k3d binary and verify the pinned publisher checksum."""

import hashlib
import json
import os
from pathlib import Path
import platform
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
VERSION = "v5.9.0"
BASE = f"https://github.com/k3d-io/k3d/releases/download/{VERSION}/"
CHECKSUMS_SHA256 = "ed820bf83134bb0e5f0980f44c16e643ae956c1aeeb3f17ca120c9cd0a41262b"


def fetch(url):
    request = urllib.request.Request(
        url, headers={"User-Agent": "ManifestReviewLocalLab/1.0"}
    )
    with urllib.request.urlopen(request, timeout=90) as response:
        return response.read()


def main():
    system = platform.system().lower()
    if system not in ("windows", "linux") or platform.machine().lower() not in (
        "amd64",
        "x86_64",
    ):
        raise SystemExit("This pinned bootstrap supports Windows/Linux amd64")
    asset = f"k3d-{system}-amd64" + (".exe" if system == "windows" else "")
    checksums = fetch(BASE + "checksums.txt")
    if hashlib.sha256(checksums).hexdigest() != CHECKSUMS_SHA256:
        raise SystemExit("Publisher checksum file differs from the reviewed release")
    entries = {
        Path(line.split()[1].lstrip("*")).name: line.split()[0]
        for line in checksums.decode().splitlines()
    }
    target = ROOT / ".runtime" / ("k3d.exe" if system == "windows" else "k3d")
    target.parent.mkdir(exist_ok=True)
    raw = target.read_bytes() if target.exists() else fetch(BASE + asset)
    if hashlib.sha256(raw).hexdigest() != entries[asset]:
        raise SystemExit("k3d binary checksum mismatch")
    target.write_bytes(raw)
    if system != "windows":
        os.chmod(target, 0o755)
    print(
        json.dumps(
            {
                "version": VERSION,
                "asset": asset,
                "sha256": entries[asset],
                "path": str(target),
            }
        )
    )


if __name__ == "__main__":
    main()
