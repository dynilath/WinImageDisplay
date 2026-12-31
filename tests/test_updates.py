import hashlib
import io
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PyQt5.QtWidgets import QApplication, QMessageBox

from image_viewer.main_window import MainWindow
from image_viewer.updates import INSTALLER, Release, download, parse_release

app = QApplication.instance() or QApplication([])


class UpdateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.payload = b"mock installer"
        self.digest = hashlib.sha256(self.payload).hexdigest()
        self.release = Release("v1.10.0", self.digest, len(self.payload))
        self.data = {"tag_name": self.release.tag, "assets": [
            {"name": INSTALLER, "state": "uploaded", "size": len(self.payload),
             "digest": f"sha256:{self.digest}"}]}

    def test_version_rules(self):
        self.assertEqual(parse_release(self.data, "1.9.1"), self.release)
        for version in ("1.10.0", "1.10.1", "2.0.0"):
            self.assertIsNone(parse_release(self.data, version))
        self.assertIsNone(parse_release({**self.data, "prerelease": True}))
        self.assertIsNone(parse_release({**self.data, "draft": True}))
        self.assertIsNone(parse_release({**self.data, "tag_name": "v99.0.0-beta"}))
        del self.data["assets"][0]["digest"]
        with self.assertRaises(ValueError):
            parse_release(self.data)

    def test_verified_download(self):
        cancel = threading.Event()
        progress = []
        with patch("image_viewer.updates.urlopen", return_value=io.BytesIO(self.payload)):
            path = download(self.release, self.root, progress.append, cancel)
        self.assertEqual(path.read_bytes(), self.payload)
        self.assertEqual(progress, [len(self.payload)])
        for data in (b"", b"!" * len(self.payload), self.payload + b"!"):
            with patch("image_viewer.updates.urlopen", return_value=io.BytesIO(data)):
                with self.assertRaises(ValueError):
                    download(self.release, self.root, progress.append, cancel)
        self.assertEqual(path.read_bytes(), self.payload)
        cancel.set()
        with patch("image_viewer.updates.urlopen", return_value=io.BytesIO(self.payload)):
            self.assertIsNone(download(self.release, self.root, progress.append, cancel))
        self.assertEqual(list(self.root.iterdir()), [path])

    def test_download_completion_does_not_cancel_install(self):
        win = MainWindow(self.root)
        self.addCleanup(win.close)
        button = win.updates
        button.installed = True
        button.automatic = False
        with (patch.object(QMessageBox, "question", return_value=QMessageBox.Yes),
              patch.object(button, "_run"), patch.object(button, "_install") as install):
            button._finish(self.release, None)
            button._advance(self.release.size)
            button._finish(self.root / INSTALLER, None)
            install.assert_called_once_with(self.root / INSTALLER)
