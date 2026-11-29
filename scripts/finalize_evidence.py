"""Bind actual screenshot bytes and the reviewable repository file inventory."""

import hashlib
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
CAPTURES = {
    "rollout-failure.jpg": "Actual retained readiness-failure operation: controller deadline, revision lanes, owned Pod states and sampled v1 responses.",
    "pod-identity.jpg": "Actual Pod identity inspector with runtime image digest and ownership information.",
    "source-observation.jpg": "Actual source JSON for a selected hash-chained observation.",
    "recovery.jpg": "Actual healthy v2 recovery operation.",
    "rollback.jpg": "Actual restoration of the v1 template and controller revision.",
    "qualification.jpg": "Actual retained five-scenario qualification history.",
    "deploy-controls.jpg": "Live fixed-catalog release controls targeting only the dedicated local namespace.",
    "browser-deployment.jpg": "Actual v1 release submitted through the browser: generation 22 completed with 11 retained observations; its saved export independently matches SQLite.",
    "mobile.jpg": "Actual narrow viewport of the rollout workbench.",
    "legacy.jpg": "Actual preserved static Linux Deployment review with dark styling and local fonts.",
    "cancelled-observation.jpg": "Actual local observation cancellation; Kubernetes reconciliation is a separate state.",
}


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def main():
    from PIL import Image

    directory = ROOT / "docs/screenshots"
    captures = []
    if directory.exists():
        for file in sorted(directory.glob("*.jpg")):
            if file.name not in CAPTURES:
                raise ValueError(
                    f"Add an observed workflow description for {file.name}"
                )
            with Image.open(file) as image:
                width, height = image.size
                if image.format != "JPEG":
                    raise ValueError(f"Capture bytes are not JPEG: {file.name}")
            captures.append(
                {
                    "file": file.name,
                    "description": CAPTURES[file.name],
                    "width": width,
                    "height": height,
                    "bytes": file.stat().st_size,
                    "sha256": sha(file.read_bytes()),
                }
            )
        (directory / "manifest.json").write_text(
            json.dumps(
                {
                    "capture_method": "Actual running application, parent CUA review; dimensions below are decoded image dimensions, not assumed requested viewports",
                    "screenshots": captures,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    broken = []
    for file in [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]:
        for target in re.findall(r"\]\(([^)]+)\)", file.read_text(encoding="utf-8")):
            if "://" in target or target.startswith("#"):
                continue
            local = target.split("#", 1)[0]
            if not (file.parent / local).exists():
                broken.append(f"{file.relative_to(ROOT)} -> {target}")
    if broken:
        raise ValueError("Broken local documentation links: " + repr(broken))
    names = (
        subprocess.check_output(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
            cwd=ROOT,
        )
        .decode("utf-8")
        .split("\0")
    )
    entries = []
    for name in sorted(set(names)):
        if not name or name == "evidence/file-inventory.json":
            continue
        path = ROOT / name
        if not path.is_file():
            continue
        raw = path.read_bytes()
        binary = path.suffix.lower() in {
            ".png",
            ".jpg",
            ".webm",
            ".mp4",
            ".gz",
            ".ttf",
        } or name.endswith("OFL.txt") or name.startswith("evidence/ci/")
        canonical = raw if binary else raw.replace(b"\r\n", b"\n")
        entries.append(
            {
                "file": name,
                "bytes": len(canonical),
                "sha256": sha(canonical),
                "encoding": (
                    "exact bytes" if binary else "UTF-8 text with LF line endings"
                ),
            }
        )
    (ROOT / "evidence/file-inventory.json").write_text(
        json.dumps(
            {
                "schema": "manifest-review-inventory/v1",
                "excludes": [
                    "this inventory",
                    "ignored runtime credentials/databases/tools/builds",
                ],
                "files": entries,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(
        f"Verified {len(captures)} actual screenshots, {len(entries)} file entries, and all local documentation links"
    )


if __name__ == "__main__":
    main()
