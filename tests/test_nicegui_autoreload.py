import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from NiceGUI_app import autoreload


class AutoReloadTests(unittest.TestCase):
    def test_snapshot_sees_py_files_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "A").mkdir()
            (Path(tmp) / "A" / "x.py").write_text("1")
            (Path(tmp) / "A" / "y.txt").write_text("1")
            found = autoreload.snapshot(tmp, ("A",))
            self.assertEqual([Path(p).name for p in found], ["x.py"])

    def test_watch_returns_after_a_change_has_settled(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "A"
            folder.mkdir()
            file = folder / "x.py"
            file.write_text("1")
            seen = []

            def edit():
                time.sleep(0.3)
                file.write_text("22")
                import os
                os.utime(file, (time.time() + 5, time.time() + 5))
            threading.Thread(target=edit).start()
            with mock.patch.object(autoreload, "QUIET_SECONDS", 0.2):
                self.assertTrue(autoreload.watch(on_change=lambda: seen.append(1), interval=0.1, root=tmp, folders=("A",)))
            self.assertEqual(seen, [1])


if __name__ == "__main__":
    unittest.main()
