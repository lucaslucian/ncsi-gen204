import copy
import http.client
import json
import socket
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ncsi_server/rootfs/usr/bin"))
import ncsi_server as n


class ServerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        n.LOG_DIR = Path(tmp.name)
        n.OPTIONS_PATH = n.LOG_DIR / "options.json"
        n.OPTIONS_PATH.write_text("{}")
        n.CONFIG = None
        n.apply_config(n.load_options())
        n._stats = dict.fromkeys(n._stats, 0)
        n._publish.clear()
        self.enterContext(patch.object(n, "log_line"))
        self.enterContext(patch.object(n, "SUPERVISOR_TOKEN", "test"))

    def serve(self, ipv6=False):
        cls, host = (n.IPv6Server, "::1") if ipv6 else (n.ThreadingHTTPServer, "127.0.0.1")
        server = cls((host, 0), n.NCSIHandler)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(server.shutdown)
        self.address = (host, server.server_port)

    def request(self, path, status, method="GET"):
        conn = http.client.HTTPConnection(*self.address, timeout=2)
        try:
            conn.request(method, path)
            response = conn.getresponse()
            self.assertEqual(response.status, status)
            if status == 405:
                self.assertEqual(response.getheader("Allow"), "GET, HEAD")
            if status == 204:
                self.assertIsNone(response.getheader("Content-Length"))
            return response.read()
        finally:
            conn.close()

    def test_http(self):
        self.serve()
        self.request("/connecttest.txt", 503)
        with patch.object(n, "tcp_check", return_value=True):
            n.update_internet_status(n.CONFIG)
        self.assertEqual(self.request("/connecttest.txt", 200), b"Microsoft Connect Test")
        self.assertEqual(self.request("/ncsi.txt", 200, "HEAD"), b"")
        self.request("/generate_204?test", 204)
        self.request("/redirect", 204)
        self.request("/unknown", 404)
        self.request("/ncsi.txt", 405, "POST")
        self.request("/", 405, "CUSTOM")
        stats = json.loads(self.request("/health", 200))["requests"]
        self.assertEqual((stats["total"], stats["method_not_allowed"], stats["redirect"]), (9, 2, 1))

    def test_filter(self):
        self.serve()
        n.CONFIG["features"]["subnet_filter"] = True
        self.request("/health", 200)
        self.request("/ncsi.txt", 403)
        self.assertFalse(n.ip_allowed("2001:db8::1"))
        n.CONFIG["allowed_subnet_v6"] = "2001:db8::/64"
        self.assertTrue(n.ip_allowed("2001:db8::1"))
        self.assertFalse(n.ip_allowed("2001:db8:1::1"))

    @unittest.skipUnless(socket.has_ipv6, "IPv6 indisponível")
    def test_ipv6(self):
        self.serve(True)
        n.CONFIG["features"]["subnet_filter"] = True
        self.request("/health", 200)
        self.request("/ncsi.txt", 403)
        n.CONFIG["allowed_subnet_v6"] = "::1/128"
        self.request("/redirect", 204)

    def test_parallel(self):
        barrier = threading.Barrier(6, timeout=3)
        with patch.object(n, "tcp_check", side_effect=lambda *args: barrier.wait() >= 0) as check:
            n.update_internet_status(n.CONFIG)
        self.assertEqual(check.call_count, 6)
        data = n.internet_snapshot()
        self.assertTrue(data["last_success"])
        self.assertTrue(all(t["latency_ms"] is not None for t in data["targets"]))

    def test_failure_and_recovery(self):
        with patch.object(n, "tcp_check", return_value=True) as check:
            n.update_internet_status(n.CONFIG)
            check.return_value = False
            self.assertTrue(n.update_internet_status(n.CONFIG))
            self.assertTrue(n.internet_snapshot()["available"])
            n.update_internet_status(n.CONFIG)
            self.assertFalse(n.internet_snapshot()["available"])
            self.assertEqual(n.internet_snapshot()["consecutive_failures"], 2)
            check.return_value = True
            n.update_internet_status(n.CONFIG)
            self.assertTrue(n.internet_snapshot()["available"])
            self.assertEqual(n.internet_snapshot()["consecutive_failures"], 0)

    def test_require_all_ipv4(self):
        n.CONFIG["features"]["ipv6"] = False
        n.CONFIG["internet_check"]["require_all_targets"] = True
        with patch.object(n, "tcp_check", return_value=True) as check:
            n.update_internet_status(n.CONFIG)
            self.assertEqual(check.call_count, 4)
            self.assertTrue(n.internet_snapshot()["available"])
            self.assertFalse(n.internet_snapshot()["ipv6"])
            check.return_value = False
            n.update_internet_status(n.CONFIG)
            n.update_internet_status(n.CONFIG)
            self.assertFalse(n.internet_snapshot()["available"])

    def test_reload(self):
        n.CONFIG["features"]["subnet_filter"] = True
        for raw in ('{', '{"features":null}', '{"allowed_subnet":"bad"}',
                    '{"internet_check":{"interval_seconds":0}}'):
            n.OPTIONS_PATH.write_text(raw)
            with patch.object(n.time, "sleep", side_effect=[None, StopIteration]):
                with self.assertRaises(StopIteration):
                    n.reload_config_loop()
            self.assertTrue(n.CONFIG["features"]["subnet_filter"])
        n.OPTIONS_PATH.write_text('{"features":{"internet_check":false}}')
        n.apply_config(n.load_options())
        self.assertTrue(n.CONFIG["features"]["android_check"])
        self.assertTrue(n.internet_snapshot()["available"])
        with patch.object(n, "tcp_check", return_value=False) as check:
            def wake(*args):
                if not n.CONFIG["features"]["internet_check"]:
                    self.assertFalse(check.called)
                    config = copy.deepcopy(n.CONFIG)
                    config["features"]["internet_check"] = True
                    n.apply_config(config)
                else:
                    raise StopIteration
            with patch.object(n._recheck, "wait", side_effect=wake):
                with self.assertRaises(StopIteration):
                    n.internet_check_loop()
            self.assertEqual(check.call_count, 6)
            self.assertFalse(n.internet_snapshot()["available"])

    def test_sensor_timeout(self):
        with patch.object(n, "tcp_check", return_value=True):
            n.update_internet_status(n.CONFIG)
        with patch.object(n._publish, "wait", side_effect=[True, StopIteration]), \
                patch.object(n.urllib.request, "urlopen", side_effect=TimeoutError) as send:
            with self.assertRaises(StopIteration):
                n.sensor_loop()
            self.assertEqual(send.call_count, 3)
            self.assertIn("duration_ms", json.loads(send.call_args_list[0].args[0].data)["attributes"])

    def test_cleanup(self):
        old = n.LOG_DIR / "ncsi_2001-01-01_2.log"
        def sleep(_):
            self.assertFalse(old.exists())
            if sleep.called:
                raise StopIteration
            old.touch()
            sleep.called = True
        sleep.called = False
        with patch.object(n.time, "sleep", sleep):
            with self.assertRaises(StopIteration):
                n.cleanup_loop()


if __name__ == "__main__":
    unittest.main()
