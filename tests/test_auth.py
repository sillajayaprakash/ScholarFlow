"""Stage 5 authentication tests.

Uses isolated temporary environment variables and module-level attribute
overrides to control auth mode without restarting the server process.
No production configuration, real credentials, or external services are
touched.
"""

import http.client
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest import mock

_TEMP_DIR = tempfile.mkdtemp(prefix="scholarflow_auth_")
os.environ["DATABASE_PATH"] = os.path.join(_TEMP_DIR, "auth.db")
os.environ["SCHOLARFLOW_STATE_PATH"] = os.path.join(_TEMP_DIR, "stop.flag")
os.environ.pop("SCHOLARFLOW_HOST", None)
os.environ.pop("SCHOLARFLOW_PORT", None)

# Ensure auth env vars are cleared before importing server so module-level
# reads start from a clean state.
os.environ.pop("SCHOLARFLOW_AUTH_MODE", None)
os.environ.pop("SCHOLARFLOW_API_KEY", None)

import server as sf  # noqa: E402

TEST_API_KEY = "test-key-12345"


def _enable_required_auth():
    """Set the server module into required auth mode with the test key."""
    sf.AUTH_MODE = "required"
    sf.API_KEY = TEST_API_KEY
    sf.AUTH_ENABLED = True


def _disable_auth():
    """Set the server module into development (auth bypassed) mode."""
    sf.AUTH_MODE = "development"
    sf.API_KEY = None
    sf.AUTH_ENABLED = False


class AuthHelperTests(unittest.TestCase):
    """Test authentication configuration helpers."""

    def test_is_loopback(self):
        self.assertTrue(sf._is_loopback("127.0.0.1"))
        self.assertTrue(sf._is_loopback("localhost"))
        self.assertTrue(sf._is_loopback("::1"))
        self.assertFalse(sf._is_loopback("0.0.0.0"))
        self.assertFalse(sf._is_loopback("192.168.1.1"))
        self.assertFalse(sf._is_loopback("::ffff:192.168.1.1"))

    def test_read_auth_config_normalizes_values(self):
        with mock.patch.dict(
            os.environ,
            {
                "SCHOLARFLOW_AUTH_MODE": " REQUIRED ",
                "SCHOLARFLOW_API_KEY": "   ",
            },
        ):
            mode, key = sf._read_auth_config()
        self.assertEqual(mode, "required")
        self.assertIsNone(key)

    def test_read_auth_config_allows_development_without_key(self):
        with mock.patch.dict(
            os.environ,
            {"SCHOLARFLOW_AUTH_MODE": "development", "SCHOLARFLOW_API_KEY": ""},
        ):
            mode, key = sf._read_auth_config()
        self.assertEqual(mode, "development")
        self.assertIsNone(key)


class AuthServerTests(unittest.TestCase):
    """Test auth enforcement via a running test server."""

    @classmethod
    def setUpClass(cls):
        _disable_auth()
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
        if sf.GLOBAL_SAFETY_CONTROLLER.is_stopped():
            sf.GLOBAL_SAFETY_CONTROLLER.reset_stop(authorized=True)
        _disable_auth()

    def tearDown(self):
        # Never leak required-mode state into other test modules.
        _disable_auth()

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        request_headers = dict(headers or {})
        payload = body
        if isinstance(body, (dict, list)):
            payload = json.dumps(body).encode("utf-8")
            request_headers.setdefault("Content-Type", "application/json")
        elif isinstance(body, str):
            payload = body.encode("utf-8")
        conn.request(method, path, body=payload, headers=request_headers)
        response = conn.getresponse()
        raw = response.read().decode("utf-8")
        response_headers = dict(response.getheaders())
        status = response.status
        conn.close()
        return status, response_headers, raw

    # ------------------------------------------------------------------
    # 1. Development mode on loopback permits API requests.
    # ------------------------------------------------------------------
    def test_development_loopback_permits_api(self):
        _disable_auth()
        status, _headers, raw = self.request("GET", "/api/stats")
        self.assertEqual(status, 200)
        json.loads(raw)

    # ------------------------------------------------------------------
    # 4. Required mode accepts valid Bearer key.
    # 5. Required mode rejects missing authorization header.
    # 6. Required mode rejects invalid key.
    # 7. Required mode rejects malformed Authorization headers.
    # 8. 401 response follows existing JSON error format.
    # 11. API authentication centrally enforced (GET + POST).
    # 12. Secrets do not appear in responses.
    # ------------------------------------------------------------------
    def test_required_mode_flow(self):
        _enable_required_auth()

        # Missing authorization header -> 401
        status, _headers, raw = self.request("GET", "/api/stats")
        self.assertEqual(status, 401)
        payload = json.loads(raw)
        self.assertEqual(payload["code"], "unauthorized")
        self.assertIn("error", payload)
        self.assertNotIn(TEST_API_KEY, raw)
        self.assertNotIn("API_KEY", raw)

        # Invalid key -> 401
        status, _headers, raw = self.request(
            "GET", "/api/stats", headers={"Authorization": "Bearer wrong-key"}
        )
        self.assertEqual(status, 401)
        payload = json.loads(raw)
        self.assertEqual(payload["code"], "unauthorized")
        self.assertNotIn(TEST_API_KEY, raw)

        # Malformed: no Bearer prefix -> 401
        status, _headers, raw = self.request(
            "GET", "/api/stats", headers={"Authorization": "Basic abc123"}
        )
        self.assertEqual(status, 401)

        # Malformed: Bearer with no token -> 401
        status, _headers, raw = self.request(
            "GET", "/api/stats", headers={"Authorization": "Bearer "}
        )
        self.assertEqual(status, 401)

        # Malformed: just "Bearer" no space -> 401
        status, _headers, raw = self.request(
            "GET", "/api/stats", headers={"Authorization": "Bearer"}
        )
        self.assertEqual(status, 401)

        # Valid key -> 200
        status, _headers, raw = self.request(
            "GET", "/api/stats", headers={"Authorization": "Bearer " + TEST_API_KEY}
        )
        self.assertEqual(status, 200)
        payload = json.loads(raw)
        self.assertIn("total_papers", payload)

        # Central enforcement: POST endpoint also requires auth
        status, _headers, raw = self.request(
            "POST", "/api/workflows/brief", body={}
        )
        self.assertEqual(status, 401)
        payload = json.loads(raw)
        self.assertEqual(payload["code"], "unauthorized")

        # Central enforcement: POST with an invalid key is rejected
        status, _headers, raw = self.request(
            "POST",
            "/api/workflows/brief",
            body={},
            headers={"Authorization": "Bearer wrong-key"},
        )
        self.assertEqual(status, 401)
        self.assertEqual(json.loads(raw)["code"], "unauthorized")

        # Central enforcement: POST with valid key works
        status, _headers, raw = self.request(
            "POST",
            "/api/workflows/brief",
            body={},
            headers={"Authorization": "Bearer " + TEST_API_KEY},
        )
        self.assertEqual(status, 200)

    def test_health_remains_unauthenticated(self):
        """9. /health remains accessible without authentication."""
        _enable_required_auth()
        status, _headers, raw = self.request("GET", "/health")
        self.assertEqual(status, 200)
        payload = json.loads(raw)
        self.assertEqual(payload, {"status": "ok", "service": "ScholarFlow"})

    def test_static_route_remains_unauthenticated(self):
        """10. Static UI routes remain accessible without authentication."""
        _enable_required_auth()
        status, _headers, _raw = self.request("GET", "/dashboard.html")
        # Redirect to /dashboard.html or static file served
        self.assertIn(status, (200, 302))


