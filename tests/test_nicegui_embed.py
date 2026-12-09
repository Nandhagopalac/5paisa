import socket
import unittest
from unittest import mock

from NiceGUI_app import embed


class EmbedTests(unittest.TestCase):
    def test_port_open_detects_a_listener(self):
        server = socket.socket()
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]
        try:
            self.assertTrue(embed.port_open(port))
        finally:
            server.close()
        self.assertFalse(embed.port_open(port))

    def test_command_is_display_only(self):
        cmd = embed.command(8123)
        self.assertIn("--no-record", cmd)
        self.assertIn("--no-browser", cmd)
        self.assertEqual(cmd[-1], "8123")

    def test_missing_package_is_reported_and_nothing_started(self):
        with mock.patch.object(embed, "port_open", return_value=False), \
             mock.patch.object(embed, "installed", return_value=False), \
             mock.patch.object(embed.subprocess, "Popen") as popen:
            self.assertEqual(embed.ensure_running(), "missing")
            popen.assert_not_called()

    def test_starts_once_then_reports_running(self):
        fake = mock.Mock(poll=mock.Mock(return_value=None))
        with mock.patch.object(embed, "port_open", return_value=False), \
             mock.patch.object(embed, "installed", return_value=True), \
             mock.patch.object(embed, "_process", None), \
             mock.patch.object(embed.atexit, "register"), \
             mock.patch.object(embed, "LOG", embed.ROOT / "data" / "test_nicegui.log"), \
             mock.patch.object(embed.subprocess, "Popen", return_value=fake) as popen:
            self.assertEqual(embed.ensure_running(), "starting")
            self.assertEqual(embed.ensure_running(), "starting")
            self.assertEqual(popen.call_count, 1)
        (embed.ROOT / "data" / "test_nicegui.log").unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
