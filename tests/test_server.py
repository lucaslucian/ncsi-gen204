import copy
from datetime import datetime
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
        self.options = {
            "features": {"subnet_filter": False, "ipv6": True, "internet_check": True,
                         "android_check": True},
            "allowed_subnet": "10.0.0.0/24", "allowed_subnet_v6": "",
            "internet_check": {"interval_seconds": 60, "timeout_ms": 1500,
                               "require_all_targets": False},
            "logging": {"max_size_mb": 1, "retention_days": 3, "verbose_requests": True},
            "publish_sensors": True,
        }
        n.OPTIONS_PATH.write_text(json.dumps(self.options))
        n.CONFIG = None
        n.apply_config(n.load_options())
        n._stats = dict.fromkeys(n._stats, 0)
        n._publish.clear()
        self.log = self.enterContext(patch.object(n, "log_line"))
        self.enterContext(patch.object(n, "SUPERVISOR_TOKEN", "test"))

    def serve(self, ipv6=False):
        cls, host = (n.IPv6Server, "::1") if ipv6 else (n.ThreadingHTTPServer, "127.0.0.1")
        server = cls((host, 0), n.NCSIHandler)
        # Espere os handlers finalizarem antes de remover os logs temporários.
        server.daemon_threads = False
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(server.shutdown)
        self.address = (host, server.server_port)

    def request(self, path, status, method="GET", host=None, agent=""):
        conn = http.client.HTTPConnection(*self.address, timeout=2)
        try:
            headers = {"User-Agent": agent}
            if host:
                headers["Host"] = host
            conn.request(method, path, headers=headers)
            response = conn.getresponse()
            self.headers = response.headers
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

    def test_compatibility_defaults(self):
        self.serve()
        n.CONFIG["features"]["internet_check"] = False
        self.request("/hotspot-detect.html", 404, host="captive.apple.com")
        self.request("/generate_204", 404, host="firefox-portal-detection.com")
        self.request("/generate_204", 204, host="connectivitycheck.android.com")
        self.request("/networkmanager", 404)
        self.request("/", 404, host="connectivity-check.ubuntu.com")
        self.request("/ncsi.txt", 200, host="www.msftncsi.com")
        self.options["features"].update(windows=False, windows_legacy=False,
                                        internet_check=False, apple=True)
        n.OPTIONS_PATH.write_text(json.dumps(self.options))
        n.apply_config(n.load_options())
        self.request("/connecttest.txt", 404)
        self.request("/redirect", 404)
        self.request("/ncsi.txt", 404)
        self.request("/hotspot-detect.html", 200, host="captive.apple.com")

    def test_apple_host_and_head(self):
        self.serve()
        n.CONFIG["features"].update(apple=True, internet_check=False)
        path = "/hotspot-detect.html"
        self.request(path, 404, host="example.org")
        body = self.request(path, 200, host="Captive.Apple.Com.:80")
        self.assertEqual(body, b"<HTML><HEAD><TITLE>Success</TITLE></HEAD><BODY>Success</BODY></HTML>")
        self.assertEqual(self.headers["Content-Type"], "text/html")
        self.assertEqual(self.request(path, 200, "HEAD", host="captive.apple.com"), b"")
        self.assertEqual(int(self.headers["Content-Length"]), len(body))
        self.request("/generate_204", 404, host="captive.apple.com")
        self.assertEqual(n.get_stats_snapshot()["apple"], 2)

    def test_linux_probes(self):
        self.serve()
        nm = b"NetworkManager is online"
        cases = [
            ("networkmanager", "ha.local", "/networkmanager", 200, nm),
            ("ubuntu", "connectivity-check.ubuntu.com", "/", 204, b""),
            ("debian", "network-test.debian.org", "/nm", 200, nm),
            ("arch", "ping.archlinux.org", "/nm-check.txt", 200, nm),
            ("fedora", "fedoraproject.org", "/static/hotspot.txt", 200, b"OK"),
            ("fedora", "ha.local", "/static/hotspot.txt", 200, b"OK"),
        ]
        for feature, host, path, status, expected in cases:
            with self.subTest(feature=feature, host=host):
                n.CONFIG["features"][feature] = True
                n.CONFIG["features"]["internet_check"] = True
                self.request(path, 503, host=host)
                self.assertNotIn("X-NetworkManager-Status", self.headers)
                n.CONFIG["features"]["internet_check"] = False
                self.assertEqual(self.request(path, status, host=host), expected)
                self.assertEqual(self.headers["X-NetworkManager-Status"], "online")
                n.CONFIG["features"][feature] = False
                self.request(path, 404, host=host)
        self.request("/", 404, host="ha.local")

    def test_firefox(self):
        self.serve()
        n.CONFIG["features"].update(firefox=True, android_check=False)
        host = "firefox-portal-detection.com"
        self.request("/generate_204", 503, host=host)
        with patch.object(n, "tcp_check", side_effect=lambda ip, *_: ":" not in ip):
            n.update_internet_status(n.CONFIG)
        self.request("/generate_204", 204, host=host)
        self.assertEqual(self.request("/success.txt?ipv4", 200, host=host), b"success")
        with self.assertRaises(http.client.RemoteDisconnected):
            self.request("/success.txt?ipv6", 503, host=host)
        n.CONFIG["features"]["internet_check"] = False
        self.assertEqual(self.request("/success.txt?ipv6", 200, host=host), b"success")
        self.assertEqual(self.request("/canonical.html", 200, host="detectportal.firefox.com"),
                         b'<meta http-equiv="refresh" content="0;url=https://support.mozilla.org/kb/captive-portal"/>')
        self.assertEqual(n.get_stats_snapshot()["firefox_connectivity"], 3)
        self.request("/generate_204", 404, host="connectivitycheck.android.com")

    def test_shared_google_probe(self):
        self.serve()
        n.CONFIG["features"]["internet_check"] = False
        host = "connectivitycheck.gstatic.com"
        path = "/generate_204"
        for agent in ("Android", "Mozilla/5.0 (X11; CrOS x86_64)", ""):
            self.request(path, 204, host=host, agent=agent)
        stats = n.get_stats_snapshot()
        self.assertEqual([stats[k] for k in ("android", "chromeos", "google_shared")], [1, 1, 1])
        n.CONFIG["features"]["chromeos"] = False
        self.request(path, 404, host=host, agent="CrOS x86_64")
        self.request(path, 204, host=host, agent="Android")
        n.CONFIG["features"].update(android_check=False, chromeos=True)
        self.request(path, 204, host=host)
        self.request(path, 404, host=host, agent="Android")
        self.request(path, 204, host=host, agent="ChromeOS")
        n.CONFIG["features"]["chromeos"] = False
        self.request(path, 404, host=host)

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
        self.options["features"]["internet_check"] = False
        n.OPTIONS_PATH.write_text(json.dumps(self.options))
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

    def test_incomplete_and_repeated_warning(self):
        n.CONFIG["features"]["subnet_filter"] = True
        for raw in ("{}", '{"features":{}}', '{"features":{"subnet_filter":false}}'):
            n.OPTIONS_PATH.write_text(raw)
            self.log.reset_mock()
            with patch.object(n.time, "sleep", side_effect=[None, None, None, StopIteration]):
                with self.assertRaises(StopIteration):
                    n.reload_config_loop()
            self.assertTrue(n.CONFIG["features"]["subnet_filter"])
            self.assertEqual(self.log.call_count, 1)

    def test_expiry(self):
        self.serve()
        with patch.object(n, "tcp_check", return_value=True):
            n.update_internet_status(n.CONFIG)
        n._internet_state["checked_at"] -= 122
        self.assertTrue(n.internet_snapshot()["stale"])
        self.request("/connecttest.txt", 503)
        with patch.object(n, "tcp_check", return_value=False):
            n.update_internet_status(n.CONFIG)
        self.request("/connecttest.txt", 503)
        with patch.object(n, "tcp_check", return_value=True):
            n.update_internet_status(n.CONFIG)
        self.request("/connecttest.txt", 200)

    def test_ipv4_failure_only(self):
        self.serve()
        with patch.object(n, "tcp_check", side_effect=lambda ip, *_: ":" in ip):
            n.update_internet_status(n.CONFIG)
        self.assertTrue(n.internet_snapshot()["available"])
        self.request("/generate_204", 503)
        self.request("/ncsi.txt", 503)

    @unittest.skipUnless(socket.has_ipv6, "IPv6 indisponível")
    def test_ipv6_failure_only(self):
        self.serve(True)
        with patch.object(n, "tcp_check", side_effect=lambda ip, *_: ":" not in ip):
            n.update_internet_status(n.CONFIG)
        self.assertTrue(n.internet_snapshot()["ipv4"])
        self.request("/connecttest.txt", 503)

    def test_offline_interval(self):
        with patch.object(n, "tcp_check", return_value=False), \
                patch.object(n._recheck, "wait", side_effect=StopIteration) as wait:
            with self.assertRaises(StopIteration):
                n.internet_check_loop()
            wait.assert_called_once_with(10)

    def test_custom_targets(self):
        self.options["internet_check"]["targets"] = "9.9.9.9, https://[2606:4700:4700::1111]/check"
        n.OPTIONS_PATH.write_text(json.dumps(self.options))
        n.apply_config(n.load_options())
        with patch.object(n, "tcp_check", return_value=False) as tcp, \
                patch.object(n.http.client, "HTTPSConnection") as client:
            response = client.return_value.getresponse.return_value.__enter__.return_value
            response.status = 204
            n.update_internet_status(n.CONFIG)
            tcp.assert_called_once_with("9.9.9.9", 443, 1500)
            self.assertTrue(n.internet_snapshot()["ipv6"])
            self.assertFalse(n.internet_snapshot()["ipv4"])
            client.return_value.request.assert_called_once_with("GET", "/check")
        for raw in ["invalid", "ftp://1.1.1.1", "https://user:pass@1.1.1.1", "1.1.1.1,"]:
            with self.assertRaises(ValueError):
                n.parse_targets(raw)

    def test_http_target(self):
        self.serve()
        base = "http://127.0.0.1:" + str(self.address[1])
        for path, expected in [("/redirect", True), ("/unknown", False)]:
            target = n.parse_targets(base + path)[0]
            self.assertEqual(n.probe(target, 1000)["online"], expected)

    def test_sensor_deduplication(self):
        with patch.object(n, "tcp_check", return_value=True):
            n.update_internet_status(n.CONFIG)
        with patch.object(n._publish, "wait", side_effect=[True, True, StopIteration]), \
                patch.object(n, "publish_sensor") as send:
            with self.assertRaises(StopIteration):
                n.sensor_loop()
            self.assertEqual(send.call_count, 3)

    def test_expired_result_cannot_be_extended(self):
        with patch.object(n.time, "monotonic", return_value=100), \
                patch.object(n, "tcp_check", return_value=True):
            n.update_internet_status(n.CONFIG)
        with patch.object(n.time, "monotonic", return_value=250):
            self.assertTrue(n.internet_snapshot()["stale"])
            new = copy.deepcopy(n.CONFIG)
            new["internet_check"]["interval_seconds"] = 600
            n.apply_config(new)
            data = n.internet_snapshot()
            self.assertTrue(data["stale"])
            self.assertFalse(data["available"])
            self.assertEqual(data["max_age_seconds"], 121.5)
            with patch.object(n, "tcp_check", return_value=True):
                n.update_internet_status(n.CONFIG)
            self.assertEqual(n.internet_snapshot()["max_age_seconds"], 1201.5)

    def test_downtime_survives_expiry(self):
        with patch.object(n.time, "monotonic", return_value=100), \
                patch.object(n, "tcp_check", return_value=True):
            n.update_internet_status(n.CONFIG)
        with patch.object(n.time, "monotonic", return_value=340), \
                patch.object(n, "tcp_check", return_value=False):
            self.assertEqual(n.internet_snapshot()["downtime_seconds"], 118)
            n.update_internet_status(n.CONFIG)
            self.assertEqual(n.internet_snapshot()["downtime_seconds"], 118)

    def test_reload_preserves_confirmation_deadline(self):
        n._recheck.clear()
        with patch.object(n.time, "monotonic", return_value=100), \
                patch.object(n, "tcp_check", return_value=True) as check:
            n.update_internet_status(n.CONFIG)
            check.return_value = False
            self.assertTrue(n.update_internet_status(n.CONFIG))
        new = copy.deepcopy(n.CONFIG)
        new["logging"]["verbose_requests"] = False
        n.apply_config(new)
        self.assertFalse(n._recheck.is_set())
        new = copy.deepcopy(n.CONFIG)
        new["internet_check"]["interval_seconds"] = 120
        n.apply_config(new)
        with patch.object(n.time, "monotonic", return_value=100.5), \
                patch.object(n._recheck, "wait", side_effect=StopIteration) as wait, \
                patch.object(n, "tcp_check") as check:
            with self.assertRaises(StopIteration):
                n.internet_check_loop()
            wait.assert_called_once_with(1.5)
            check.assert_not_called()

    def test_disabled_check_skips_target_validation(self):
        self.options["features"].update(internet_check=False, ipv6=False)
        self.options["internet_check"]["targets"] = "2001:db8::1"
        n.OPTIONS_PATH.write_text(json.dumps(self.options))
        n.apply_config(n.load_options())
        self.assertTrue(n.internet_snapshot()["available"])
        self.options["features"]["internet_check"] = True
        n.OPTIONS_PATH.write_text(json.dumps(self.options))
        with self.assertRaises(ValueError):
            n.load_options()

    def test_sensor_deactivation(self):
        for option in ("ipv6", "internet_check", "publish_sensors"):
            with self.subTest(option=option), patch.object(n, "tcp_check", return_value=True):
                n.apply_config(n.load_options())
                n.update_internet_status(n.CONFIG)
                steps = iter(("initial", "disable", "repeat", "enable"))

                def wake(_):
                    step = next(steps)
                    if step in ("disable", "enable"):
                        cfg = copy.deepcopy(n.CONFIG)
                        block = cfg if option == "publish_sensors" else cfg["features"]
                        block[option] = step == "enable"
                        n.apply_config(cfg)
                        if step == "enable":
                            n.update_internet_status(n.CONFIG)

                with patch.object(n._publish, "wait", side_effect=wake), \
                        patch.object(n, "publish_sensor") as send:
                    with self.assertRaises(StopIteration):
                        n.sensor_loop()
                events = [c.args[:2] for c in send.call_args_list]
                inactive = [name for name, status in events if status == "unavailable"]
                self.assertEqual(len(inactive), 1 if option == "ipv6" else 3)
                self.assertIn("sensor.ncsi_internet_ipv6", inactive)
                for name in inactive:
                    self.assertEqual([s for k, s in events if k == name], ["on", "unavailable", "on"])

    def test_sensor_cleanup_after_restart(self):
        with patch.object(n, "tcp_check", return_value=True):
            n.update_internet_status(n.CONFIG)
        with patch.object(n._publish, "wait", side_effect=[True, StopIteration]), \
                patch.object(n, "publish_sensor"):
            with self.assertRaises(StopIteration):
                n.sensor_loop()
        cfg = copy.deepcopy(n.CONFIG)
        cfg["publish_sensors"] = False
        n.apply_config(cfg)
        for expected in (3, 0):
            with patch.object(n._publish, "wait", side_effect=[True, StopIteration]), \
                    patch.object(n, "publish_sensor") as send:
                with self.assertRaises(StopIteration):
                    n.sensor_loop()
                self.assertEqual(send.call_count, expected)
                self.assertTrue(all(c.args[1] == "unavailable" for c in send.call_args_list))

    def test_portal_page_is_not_connectivity(self):
        from email.message import Message
        with patch.object(n.http.client, "HTTPConnection") as client:
            response = client.return_value.getresponse.return_value.__enter__.return_value
            for path, status, mime, body, ok in [
                ("/generate_204", 200, "text/plain", b"welcome", False),
                ("/gen_204", 204, "text/plain", b"", True),
                ("/check", 200, "text/html", b"Login", False),
                ("/check", 200, "text/plain", b"  <!DOCTYPE html>", False),
                ("/check", 200, "text/plain", b"online", True),
                ("/check", 302, "text/plain", b"", False),
            ]:
                response.status = status
                response.headers = Message()
                response.headers["Content-Type"] = mime
                response.read1.return_value = body
                target = n.parse_targets("http://192.0.2.10" + path)[0]
                self.assertEqual(n.probe(target, 500)["online"], ok)

    def test_log_window(self):
        now = datetime(2026, 12, 20, 2, 30, 0)
        old = n.LOG_DIR / "ncsi_2026-12-19T2030_1.log"
        fresh = n.LOG_DIR / "ncsi_2026-12-19T2031_1.log"
        legacy = n.LOG_DIR / "ncsi_2026-12-19_2.log"
        old.touch()
        fresh.write_text("ok")
        legacy.write_text("2026-12-19 20:29:59 old\n2026-12-19 20:31:00 new\n")
        with patch.object(n, "datetime", wraps=datetime) as clock:
            clock.now.return_value = now
            n.cleanup_old_logs()
        self.assertFalse(old.exists())
        self.assertTrue(fresh.exists())
        self.assertEqual(legacy.read_text(), "2026-12-19 20:31:00 new\n")

    def test_budget(self):
        with patch.object(n, "LOG_BUDGET", 12):
            n.append_log(b"12345678")
            n.append_log(b"abcdefgh")
            self.assertEqual(sum(f.stat().st_size for f in n.LOG_DIR.glob("ncsi_*.log")), 8)
            self.assertEqual(n._log_path.read_bytes(), b"abcdefgh")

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
