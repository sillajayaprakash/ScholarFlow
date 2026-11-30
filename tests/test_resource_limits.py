"""Stage 7.4 S1 socket timeout tests.

Uses an isolated temporary SQLite database. No production database, network,
Gemini, or arXiv calls are made.
"""

import http.client
import json
import os
import shutil
import socket
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from types import SimpleNamespace

_TEMP_DIR = tempfile.mkdtemp(prefix="scholarflow_resourcelimits_")
os.environ["DATABASE_PATH"] = os.path.join(_TEMP_DIR, "resourcelimits.db")
os.environ["SCHOLARFLOW_STATE_PATH"] = os.path.join(_TEMP_DIR, "stop.flag")
os.environ["SCHOLARFLOW_AUTH_MODE"] = "development"
os.environ.pop("SCHOLARFLOW_API_KEY", None)
os.environ.pop("SCHOLARFLOW_HOST", None)
os.environ.pop("SCHOLARFLOW_PORT", None)

import server as sf  # noqa: E402
import db.repository as repo  # noqa: E402

_ORIG_DISCOVERY = sf.GLOBAL_ORCHESTRATOR.run_discovery_workflow
_ORIG_LIMITER = sf.GLOBAL_RATE_LIMITER


def _fake_metrics():
    return SimpleNamespace(
        status=SimpleNamespace(value="COMPLETED"),
        papers_fetched=0,
        papers_saved=0,
        duplicates_skipped=0,
        uncertain_flagged=0,
        errors_encountered=[],
        analyses_completed=0,
    )


class SocketTimeoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sf.initialize_database()
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), sf.ScholarFlowRequestHandler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=5)
        shutil.rmtree(_TEMP_DIR, ignore_errors=True)

    def setUp(self):
        sf.GLOBAL_ORCHESTRATOR.run_discovery_workflow = lambda **kwargs: _fake_metrics()
        sf.GLOBAL_RATE_LIMITER = sf.RateLimiter(10 ** 9, 60.0)

    def tearDown(self):
        sf.GLOBAL_ORCHESTRATOR.run_discovery_workflow = _ORIG_DISCOVERY
        sf.GLOBAL_RATE_LIMITER = _ORIG_LIMITER
        sf.SOCKET_TIMEOUT_SECONDS = 30

    def test_default_timeout_constant(self):
        self.assertEqual(sf.SOCKET_TIMEOUT_SECONDS, 30)

    def test_normal_request_still_works(self):
        conn = http_client(self.port)
        status = conn.request("GET", "/api/stats")
        self.assertEqual(status, 200)
        conn.close()

    def test_accepted_socket_receives_timeout(self):
        sf.SOCKET_TIMEOUT_SECONDS = 0.3
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        try:
            # Send an incomplete request line/headers and never finish.
            sock.sendall(f"GET /api/stats HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\n".encode())
            sock.settimeout(5)
            data = sock.recv(1024)
            # Server should close the connection after the socket timeout.
            self.assertEqual(data, b"")
        finally:
            sock.close()

    def test_disconnect_does_not_crash_server(self):
        sf.SOCKET_TIMEOUT_SECONDS = 0.3
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        sock.sendall(b"GET /api/stats HTTP/1.1\r\n")
        sock.close()
        # Server remains healthy afterwards.
        conn = http_client(self.port)
        self.assertEqual(conn.request("GET", "/api/stats"), 200)
        conn.close()

    def test_workflow_timeout_not_altered(self):
        # Socket timeout is independent of workflow execution; a normal
        # workflow request still completes.
        conn = http_client(self.port)
        status = conn.request("POST", "/api/workflows/discovery", body={})
        self.assertEqual(status, 200)
        conn.close()


