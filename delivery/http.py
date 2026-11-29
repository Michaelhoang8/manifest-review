"""Loopback study reader plus opt-in, fixed-catalog live operations."""

import argparse
import gzip
import hashlib
import json
import mimetypes
from pathlib import Path
import re
import threading
from http.server import ThreadingHTTPServer

from portfolio.server import handler_for as legacy_handler
from portfolio.json_input import decode, read_exact
from portfolio.db import initialize
from .engine import configured
from .kube import ROOT
from .model import Conflict, Missing
from .store import TERMINAL

STATIC = ROOT / "delivery/static"
UUID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"


def compact(record):
    observations = []
    for event in record["events"]:
        if event["kind"] != "observation":
            continue
        payload = event["payload"]
        snapshot = payload["snapshot"]
        deployment = snapshot["deployment"]
        metadata, status = deployment["metadata"], deployment.get("status", {})
        replicas = [
            {
                "name": rs["metadata"]["name"],
                "uid": rs["metadata"]["uid"],
                "revision": rs["metadata"]
                .get("annotations", {})
                .get("deployment.kubernetes.io/revision"),
                "release": rs["spec"]["template"]["metadata"]["labels"].get(
                    "manifest-review.local/release"
                ),
                "desired": rs["spec"].get("replicas", 0),
                "ready": rs.get("status", {}).get("readyReplicas", 0),
            }
            for rs in snapshot["replica_sets"]
        ]
        pods = []
        for pod in snapshot["pods"]:
            containers = pod.get("status", {}).get("containerStatuses", [])
            pods.append(
                {
                    "name": pod["metadata"]["name"],
                    "uid": pod["metadata"]["uid"],
                    "release": pod["metadata"]["labels"].get(
                        "manifest-review.local/release"
                    ),
                    "owner_uid": next(
                        (
                            ref["uid"]
                            for ref in pod["metadata"].get("ownerReferences", [])
                            if ref.get("controller")
                        ),
                        None,
                    ),
                    "phase": pod.get("status", {}).get("phase", "Unknown"),
                    "terminating": bool(pod["metadata"].get("deletionTimestamp")),
                    "ready": bool(containers)
                    and all(item.get("ready") for item in containers),
                    "restarts": sum(item.get("restartCount", 0) for item in containers),
                    "image_ids": [item.get("imageID") for item in containers],
                }
            )
        observations.append(
            {
                "sequence": event["sequence"],
                "observed_at": event["observed_at"],
                "hash": event["hash"],
                "elapsed_ms": payload["elapsed_ms"],
                "observer_attempt": payload.get("observer_attempt", 1),
                "generation": metadata["generation"],
                "observed_generation": status.get("observedGeneration", 0),
                "revision": metadata.get("annotations", {}).get(
                    "deployment.kubernetes.io/revision"
                ),
                "available": status.get("availableReplicas", 0),
                "ready": status.get("readyReplicas", 0),
                "updated": status.get("updatedReplicas", 0),
                "replicas": status.get("replicas", 0),
                "conditions": status.get("conditions", []),
                "replica_sets": replicas,
                "pods": pods,
                "traffic": payload["traffic"],
            }
        )
    return {
        "operation": record["operation"],
        "chain_head": record["chain_head"],
        "observations": observations,
        "events": [
            {name: event[name] for name in ("sequence", "observed_at", "kind", "hash")}
            | ({"payload": event["payload"]} if event["kind"] != "observation" else {})
            for event in record["events"]
        ],
    }


