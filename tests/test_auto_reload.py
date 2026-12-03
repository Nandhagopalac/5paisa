import unittest

from Streaming import auto_reload


class AutoReloadTests(unittest.TestCase):
    def test_script_watches_the_connection_error_box_and_limits_reloads(self):
        self.assertIn("Cached ForwardMsg MISS", auto_reload.SCRIPT)
        self.assertIn("location.reload()", auto_reload.SCRIPT)
        self.assertIn("GAP_MS = 15000", auto_reload.SCRIPT)

    def test_install_never_raises(self):
        auto_reload.install()   # outside Streamlit it must simply do nothing harmful


if __name__ == "__main__":
    unittest.main()