class ConcurrencyTests(unittest.TestCase):
    def setUp(self):
        self._orig_max = sf.MAX_CONCURRENT_HANDLERS
        sf.MAX_CONCURRENT_HANDLERS = 2
        sf.GLOBAL_ORCHESTRATOR.run_discovery_workflow = lambda **kwargs: _fake_metrics()
        sf.GLOBAL_RATE_LIMITER = sf.RateLimiter(10 ** 9, 60.0)
        self.httpd = sf.BoundedThreadingHTTPServer(
            ("127.0.0.1", 0), sf.ScholarFlowRequestHandler
        )
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)
        sf.MAX_CONCURRENT_HANDLERS = self._orig_max
        sf.GLOBAL_ORCHESTRATOR.run_discovery_workflow = _ORIG_DISCOVERY
        sf.GLOBAL_RATE_LIMITER = _ORIG_LIMITER

    def test_limit_constant(self):
        self.assertEqual(self._orig_max, 32)

    def test_normal_request_works(self):
        conn = http_client(self.port)
        self.assertEqual(conn.request("GET", "/api/stats"), 200)
        conn.close()

    def test_overloaded_503_includes_security_headers_and_request_id(self):
        # Saturate both handler slots so the next connection is rejected at
        # process_request time, before any handler (and hence any DB access) runs.
        self.assertTrue(self.httpd._handler_slots.acquire(timeout=1))
        self.assertTrue(self.httpd._handler_slots.acquire(timeout=1))
        try:
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
            try:
                conn.request(
                    "GET", "/api/stats", headers={"Host": f"127.0.0.1:{self.port}"}
                )
                response = conn.getresponse()
                body = response.read()
                headers = {k.lower(): v for k, v in response.getheaders()}
            finally:
                conn.close()
        finally:
            self.httpd._handler_slots.release()
            self.httpd._handler_slots.release()

        self.assertEqual(response.status, 503)
        self.assertEqual(headers.get("connection"), "close")
        self.assertEqual(headers.get("retry-after"), "1")
        for name in (
            "content-security-policy",
            "x-content-type-options",
            "x-frame-options",
            "referrer-policy",
            "permissions-policy",
        ):
            self.assertIn(name, headers, f"missing {name} on 503 response")
        self.assertRegex(headers.get("x-request-id", ""), r"^[0-9a-f]{16}$")
        payload = json.loads(body)
        self.assertEqual(payload["code"], "server_busy")
        self.assertEqual(payload["error"], "Server busy. Please retry.")

    def test_excess_rejected_and_capacity_recovers(self):
        # Saturate both slots manually to simulate active handlers.
        self.assertTrue(self.httpd._handler_slots.acquire(timeout=1))
        self.assertTrue(self.httpd._handler_slots.acquire(timeout=1))
        # Excess connection is rejected predictably with 503 (no extra thread).
        conn = http_client(self.port)
        self.assertEqual(conn.request("GET", "/api/stats"), 503)
        conn.close()
        # Freeing a slot restores capacity for a normal request.
        self.httpd._handler_slots.release()
        conn = http_client(self.port)
        self.assertEqual(conn.request("GET", "/api/stats"), 200)
        conn.close()

    def test_socket_timeout_still_configured(self):
        self.assertEqual(sf.SOCKET_TIMEOUT_SECONDS, 30)


class _FakeReq:
    def __init__(self):
        self.recv_calls = 0
        self.sent = []
        self.closed = False

    def settimeout(self, _t):
        pass

    def recv(self, _n):
        self.recv_calls += 1
        return b"x" * 1024

    def sendall(self, data):
        self.sent.append(data)

    def close(self):
        self.closed = True