class Workspace:
    def __init__(
        self,
        live=False,
        database=ROOT / "runtime/qualification.db",
        evidence=ROOT / "evidence",
    ):
        self.live = live
        self.engine = configured(database) if live else None
        self.records = {}
        self.labels = {}
        self._threads = set()
        self._guard = threading.Lock()
        path = Path(evidence) / "qualification.json"
        self.qualification = (
            json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
        )
        if self.qualification:
            for case in self.qualification["cases"]:
                self.labels[case["operation_id"]] = case["case"]
                raw = (Path(evidence) / case["file"]).read_bytes()
                if hashlib.sha256(raw).hexdigest() != case["sha256"]:
                    raise ValueError("Retained qualification archive hash mismatch")
                self.records[case["operation_id"]] = json.loads(gzip.decompress(raw))

    def operations(self):
        return (
            self.engine.store.list()
            if self.live
            else sorted(
                [x["operation"] for x in self.records.values()],
                key=lambda x: x["created_at"],
                reverse=True,
            )
        )

    def record(self, identifier):
        if self.live:
            return self.engine.store.export(identifier)
        if identifier not in self.records:
            raise Missing("Operation not found")
        return self.records[identifier]

    def launch(self, identifier):
        if not self.live:
            raise Conflict("Recorded study mode is read-only")
        with self._guard:
            if identifier in self._threads:
                return
            self._threads.add(identifier)

        def work():
            try:
                self.engine.run(identifier)
            except Exception:
                pass  # Engine records a bounded error type; UI presents resumable state.
            finally:
                with self._guard:
                    self._threads.discard(identifier)

        threading.Thread(target=work, daemon=True, name="manifest-observer").start()


