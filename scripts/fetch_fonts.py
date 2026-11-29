"""Retain original OFL font bytes and a pinned upstream commit."""

import hashlib
import json
from pathlib import Path
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "delivery/static/fonts"


def fetch(url):
    request = urllib.request.Request(
        url, headers={"User-Agent": "ManifestReviewLocalLab/1.0"}
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


def main():
    revision = json.loads(
        fetch("https://api.github.com/repos/google/fonts/commits/main")
    )["sha"]
    assets = [
        ("unbounded", "Unbounded%5Bwght%5D.ttf", "Unbounded.ttf"),
        ("unbounded", "OFL.txt", "Unbounded-OFL.txt"),
        (
            "atkinsonhyperlegiblenext",
            "AtkinsonHyperlegibleNext%5Bwght%5D.ttf",
            "AtkinsonHyperlegibleNext.ttf",
        ),
        ("atkinsonhyperlegiblenext", "OFL.txt", "AtkinsonHyperlegibleNext-OFL.txt"),
    ]
    DEST.mkdir(parents=True, exist_ok=True)
    records = []
    for family, asset, name in assets:
        url = f"https://raw.githubusercontent.com/google/fonts/{revision}/ofl/{family}/{asset}"
        raw = fetch(url)
        (DEST / name).write_bytes(raw)
        records.append(
            {
                "file": name,
                "url": url,
                "sha256": hashlib.sha256(raw).hexdigest(),
                "bytes": len(raw),
            }
        )
    (DEST / "sources.json").write_text(
        json.dumps(
            {
                "license": "SIL Open Font License 1.1",
                "commit": revision,
                "files": records,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"Retained {len(records)} upstream font/license files at {revision}")


if __name__ == "__main__":
    main()
