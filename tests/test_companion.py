"""手机伴读的授权边界。仅依赖标准库，真实 HTTP 请求只访问本机回环地址。"""

import json
from http.client import HTTPConnection
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from copilot import companion, config


class CompanionPrivacyTests(unittest.TestCase):
    def test_permissions_are_not_restored_or_saved(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = config.Settings(root)
            self.assertFalse(settings["companion_remote"])
            legacy = dict(companion_remote=True, api_routing_version=config.ROUTING_VERSION)
            settings.path.write_text(json.dumps(legacy), encoding="utf-8")
            loaded = config.Settings(root)
            self.assertFalse(loaded["companion_remote"])
            loaded["companion_remote"] = True
            loaded.save()
            persisted = json.loads(loaded.path.read_text(encoding="utf-8"))
            self.assertNotIn("companion_remote", persisted)

    def test_plain_lan_requires_explicit_confirmation_before_binding(self):
        # 替换地址选择和监听器，避免探测真实网卡或监听局域网。
        with patch.object(companion, "lan_ip", return_value="192.168.1.10"), \
                patch.object(companion, "ThreadingHTTPServer") as listener:
            with self.assertRaises(PermissionError):
                companion.CompanionServer()
            listener.assert_not_called()
            server = companion.CompanionServer(allow_plain_lan=True, allow_remote=True)
            self.addCleanup(server.stop)
            listener.assert_called_once()
            self.assertFalse(server.allow_remote)
            self.assertFalse(server.secure)

    def test_invalid_bind_addresses_are_rejected_even_after_confirmation(self):
        with patch.object(companion, "ThreadingHTTPServer") as listener:
            for host in ("0.0.0.0", "203.0.113.10", "example.invalid"):
                with self.subTest(host=host), self.assertRaises(ValueError):
                    companion.CompanionServer(host=host, allow_plain_lan=True)
            listener.assert_not_called()

    def test_missing_certificate_never_falls_back_to_http(self):
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(companion, "ThreadingHTTPServer") as listener:
            with self.assertRaises(OSError):
                companion.CompanionServer(host="127.0.0.1", tls_dir=Path(tmp))
            listener.assert_not_called()

    def test_http_is_read_only_and_requires_pairing(self):
        server = companion.CompanionServer(host="127.0.0.1", allow_remote=True)
        self.addCleanup(server.stop)
        server.start()
        server.set_remote(True)
        self.assertFalse(server.allow_remote)
        with self.assertRaises(PermissionError):
            server.set_receiver(object())
        server.send_command("read")
        self.assertEqual(server.command_no, 0)

        def request(method, route, paired=True):
            connection = HTTPConnection("127.0.0.1", server.port, timeout=3)
            try:
                suffix = "?token=" + server.token if paired else ""
                connection.request(method, "/api/" + route + suffix)
                response = connection.getresponse()
                return response.status, response.read()
            finally:
                connection.close()

        self.assertEqual(request("GET", "state", paired=False)[0], 404)
        status, body = request("GET", "state")
        self.assertEqual(status, 200)
        state = json.loads(body)
        self.assertFalse(state["allow_remote"])
        self.assertFalse(state["audio_ticket"])
        for route in ("capture", "ask", "upload", "navigate", "audio", "ack"):
            with self.subTest(route=route):
                self.assertEqual(request("POST", route)[0], 403)
        self.assertEqual(server.pull_events(), [])

    def test_encrypted_session_requires_grant_and_discards_revoked_work(self):
        # 模拟 TLS 和套接字，只验证授权状态机及待处理请求的撤销。
        with patch.object(companion.ssl, "SSLContext"), \
                patch.object(companion, "ThreadingHTTPServer"):
            server = companion.CompanionServer(host="127.0.0.1", tls_dir=Path("unused"))
            self.addCleanup(server.stop)
            self.assertTrue(server.secure)
            self.assertFalse(server.allow_remote)
            self.assertFalse(server.emit("navigate", "next"))
            server.set_remote(True)
            self.assertTrue(server.snapshot()["allow_remote"])
            self.assertTrue(server.emit("navigate", "next"))
            server.set_remote(False)
            server.set_remote(True)
            self.assertEqual(server.pull_events(), [])
            server.stop()
            server.set_remote(True)
            self.assertFalse(server.allow_remote)


if __name__ == "__main__":
    unittest.main()
