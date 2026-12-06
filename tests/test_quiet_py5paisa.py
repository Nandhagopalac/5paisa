import io
import unittest
from contextlib import redirect_stdout

try:
    from loguru import logger
except ImportError:  # loguru comes with py5paisa
    logger = None

from Option_chain import quiet_py5paisa


@unittest.skipIf(logger is None, "loguru not installed")
class QuietTests(unittest.TestCase):
    def test_success_and_empty_reply_are_hidden_but_real_errors_are_shown(self):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            self.assertTrue(quiet_py5paisa.quiet())
            logger.info("Success")
            logger.info("Expecting value: line 1 column 1 (char 0)")
            logger.info("Invalid Access Token")
        shown = buffer.getvalue()
        self.assertNotIn("Success", shown)
        self.assertNotIn("Expecting value", shown)
        self.assertIn("Invalid Access Token", shown)


if __name__ == "__main__":
    unittest.main()
