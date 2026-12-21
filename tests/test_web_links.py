import importlib.util
import os
from importlib.machinery import SourceFileLoader
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication

from data_store import MindMapStore


ROOT = Path(__file__).resolve().parents[1]
LOADER = SourceFileLoader("mindmap_web_link_host", str(ROOT / "app.pyw"))
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
APP_HOST = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(APP_HOST)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
GUI_APP = QGuiApplication.instance() or QGuiApplication([])


class WebLinkTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.bridge = APP_HOST.StorageBridge(MindMapStore(Path(self.temporary.name)))

    def test_normalizes_supported_web_links(self):
        cases = {
            " example.com/path?q=1 ": "https://example.com/path?q=1",
            "www.example.com": "https://www.example.com",
            "HTTP://example.com": "http://example.com",
            "https://localhost:8000/path": "https://localhost:8000/path",
            "http://127.0.0.1:8080": "http://127.0.0.1:8080",
            "https://[::1]/": "https://[::1]/",
            "https://例子.测试": "https://例子.测试",
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(APP_HOST.normalize_web_link(value), expected)

    def test_open_web_link_passes_normalized_url_and_returns_service_result(self):
        with patch.object(APP_HOST.QDesktopServices, "openUrl", return_value=True) as open_url:
            self.assertIs(self.bridge.openWebLink("www.example.com/a"), True)
            args, _ = open_url.call_args
            self.assertIsInstance(args[0], QUrl)
            self.assertEqual(args[0].toString(), "https://www.example.com/a")

        with patch.object(APP_HOST.QDesktopServices, "openUrl", return_value=False):
            self.assertIs(self.bridge.openWebLink("https://example.com"), False)

    def test_rejects_unsafe_or_invalid_values_without_opening(self):
        invalid_values = (
            "", "   ", "example .com", "example.com/path with space", "example\\.com",
            "javascript:alert(1)", "mailto:user@example.com", "//example.com",
            "https://user@example.com", "https://user:pass@example.com", "http:///example.com",
            "http://999.999.999.999", "https://bad..example", "https://example.123",
            "https://example.com:99999", "https://example.com:", "https://example.com\n.evil",
        )
        with patch.object(APP_HOST.QDesktopServices, "openUrl", return_value=True) as open_url:
            for value in invalid_values:
                with self.subTest(value=value):
                    self.assertIsNone(APP_HOST.normalize_web_link(value))
                    self.assertIs(self.bridge.openWebLink(value), False)
            open_url.assert_not_called()


if __name__ == "__main__":
    unittest.main()