class DrainTests(unittest.TestCase):
    def setUp(self):
        self._orig_bytes = sf.MAX_DRAIN_BYTES
        self._orig_deadline = sf.DRAIN_DEADLINE_SECONDS

    def tearDown(self):
        sf.MAX_DRAIN_BYTES = self._orig_bytes
        sf.DRAIN_DEADLINE_SECONDS = self._orig_deadline

    def test_stops_at_byte_limit(self):
        sf.MAX_DRAIN_BYTES = 4096
        sf.DRAIN_DEADLINE_SECONDS = 10
        drained = sf.BoundedThreadingHTTPServer._drain_inbound(_FakeReq())
        self.assertEqual(drained, 4096)

    def test_stops_at_deadline_without_reset(self):
        # Zero deadline: drain must not read at all (absolute deadline).
        sf.DRAIN_DEADLINE_SECONDS = 0
        fake = _FakeReq()
        drained = sf.BoundedThreadingHTTPServer._drain_inbound(fake)
        self.assertEqual(drained, 0)
        self.assertEqual(fake.recv_calls, 0)

    def test_continuous_client_does_not_hang_server(self):
        sf.MAX_CONCURRENT_HANDLERS = 1
        sf.DRAIN_DEADLINE_SECONDS = 0.2
        sf.GLOBAL_ORCHESTRATOR.run_discovery_workflow = lambda **kwargs: _fake_metrics()
        sf.GLOBAL_RATE_LIMITER = sf.RateLimiter(10 ** 9, 60.0)
        httpd = sf.BoundedThreadingHTTPServer(("127.0.0.1", 0), sf.ScholarFlowRequestHandler)
        port = httpd.server_address[1]
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            self.assertTrue(httpd._handler_slots.acquire(timeout=1))
            stop = threading.Event()

            def spam():
                s = socket.create_connection(("127.0.0.1", port), timeout=5)
                try:
                    while not stop.is_set():
                        s.sendall(b"x" * 4096)
                except OSError:
                    pass
                finally:
                    s.close()

            spammer = threading.Thread(target=spam, daemon=True)
            spammer.start()
            conn = http_client(port)
            self.assertEqual(conn.request("GET", "/api/stats"), 503)
            conn.close()
            stop.set()
            httpd._handler_slots.release()
            conn = http_client(port)
            self.assertEqual(conn.request("GET", "/api/stats"), 200)
            conn.close()
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=5)
            sf.MAX_CONCURRENT_HANDLERS = 32
            sf.GLOBAL_ORCHESTRATOR.run_discovery_workflow = _ORIG_DISCOVERY
            sf.GLOBAL_RATE_LIMITER = _ORIG_LIMITER


class FramingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sf.GLOBAL_ORCHESTRATOR.run_discovery_workflow = lambda **kwargs: _fake_metrics()
        sf.GLOBAL_RATE_LIMITER = sf.RateLimiter(10 ** 9, 60.0)
        cls.httpd = sf.BoundedThreadingHTTPServer(
            ("127.0.0.1", 0), sf.ScholarFlowRequestHandler
        )
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=5)
        sf.GLOBAL_ORCHESTRATOR.run_discovery_workflow = _ORIG_DISCOVERY
        sf.GLOBAL_RATE_LIMITER = _ORIG_LIMITER

    def _raw(self, data):
        s = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        try:
            s.sendall(data)
            s.settimeout(5)
            resp = b""
            while b"\r\n\r\n" not in resp:
                chunk = s.recv(4096)
                if not chunk:
                    break
                resp += chunk
            return int(resp.split(b" ")[1])
        finally:
            s.close()

    def _post(self, headers, body=b"{}"):
        head = (
            f"POST /api/workflows/discovery HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{self.port}\r\n{headers}\r\n"
        ).encode()
        return self._raw(head + body)

    def test_transfer_encoding_chunked_rejected(self):
        self.assertEqual(
            self._post("Transfer-Encoding: chunked\r\n", b"0\r\n\r\n"), 400
        )

    def test_any_transfer_encoding_rejected(self):
        self.assertEqual(self._post("Transfer-Encoding: gzip\r\n"), 400)

    def test_duplicate_content_length_rejected(self):
        self.assertEqual(
            self._post("Content-Length: 2\r\nContent-Length: 2\r\n"), 400
        )

    def test_malformed_content_length_rejected(self):
        self.assertEqual(self._post("Content-Length: abc\r\n"), 400)

    def test_negative_content_length_rejected(self):
        self.assertEqual(self._post("Content-Length: -1\r\n"), 400)

    def test_content_length_over_limit(self):
        self.assertEqual(self._post("Content-Length: 65537\r\n"), 413)

    def test_valid_post_still_works(self):
        body = b'{"topic":"x"}'
        self.assertEqual(
            self._post(
                f"Content-Length: {len(body)}\r\nContent-Type: application/json\r\n",
                body,
            ),
            200,
        )

    def test_framing_rejected_before_workflow(self):
        called = {"n": 0}
        sf.GLOBAL_ORCHESTRATOR.run_discovery_workflow = lambda **kwargs: called.__setitem__(
            "n", called["n"] + 1
        ) or _fake_metrics()
        try:
            self.assertEqual(
                self._post("Transfer-Encoding: chunked\r\n", b"0\r\n\r\n"), 400
            )
            self.assertEqual(called["n"], 0)
        finally:
            sf.GLOBAL_ORCHESTRATOR.run_discovery_workflow = lambda **kwargs: _fake_metrics()

    def test_framing_rejection_skips_rate_limit(self):
        sf.GLOBAL_RATE_LIMITER = sf.RateLimiter(1, 60.0)
        try:
            self.assertEqual(
                self._post("Transfer-Encoding: chunked\r\n", b"0\r\n\r\n"), 400
            )
            # First real workflow request must still be allowed (not 429).
            body = b'{"topic":"x"}'
            self.assertEqual(
                self._post(
                    f"Content-Length: {len(body)}\r\nContent-Type: application/json\r\n",
                    body,
                ),
                200,
            )
        finally:
            sf.GLOBAL_RATE_LIMITER = sf.RateLimiter(10 ** 9, 60.0)

    def test_server_usable_after_rejection(self):
        self.assertEqual(
            self._post("Transfer-Encoding: chunked\r\n", b"0\r\n\r\n"), 400
        )
        conn = http_client(self.port)
        self.assertEqual(conn.request("GET", "/api/stats"), 200)
        conn.close()


class ResultCapsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = os.path.join(_TEMP_DIR, "caps.db")
        cls._orig_db = os.environ.get("DATABASE_PATH")
        os.environ["DATABASE_PATH"] = cls.db
        sf.initialize_database()
        for i in range(205):
            pid = repo.insert_paper(
                title=f"Paper {i}",
                authors="A",
                abstract="abs",
                arxiv_id=f"cap-{i}",
                db_path=cls.db,
            )
            repo.create_reading_plan(
                paper_id=pid,
                scheduled_date=f"2026-01-{(i % 28) + 1:02d}",
                db_path=cls.db,
            )
        cls.httpd = sf.BoundedThreadingHTTPServer(
            ("127.0.0.1", 0), sf.ScholarFlowRequestHandler
        )
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=5)
        if cls._orig_db is None:
            os.environ.pop("DATABASE_PATH", None)
        else:
            os.environ["DATABASE_PATH"] = cls._orig_db

    def test_repository_cap_and_order(self):
        plans = repo.list_reading_plans(limit=500, db_path=self.db)
        self.assertEqual(len(plans), 200)
        dates = [p["scheduled_date"] for p in plans]
        self.assertEqual(dates, sorted(dates))

    def test_invalid_limits_clamped(self):
        for bad in ("abc", 0, -5, 10 ** 9):
            self.assertEqual(
                len(repo.list_reading_plans(limit=bad, db_path=self.db)), 200
            )

    def test_endpoint_returns_capped_array(self):
        import http.client
        import json as _json

        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("GET", "/api/reading-plans")
        resp = c.getresponse()
        data = _json.loads(resp.read())
        c.close()
        self.assertEqual(resp.status, 200)
        self.assertIsInstance(data, list)
        self.assertLessEqual(len(data), 200)
        self.assertIn("plan_id", data[0])

    def test_papers_cap_unchanged(self):
        papers = repo.list_papers(limit=100, db_path=self.db)
        self.assertEqual(len(papers), 100)


class _Conn:
    def __init__(self, port):
        self._conn = __import__("http.client", fromlist=["HTTPConnection"]).HTTPConnection(
            "127.0.0.1", port, timeout=10
        )

    def request(self, method, path, body=None):
        import json as _json

        headers = {}
        payload = body
        if isinstance(body, dict):
            payload = _json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        self._conn.request(method, path, body=payload, headers=headers)
        return self._conn.getresponse().status

    def close(self):
        self._conn.close()


def http_client(port):
    return _Conn(port)


if __name__ == "__main__":
    unittest.main()