"""Actual HTTP mutations against a temporary controlled adapter, never a live cluster."""

import copy
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from http.server import ThreadingHTTPServer

from delivery.engine import Engine
from delivery.http import Workspace, handler_for
from delivery.store import Store
from portfolio.db import initialize
from test_delivery import FakeKube, IMAGE


class LiveApiContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.workspace = Workspace(evidence=self.root)
        self.workspace.live = True
        self.kube = FakeKube(self.root)
        images = {
            name: dict(IMAGE, release=name) for name in ("v1", "v2", "v2-unready")
        }
        self.workspace.engine = Engine(Store(self.root / "study.db"), self.kube, images)
        legacy = self.root / "legacy.db"
        initialize(legacy)
        self.server = ThreadingHTTPServer(
            ("127.0.0.1", 0), handler_for(self.workspace, legacy)
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        deadline = time.monotonic() + 3
        while self.workspace._threads and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertFalse(self.workspace._threads)
        self.temp.cleanup()

    def post(self, path, value):
        request = Request(
            f"http://127.0.0.1:{self.server.server_port}" + path,
            data=json.dumps(value).encode(),
            headers={
                "Content-Type": "application/json",
                "X-Portfolio-Client": "browser",
            },
        )
        try:
            response = urlopen(request, timeout=3)
        except HTTPError as error:
            with error:
                return error.code, json.load(error)
        with response:
            return response.status, json.load(response)

    def wait(self, identifier):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            current = self.workspace.engine.store.get(identifier)
            if current["status"] in ("succeeded", "cancelled", "rejected", "failed"):
                return current
            time.sleep(0.01)
        self.fail("Temporary observer did not reach a terminal state")

    def test_catalog_input_rejections_and_exact_key_replay(self):
        for value in (
            {"release": [], "request_key": "valid-key"},
            {"release": "v1", "request_key": None},
            {"release": "v1", "request_key": "valid-key", "namespace": "foreign"},
        ):
            self.assertEqual(self.post("/api/delivery/operations", value)[0], 400)
        request = {"release": "v1", "request_key": "http-contract-key"}
        status, result = self.post("/api/delivery/operations", request)
        self.assertEqual(status, 202)
        identifier = result["operation"]["id"]
        self.assertEqual(self.wait(identifier)["status"], "succeeded")
        status, replay = self.post("/api/delivery/operations", request)
        self.assertEqual(status, 200)
        self.assertFalse(replay["created"])
        self.assertEqual(replay["operation"]["id"], identifier)
        self.assertEqual(
            self.post("/api/delivery/operations", dict(request, release="v2"))[0], 409
        )
        self.assertEqual(self.kube.writes, 1)

    def test_revision_checked_cancellation_and_unknown_operation(self):
        operation, _ = self.workspace.engine.submit("v1", "http-cancellation-key")
        route = f"/api/delivery/operations/{operation['id']}/cancel"
        self.assertEqual(self.post(route, {"revision": 9})[0], 409)
        self.assertEqual(self.post(route, {"revision": True})[0], 400)
        self.assertEqual(self.post(route, {"revision": 1})[0], 202)
        self.assertEqual(self.wait(operation["id"])["status"], "cancelled")
        self.assertEqual(self.kube.writes, 0)
        self.assertEqual(self.post(route, {"revision": 1})[0], 409)
        self.assertEqual(
            self.post(
                "/api/delivery/operations/00000000-0000-0000-0000-000000000000/resume",
                {"revision": 1},
            )[0],
            404,
        )


if __name__ == "__main__":
    unittest.main()