def handler_for(workspace, legacy_database):
    base = legacy_handler(legacy_database)

    class Handler(base):
        def log_message(self, *args):
            pass

        def serve_file(self, path, mime=None, attachment=None):
            raw = path.read_bytes()
            self.send_response(200)
            self.send_header(
                "Content-Type",
                mime
                or mimetypes.guess_type(path.name)[0]
                or "application/octet-stream",
            )
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self'; font-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'",
            )
            self.send_header("Cache-Control", "no-store")
            if attachment:
                self.send_header(
                    "Content-Disposition", f'attachment; filename="{attachment}"'
                )
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(raw)

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            try:
                if path == "/":
                    return self.serve_file(
                        STATIC / "index.html", "text/html; charset=utf-8"
                    )
                if path in ("/legacy", "/legacy/"):
                    self.path = "/"
                    return super().do_GET()
                if path.startswith("/studio/"):
                    relative = path.removeprefix("/studio/")
                    allowed = {
                        "app.js",
                        "style.css",
                        "legacy.css",
                        "fonts/Unbounded.ttf",
                        "fonts/AtkinsonHyperlegibleNext.ttf",
                    }
                    if relative not in allowed:
                        raise Missing("Asset not found")
                    return self.serve_file(STATIC / relative)
                if path == "/api/delivery/state":
                    return self.reply(
                        200,
                        {
                            "live": workspace.live,
                            "context": "k3d-manifest-review-lab",
                            "namespace": "manifest-review-study",
                            "operations": workspace.operations(),
                            "labels": workspace.labels,
                            "qualification": (
                                {
                                    "executed_utc": workspace.qualification[
                                        "executed_utc"
                                    ],
                                    "server_version": workspace.qualification[
                                        "server_version"
                                    ],
                                }
                                if workspace.qualification
                                else None
                            ),
                        },
                    )
                match = re.fullmatch(
                    rf"/api/delivery/operations/({UUID})(?:/(export|events/[0-9]{{1,3}}))?",
                    path,
                )
                if match:
                    record = workspace.record(match[1])
                    action = match[2]
                    if action == "export":
                        raw = (
                            json.dumps(record, ensure_ascii=False, indent=2) + "\n"
                        ).encode("utf-8")
                        self.send_response(200)
                        self.send_header(
                            "Content-Type", "application/json; charset=utf-8"
                        )
                        self.send_header("Content-Length", str(len(raw)))
                        self.send_header(
                            "Content-Disposition",
                            f'attachment; filename="manifest-review-{match[1]}.json"',
                        )
                        self.send_header("X-Content-Type-Options", "nosniff")
                        self.send_header("Cache-Control", "no-store")
                        self.end_headers()
                        if self.command != "HEAD":
                            self.wfile.write(raw)
                        return
                    if action:
                        sequence = int(action.split("/")[1])
                        event = next(
                            (
                                value
                                for value in record["events"]
                                if value["sequence"] == sequence
                            ),
                            None,
                        )
                        if event is None:
                            raise Missing("Event not found")
                        return self.reply(200, event)
                    return self.reply(200, compact(record))
                if path.startswith("/api/delivery"):
                    raise Missing("Route not found")
                return super().do_GET()
            except Missing as error:
                self.reply(404, {"error": str(error)})
            except Conflict as error:
                self.reply(409, {"error": str(error)})
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True

        def do_POST(self):
            if not self.path.startswith("/api/delivery/"):
                return super().do_POST()
            try:
                origins = self.headers.get_all("Origin", [])
                allowed_origins = {
                    f"http://127.0.0.1:{self.server.server_port}",
                    f"http://localhost:{self.server.server_port}",
                }
                if origins and (len(origins) != 1 or origins[0] not in allowed_origins):
                    self.reply(
                        403, {"error": "Origin must match this loopback workspace"}
                    )
                    return
                if (
                    self.headers.get("X-Portfolio-Client") != "browser"
                    or self.headers.get_content_type() != "application/json"
                ):
                    self.reply(
                        403, {"error": "JSON requires X-Portfolio-Client: browser"}
                    )
                    return
                if (
                    self.headers.get("Transfer-Encoding")
                    or len(self.headers.get_all("Content-Length", [])) != 1
                ):
                    raise ValueError("One Content-Length is required")
                length = self.headers["Content-Length"]
                if (
                    not re.fullmatch(r"[0-9]{1,5}", length)
                    or not 0 < int(length) <= 4096
                ):
                    raise ValueError("Request must contain 1–4096 bytes")
                value = decode(read_exact(self.rfile, int(length), self.connection, 5))
                if not isinstance(value, dict):
                    raise ValueError("Expected a JSON object")
                if not workspace.live:
                    raise Conflict(
                        "Recorded study mode is read-only; launch with --live for the dedicated cluster"
                    )
                if self.path == "/api/delivery/operations":
                    if set(value) != {"release", "request_key"}:
                        raise ValueError("Only release and request_key are accepted")
                    operation, created = workspace.engine.submit(
                        value["release"], value["request_key"]
                    )
                    workspace.launch(operation["id"])
                    return self.reply(
                        202 if created else 200,
                        {"operation": operation, "created": created},
                    )
                match = re.fullmatch(
                    rf"/api/delivery/operations/({UUID})/(resume|cancel)", self.path
                )
                if not match:
                    raise Missing("Route not found")
                if set(value) != {"revision"} or type(value["revision"]) is not int:
                    raise ValueError("Provide the current integer revision")
                operation = workspace.engine.store.get(match[1])
                if (
                    value["revision"] != operation["revision"]
                    or operation["status"] in TERMINAL
                ):
                    raise Conflict("Operation changed or is terminal")
                if match[2] == "cancel":
                    workspace.engine.store.cancel(match[1], value["revision"])
                workspace.launch(match[1])
                self.reply(202, {"accepted": True})
            except Missing as error:
                self.reply(404, {"error": str(error)})
            except Conflict as error:
                self.reply(409, {"error": str(error)})
            except (ValueError, UnicodeError) as error:
                self.reply(400, {"error": str(error)})
            except TimeoutError:
                self.reply(408, {"error": "Request timed out"})
            except Exception:
                self.reply(
                    503,
                    {
                        "error": "Dedicated cluster unavailable; inspect the retained operation state"
                    },
                )

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8912)
    parser.add_argument(
        "--live",
        action="store_true",
        help="Enable writes to the dedicated loopback cluster",
    )
    parser.add_argument("--database", default=str(ROOT / "runtime/qualification.db"))
    args = parser.parse_args()
    legacy = ROOT / "runtime/legacy.db"
    initialize(legacy)
    workspace = Workspace(args.live, args.database)
    server = ThreadingHTTPServer(
        ("127.0.0.1", args.port), handler_for(workspace, legacy)
    )
    print(
        f"Manifest Review: http://127.0.0.1:{args.port} ({'live dedicated cluster' if args.live else 'recorded study'})",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
