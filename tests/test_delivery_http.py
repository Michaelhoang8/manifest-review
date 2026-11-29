"""Actual loopback HTTP checks over retained study data; no cluster mutations."""

import json
from pathlib import Path
import socket
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from http.server import ThreadingHTTPServer

from delivery.http import Workspace, handler_for
from portfolio.db import initialize


class DeliveryHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.database = Path(cls.temp.name) / "legacy.db"
        initialize(cls.database)
        cls.workspace = Workspace()
        cls.identifier = cls.workspace.operations()[0]["id"]
        cls.server = ThreadingHTTPServer(
            ("127.0.0.1", 0), handler_for(cls.workspace, cls.database)
        )
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        cls.temp.cleanup()

    def request(self, path, raw=None, headers=None):
        request = Request(self.base + path, data=raw, headers=headers or {})
        try:
            response = urlopen(request, timeout=4)
        except HTTPError as response:
            return response.code, dict(response.headers), response.read()
        with response:
            return response.status, dict(response.headers), response.read()

    def test_real_study_summary_and_attachment_parity(self):
        status, _, raw = self.request("/api/delivery/state")
        self.assertEqual(status, 200)
        self.assertFalse(json.loads(raw)["live"])
        status, headers, raw = self.request(
            f"/api/delivery/operations/{self.identifier}/export"
        )
        self.assertEqual(status, 200)
        self.assertIn("attachment", headers["Content-Disposition"])
        self.assertEqual(json.loads(raw), self.workspace.record(self.identifier))

    def test_compact_projection_preserves_exact_event_identity(self):
        status, _, raw = self.request(f"/api/delivery/operations/{self.identifier}")
        self.assertEqual(status, 200)
        projection = json.loads(raw)
        observation = projection["observations"][-1]
        status, _, raw = self.request(
            f"/api/delivery/operations/{self.identifier}/events/{observation['sequence']}"
        )
        self.assertEqual(status, 200)
        event = json.loads(raw)
        self.assertEqual(event["hash"], observation["hash"])
        self.assertEqual(event["payload"]["traffic"], observation["traffic"])

    def test_unknown_id_event_and_static_traversal(self):
        for path in (
            "/api/delivery/operations/00000000-0000-0000-0000-000000000000",
            f"/api/delivery/operations/{self.identifier}/events/999",
            "/studio/../runtime/images.json",
            "/studio/%2e%2e/runtime/images.json",
            "/runtime/cluster/kubeconfig.yaml",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.request(path)[0], 404)

    def test_home_legacy_and_local_font_assets(self):
        for path in (
            "/",
            "/legacy",
            "/studio/style.css",
            "/studio/legacy.css",
            "/studio/fonts/Unbounded.ttf",
            "/studio/fonts/AtkinsonHyperlegibleNext.ttf",
        ):
            self.assertEqual(self.request(path)[0], 200)
        self.assertIn(b"/studio/legacy.css", self.request("/legacy")[2])

    def test_readonly_writes_and_origin_checks(self):
        headers = {"Content-Type": "application/json", "X-Portfolio-Client": "browser"}
        self.assertEqual(
            self.request("/api/delivery/operations", b"{}", headers)[0], 409
        )
        self.assertEqual(
            self.request(
                "/api/delivery/operations",
                b"{}",
                dict(headers, Origin="https://example.com"),
            )[0],
            403,
        )
        self.assertEqual(
            self.request(
                "/api/delivery/operations", b"{}", {"Content-Type": "application/json"}
            )[0],
            403,
        )

    def test_strict_json_and_request_bound(self):
        headers = {"Content-Type": "application/json", "X-Portfolio-Client": "browser"}
        for raw in (
            b'{"release":"v1","release":"v2"}',
            b'{"release":NaN}',
            b"{} {}",
            b"[]",
            b'{"x":"\\ud800"}',
            b" " * 4097,
        ):
            with self.subTest(raw=raw[:50]):
                self.assertEqual(
                    self.request("/api/delivery/operations", raw, headers)[0], 400
                )

    def test_duplicate_content_length_and_external_host(self):
        port = self.server.server_port
        for request in (
            b"POST /api/delivery/operations HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\nX-Portfolio-Client: browser\r\nContent-Length: 2\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{}",
            b"GET / HTTP/1.1\r\nHost: external.example\r\nConnection: close\r\n\r\n",
        ):
            with socket.create_connection(("127.0.0.1", port), timeout=4) as stream:
                stream.sendall(request)
                response = stream.recv(4096)
            self.assertIn(b" 400 ", response.split(b"\r\n", 1)[0])


if __name__ == "__main__":
    unittest.main()