class AuthStartupTests(unittest.TestCase):
    """Test auth startup validation without binding sockets."""

    def tearDown(self):
        _disable_auth()

    def test_required_refuses_missing_key(self):
        """3. Required mode refuses startup with missing API key."""
        with mock.patch.dict(os.environ, {"SCHOLARFLOW_AUTH_MODE": "required"}):
            sf.AUTH_MODE = "required"
            sf.API_KEY = None
            sf.AUTH_ENABLED = False
            with mock.patch.object(sys, "exit") as mock_exit:
                with mock.patch.object(sf, "ThreadingHTTPServer"):
                    sf.run_server(port=0, host="127.0.0.1")
                mock_exit.assert_called_once()

    def test_development_refuses_non_loopback(self):
        """2. Development mode refuses non-loopback server binding."""
        with mock.patch.dict(os.environ, {"SCHOLARFLOW_AUTH_MODE": "development"}):
            sf.AUTH_MODE = "development"
            sf.API_KEY = None
            sf.AUTH_ENABLED = False
            with mock.patch.object(sys, "exit") as mock_exit:
                with mock.patch.object(sf, "ThreadingHTTPServer"):
                    sf.run_server(port=0, host="0.0.0.0")
                mock_exit.assert_called_once()

    def test_default_refuses_non_loopback(self):
        """Unspecified mode refuses non-loopback binding."""
        sf.AUTH_MODE = None
        sf.API_KEY = None
        sf.AUTH_ENABLED = False
        with mock.patch.object(sys, "exit") as mock_exit:
            with mock.patch.object(sf, "ThreadingHTTPServer"):
                sf.run_server(port=0, host="192.168.1.1")
            mock_exit.assert_called_once()

    def test_unknown_mode_refused_at_startup(self):
        """An unrecognized mode must never fail open as development."""
        sf.AUTH_MODE = "production"
        sf.API_KEY = None
        sf.AUTH_ENABLED = False
        with mock.patch.object(sys, "exit") as mock_exit:
            with mock.patch.object(sf, "ThreadingHTTPServer"):
                sf.run_server(port=0, host="127.0.0.1")
            mock_exit.assert_called_once()

    def test_development_loopback_prints_warning(self):
        """Development mode on loopback starts but clearly warns."""
        sf.AUTH_MODE = "development"
        sf.API_KEY = None
        sf.AUTH_ENABLED = False
        with mock.patch.object(sys, "exit") as mock_exit:
            with mock.patch.object(sf, "ThreadingHTTPServer"):
                with mock.patch("builtins.print") as mock_print:
                    sf.run_server(port=0, host="127.0.0.1")
        mock_exit.assert_not_called()
        printed = " ".join(
            str(call.args[0]) for call in mock_print.call_args_list if call.args
        )
        self.assertIn("WARNING", printed)
        self.assertIn("disabled", printed)

    def test_required_mode_does_not_print_api_key(self):
        """12. Secrets never appear in startup output/logs."""
        sf.AUTH_MODE = "required"
        sf.API_KEY = TEST_API_KEY
        sf.AUTH_ENABLED = True
        with mock.patch.object(sys, "exit") as mock_exit:
            with mock.patch.object(sf, "ThreadingHTTPServer"):
                with mock.patch("builtins.print") as mock_print:
                    sf.run_server(port=0, host="127.0.0.1")
        mock_exit.assert_not_called()
        printed = " ".join(
            str(call.args[0]) for call in mock_print.call_args_list if call.args
        )
        self.assertNotIn(TEST_API_KEY, printed)


if __name__ == "__main__":
    unittest.main()
