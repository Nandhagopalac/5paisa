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


class StreamlitAndResetNoiseTests(unittest.TestCase):
    def test_streamlit_no_runtime_notice_is_dropped_but_other_messages_stay(self):
        import io
        import logging
        quiet_py5paisa.quiet_streamlit()
        quiet_py5paisa.quiet_streamlit()   # twice: one filter only
        logger = logging.getLogger("streamlit.runtime.caching.cache_data_api")
        self.assertEqual(sum(isinstance(f, quiet_py5paisa._DropStreamlitNoise) for f in logger.filters), 1)
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        logger.addHandler(handler)
        logger.propagate = False
        try:
            logger.warning("No runtime found, using MemoryCacheStorageManager")
            logger.error("a real problem")
        finally:
            logger.removeHandler(handler)
        self.assertEqual(stream.getvalue().strip(), "a real problem")

    def test_connection_reset_is_ignored_other_errors_still_reported(self):
        class Loop:
            def __init__(self):
                self.reported = []

            def default_exception_handler(self, context):
                self.reported.append(context)

        loop = Loop()
        quiet_py5paisa.ignore_connection_reset(loop, {"exception": ConnectionResetError(10054, "reset")})
        self.assertEqual(loop.reported, [])
        quiet_py5paisa.ignore_connection_reset(loop, {"exception": ValueError("real")})
        quiet_py5paisa.ignore_connection_reset(loop, {"message": "no exception object"})
        self.assertEqual(len(loop.reported), 2)
