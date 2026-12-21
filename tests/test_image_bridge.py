import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
import os
from pathlib import Path
from importlib.machinery import SourceFileLoader
import tempfile
import threading
import unittest

from PySide6.QtCore import QBuffer, QByteArray, QEventLoop, QIODevice, QMimeData, QTimer, QUrl
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPixmap

from data_store import MindMapStore


ROOT = Path(__file__).resolve().parents[1]
LOADER = SourceFileLoader("mindmap_app_host", str(ROOT / "app.pyw"))
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
APP_HOST = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(APP_HOST)
StorageBridge = APP_HOST.StorageBridge
MindMapView = APP_HOST.MindMapView
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
GUI_APP = QGuiApplication.instance() or QGuiApplication([])


def png_bytes():
    image = QImage(2, 2, QImage.Format.Format_RGBA8888)
    image.fill(QColor("#3579c4"))
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "PNG"):
        raise RuntimeError("Unable to create PNG test image")
    return bytes(buffer.data())


class ImageBridgeTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.store = MindMapStore(self.root)
        self.bridge = StorageBridge(self.store)
        self.png = png_bytes()

    def import_image(self, request):
        return json.loads(self.bridge.importImage(json.dumps(request)))

    def clipboard_image(self):
        return json.loads(self.bridge.clipboardImage())

    def assert_source_path_payload(self, result, source):
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["payload"], {"sourcePath": str(source.resolve())})

    def test_clipboard_html_file_image_resolves_local_unicode_path(self):
        source = self.root / "带 空格 的图片.png"
        source.write_bytes(self.png)
        mime = QMimeData()
        file_url = QUrl.fromLocalFile(str(source.resolve())).toString()
        mime.setHtml(f'<div><img alt="clipboard image" src="{file_url}"></div>')

        original_reader = self.bridge._clipboard_mime_data
        self.bridge._clipboard_mime_data = lambda: mime
        try:
            result = self.clipboard_image()
        finally:
            self.bridge._clipboard_mime_data = original_reader

        self.assert_source_path_payload(result, source)

    def test_html_image_reference_drop_imports_owned_copy(self):
        source = self.root / "拖放 引用 图片.png"
        source.write_bytes(self.png)
        mime = QMimeData()
        file_url = QUrl.fromLocalFile(str(source.resolve())).toString()
        mime.setHtml(f'<p>copied image</p><img src="{file_url}">')

        self.assertTrue(MindMapView._has_image(mime))
        payload = MindMapView._image_payload(mime)
        self.assertTrue(payload, "HTML image drop did not produce a bridge payload")
        result = self.import_image(payload)

        self.assertTrue(result["ok"], result)
        owned = self.root / result["image"]
        self.assertEqual(owned.read_bytes(), self.png)
        source.unlink()
        self.assertEqual(owned.read_bytes(), self.png)

    def test_clipboard_chromium_download_url_resolves_file_reference(self):
        source = self.root / "复制的图片.png"
        source.write_bytes(self.png)
        mime = QMimeData()
        download_url = QUrl.fromLocalFile(str(source.resolve())).toString()
        mime.setData("application/x-chromium-downloadurl",
                     QByteArray(f"image/png\n{download_url}".encode("utf-8")))

        original_reader = self.bridge._clipboard_mime_data
        self.bridge._clipboard_mime_data = lambda: mime
        try:
            result = self.clipboard_image()
        finally:
            self.bridge._clipboard_mime_data = original_reader

        self.assert_source_path_payload(result, source)

    def test_clipboard_html_remote_reference_is_returned_without_network_access(self):
        mime = QMimeData()
        mime.setHtml('<img src="http://127.0.0.1:9/reference.png">')
        original_reader = self.bridge._clipboard_mime_data
        self.bridge._clipboard_mime_data = lambda: mime
        try:
            result = self.clipboard_image()
        finally:
            self.bridge._clipboard_mime_data = original_reader

        self.assertTrue(result["ok"], result)
        self.assertEqual(result["payload"], {"imageUrl": "http://127.0.0.1:9/reference.png"})

    def test_import_image_accepts_html_uri_list_text_and_download_references(self):
        source = self.root / "外部 引用.png"
        source.write_bytes(self.png)
        file_url = QUrl.fromLocalFile(str(source.resolve())).toString()
        requests = {
            "html": {"html": f'<img src="{file_url}">', "text": ""},
            "uriList": {"uriList": file_url},
            "text": {"text": file_url},
            "downloadUrl": {"downloadUrl": f"image/png\n{file_url}"},
        }

        for name, request in requests.items():
            with self.subTest(reference=name):
                result = self.import_image(request)
                self.assertTrue(result["ok"], result)
                self.assertEqual((self.root / result["image"]).read_bytes(), self.png)

    def test_plain_clipboard_text_is_not_mistaken_for_an_image(self):
        mime = QMimeData()
        mime.setText("普通剪贴板文字，不是图片")
        original_reader = self.bridge._clipboard_mime_data
        self.bridge._clipboard_mime_data = lambda: mime
        try:
            result = self.clipboard_image()
        finally:
            self.bridge._clipboard_mime_data = original_reader

        self.assertFalse(result["ok"], result)
        self.assertIn("error", result)
        self.assertEqual(list(self.root.rglob("images/*")), [])

    def test_import_image_rejects_plain_text_reference(self):
        result = self.import_image({"text": "这只是普通文字"})

        self.assertFalse(result["ok"], result)
        self.assertEqual(list(self.root.rglob("images/*")), [])

    def test_sync_import_reports_remote_reference_needs_async_entry_point(self):
        result = self.import_image({"imageUrl": "http://127.0.0.1:9/reference.png"})

        self.assertFalse(result["ok"], result)
        self.assertIn("error", result)
        self.assertEqual(list(self.root.rglob("images/*")), [])

    def test_remote_image_import_is_asynchronous_and_uses_local_http_fixture(self):
        png = self.png

        class ImageHandler(BaseHTTPRequestHandler):
            def do_GET(handler):
                handler.send_response(200)
                handler.send_header("Content-Type", "image/png")
                handler.send_header("Content-Length", str(len(png)))
                handler.end_headers()
                handler.wfile.write(png)

            def log_message(self, *_args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), ImageHandler)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}/fixture.png"

        loop = QEventLoop()
        results = []
        request_id = "local-http-fixture"

        def imported(received_id, response):
            if received_id == request_id:
                results.append(json.loads(response))
                loop.quit()

        self.bridge.imageImported.connect(imported)
        self.addCleanup(lambda: self.bridge.imageImported.disconnect(imported))
        self.bridge.importImageAsync(request_id, json.dumps({"imageUrl": url}))
        QTimer.singleShot(5000, loop.quit)
        loop.exec()

        self.assertTrue(results, "Qt HTTP import did not emit its completion signal")
        result = results[0]
        self.assertTrue(result["ok"], result)
        self.assertEqual((self.root / result["image"]).read_bytes(), png)

    def test_source_copy_survives_source_removal_with_same_bytes(self):
        source = self.root / "external.png"
        source.write_bytes(self.png)
        result = self.import_image({"sourcePath": str(source)})

        self.assertTrue(result["ok"], result)
        self.assertTrue(result["image"].startswith("images/"))
        saved = self.root / result["image"]
        self.assertEqual(saved.read_bytes(), self.png)
        source.unlink()
        self.assertEqual(saved.read_bytes(), self.png)

    def test_data_url_import_writes_owned_image(self):
        encoded = base64.b64encode(self.png).decode("ascii")
        result = self.import_image({"dataUrl": f"data:image/png;base64,{encoded}"})

        self.assertTrue(result["ok"], result)
        self.assertEqual((self.root / result["image"]).read_bytes(), self.png)

    def test_invalid_image_is_rejected_without_creating_files(self):
        result = self.import_image({"dataUrl": "data:image/png;base64," + base64.b64encode(b"not an image").decode("ascii")})

        self.assertFalse(result["ok"])
        self.assertEqual(list(self.root.rglob("*")), [])

    def test_resource_url_rejects_traversal_and_external_paths(self):
        outside = self.root.parent / (self.root.name + "-outside.png")
        outside.write_bytes(self.png)
        self.addCleanup(lambda: outside.unlink(missing_ok=True))
        for path in ("../outside.png", "images/../outside.png", "images\\..\\outside.png", str(outside)):
            with self.subTest(path=path):
                self.assertEqual(self.bridge.resourceUrl(path), "")

    def test_resource_url_resolves_owned_image(self):
        image_path = self.root / "images" / "owned.png"
        image_path.parent.mkdir()
        image_path.write_bytes(self.png)

        expected = QUrl.fromLocalFile(str(image_path.resolve())).toString()
        self.assertEqual(self.bridge.resourceUrl("images/owned.png"), expected)

    def test_image_payload_serializes_qimage_without_url(self):
        mime = QMimeData()
        mime.setImageData(QImage.fromData(self.png, "PNG"))

        payload = MindMapView._image_payload(mime)
        self.assertIsNotNone(payload)
        self.assertNotIn("sourcePath", payload)
        imported = self.import_image(payload)
        self.assertTrue(imported["ok"], imported)
        self.assertEqual((self.root / imported["image"]).read_bytes(), self.png)

    def test_image_payload_serializes_qpixmap_without_url_and_ignores_text(self):
        mime = QMimeData()
        mime.setImageData(QPixmap.fromImage(QImage.fromData(self.png, "PNG")))
        payload = MindMapView._image_payload(mime)
        self.assertIsNotNone(payload)
        self.assertNotIn("sourcePath", payload)
        self.assertTrue(self.import_image(payload)["ok"])

        text_only = QMimeData()
        text_only.setText("ordinary clipboard text")
        self.assertIsNone(MindMapView._image_payload(text_only))

    def test_virtual_file_image_without_a_path_is_imported(self):
        for kind in ('application/x-qt-windows-mime;value="FileContents";index=0', 'image/png'):
            with self.subTest(kind=kind):
                mime = QMimeData()
                mime.setData(kind, QByteArray(self.png))
                self.assertFalse(mime.hasUrls())
                self.assertTrue(MindMapView._has_image(mime))
                result = self.import_image(MindMapView._image_payload(mime))
                self.assertTrue(result["ok"], result)
                self.assertEqual((self.root / result["image"]).read_bytes(), self.png)
        invalid = QMimeData()
        invalid.setData('application/x-qt-windows-mime;value="FileContents";index=0', QByteArray(b"not image data"))
        self.assertIsNone(MindMapView._image_payload(invalid))


if __name__ == "__main__":
    unittest.main()
