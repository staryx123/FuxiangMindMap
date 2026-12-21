from pathlib import Path
import base64
import binascii
import ipaddress
import json
import os
import re
import sys
import threading
import unicodedata
from urllib.parse import urlsplit, urlunsplit
import uuid

# Choose a complete program before importing its local modules. Keep the original
# launcher and gallery in place, even when the new version comes from the cache.
if __name__ == "__main__":
    import runpy
    from updater import select_runtime, update_cache_dir

    install_dir = Path(__file__).resolve().parent
    runtime = select_runtime(install_dir, update_cache_dir())
    if runtime != install_dir:
        sys.path.insert(0, str(runtime))
        sys.modules.pop("updater", None)
        release = runpy.run_path(str(runtime / "app.pyw"), run_name="fuxiang_release")
        release["main"](install_dir)
        raise SystemExit

from PySide6.QtCore import QBuffer, QByteArray, QEvent, QIODevice, QObject, QPoint, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QImage, QImageReader, QKeySequence
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox

from data_store import MindMapStore
from image_transfer import image_reference, mime_reference


_URL_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_DNS_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")


def normalize_web_link(value):
    if not isinstance(value, str) or any(unicodedata.category(char) == "Cc" for char in value):
        return None
    value = value.strip()
    if not value or "\\" in value or any(char.isspace() for char in value):
        return None
    if value.startswith("//"):
        return None
    if value[:7].lower() == "http://" or value[:8].lower() == "https://":
        candidate = value
    else:
        if _URL_SCHEME.match(value):
            return None
        candidate = "https://" + value
    try:
        parts = urlsplit(candidate)
        if parts.scheme.lower() not in {"http", "https"} or not parts.netloc:
            return None
        if parts.username is not None or parts.password is not None or "@" in parts.netloc:
            return None
        if parts.netloc.endswith(":"):
            return None
        port = parts.port
        if port is not None and not 1 <= port <= 65535:
            return None
        hostname = parts.hostname
        if not hostname:
            return None
        if hostname.lower() != "localhost":
            try:
                ipaddress.ip_address(hostname)
            except ValueError:
                if re.fullmatch(r"[0-9.]+", hostname):
                    return None
                ascii_host = hostname.encode("idna").decode("ascii").lower()
                domain = ascii_host[:-1] if ascii_host.endswith(".") else ascii_host
                if len(domain) > 253 or domain.endswith("."):
                    return None
                labels = domain.split(".")
                if len(labels) < 2 or any(not _DNS_LABEL.fullmatch(label) for label in labels):
                    return None
                if not any(char.isalpha() for char in labels[-1]):
                    return None
    except (UnicodeError, ValueError):
        return None
    return urlunsplit((parts.scheme.lower(), parts.netloc, parts.path, parts.query, parts.fragment))


class StorageBridge(QObject):
    imageImported = Signal(str, str)
    IMAGE_FORMATS = {"png", "jpeg", "jpg", "webp", "bmp", "gif"}
    MAX_IMAGE_BYTES = 50 * 1024 * 1024

    def __init__(self, store, parent=None):
        super().__init__(parent)
        self.store = store
        self.network = QNetworkAccessManager(self)
        self._downloads = {}

    @staticmethod
    def _clipboard_mime_data():
        return QApplication.clipboard().mimeData()

    @Slot(result=str)
    def clipboardImage(self):
        try:
            payload = MindMapView._image_payloads(self._clipboard_mime_data())
            if not payload:
                raise ValueError("剪贴板中没有可读取的图片，请先复制图片")
            result = {"ok": True, "payload": payload[0] if len(payload) == 1 else payload}
        except (OSError, ValueError, TypeError, AttributeError) as error:
            result = {"ok": False, "error": str(error)}
        return json.dumps(result, ensure_ascii=False)

    @Slot(result=str)
    def loadState(self):
        return json.dumps(self.store.load(), ensure_ascii=False)

    @Slot(str, result=str)
    def saveState(self, payload):
        return json.dumps(self.store.save(payload), ensure_ascii=False)

    @Slot(str, result=bool)
    def openWebLink(self, value):
        normalized = normalize_web_link(value)
        if normalized is None:
            return False
        return bool(QDesktopServices.openUrl(QUrl(normalized)))

    @Slot(str, result=str)
    def resourceUrl(self, relative_path):
        path = Path(relative_path)
        if path.is_absolute() or len(path.parts) != 2 or path.parts[0] != "images" or ".." in path.parts:
            return ""
        target = (self.store.data_root / path).resolve()
        if target.parent != (self.store.data_root / "images").resolve():
            return ""
        return QUrl.fromLocalFile(str(target)).toString() if target.is_file() else ""

    @Slot(str, result=str)
    def importImage(self, payload):
        try:
            request = image_reference(json.loads(payload))
            if request.get("imageUrl"):
                raise ValueError("网络图片需要使用异步导入入口")
            if request.get("sourcePath"):
                source = Path(request["sourcePath"])
                if not source.is_absolute() or not source.is_file():
                    raise ValueError("找不到拖入的图片文件")
                if source.stat().st_size > self.MAX_IMAGE_BYTES:
                    raise ValueError("图片过大，请使用小于 50 MB 的图片")
                content = source.read_bytes()
            else:
                header, encoded = request.get("dataUrl", "").split(",", 1)
                if not header.startswith("data:image/") or not header.endswith(";base64"):
                    raise ValueError("请拖入图片文件")
                if len(encoded) > self.MAX_IMAGE_BYTES * 4 // 3 + 4:
                    raise ValueError("图片过大，请使用小于 50 MB 的图片")
                content = base64.b64decode(encoded, validate=True)
            if not content or len(content) > self.MAX_IMAGE_BYTES:
                raise ValueError("图片为空或超过 50 MB")
            buffer = QBuffer()
            buffer.setData(QByteArray(content))
            buffer.open(QIODevice.ReadOnly)
            reader = QImageReader(buffer)
            image_format = bytes(reader.format()).decode("ascii").lower()
            size = reader.size()
            if image_format not in self.IMAGE_FORMATS or not reader.canRead():
                raise ValueError("图片格式不支持，请使用 PNG、JPG、WebP、BMP 或 GIF")
            if size.width() <= 0 or size.height() <= 0 or size.width() * size.height() > 40000000:
                raise ValueError("图片尺寸无效或过大，请先缩小图片")
            if reader.read().isNull():
                raise ValueError("图片损坏，无法读取")
            extension = "jpg" if image_format == "jpeg" else image_format
            relative_path = f"images/{uuid.uuid4().hex}.{extension}"
            target = self.store.data_root / relative_path
            target.parent.mkdir(parents=True, exist_ok=True)
            self.store._atomic_write(target, content)
            result = {"ok": True, "image": relative_path, "url": QUrl.fromLocalFile(str(target)).toString()}
        except (OSError, ValueError, TypeError, AttributeError, binascii.Error) as error:
            result = {"ok": False, "error": str(error)}
        return json.dumps(result, ensure_ascii=False)

    @Slot(str, str)
    def importImageAsync(self, request_id, payload):
        try:
            request = image_reference(json.loads(payload))
            if not request.get("imageUrl"):
                self.imageImported.emit(request_id, self.importImage(json.dumps(request, ensure_ascii=False)))
                return
            network_request = QNetworkRequest(QUrl(request["imageUrl"]))
            network_request.setRawHeader(b"User-Agent", b"FuxiangMindMap/1.0")
            network_request.setTransferTimeout(15000)
            reply = self.network.get(network_request)
            transfer = {"data": bytearray(), "error": ""}
            timer = QTimer(reply)
            timer.setSingleShot(True)
            self._downloads[request_id] = reply

            def abort(message):
                if not transfer["error"]:
                    transfer["error"] = message
                    reply.abort()

            def read_chunk():
                transfer["data"].extend(bytes(reply.readAll()))
                if len(transfer["data"]) > self.MAX_IMAGE_BYTES:
                    abort("图片超过 50 MB，已停止获取")

            def finished():
                timer.stop()
                read_chunk()
                if transfer["error"]:
                    result = {"ok": False, "error": transfer["error"]}
                elif reply.error() != QNetworkReply.NoError:
                    result = {"ok": False, "error": "无法获取来源图片，请在来源中使用“复制图片”后粘贴"}
                else:
                    encoded = base64.b64encode(transfer["data"]).decode("ascii")
                    result = json.loads(self.importImage(json.dumps({"dataUrl": "data:image/png;base64," + encoded})))
                self._downloads.pop(request_id, None)
                self.imageImported.emit(request_id, json.dumps(result, ensure_ascii=False))
                reply.deleteLater()

            reply.readyRead.connect(read_chunk)
            reply.downloadProgress.connect(lambda received, total: abort("图片超过 50 MB，已停止获取") if max(received, total) > self.MAX_IMAGE_BYTES else None)
            reply.finished.connect(finished)
            timer.timeout.connect(lambda: abort("获取图片超时，请使用复制图片后粘贴"))
            timer.start(15000)
        except (OSError, ValueError, TypeError, AttributeError) as error:
            self.imageImported.emit(request_id, json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))


class MindMapPage(QWebEnginePage):
    def javaScriptConfirm(self, origin, message):
        dialog = QMessageBox(QMessageBox.Warning, "确认删除", message,
                             QMessageBox.Yes | QMessageBox.Cancel, self.parent())
        dialog.setTextFormat(Qt.PlainText)
        dialog.button(QMessageBox.Yes).setText("删除")
        dialog.button(QMessageBox.Cancel).setText("取消")
        dialog.setDefaultButton(QMessageBox.Cancel)
        return dialog.exec() == QMessageBox.Yes

    def acceptNavigationRequest(self, url, navigation_type, is_main_frame):
        if not is_main_frame or url.toString() == "about:blank":
            return True
        return url.isLocalFile() and Path(url.toLocalFile()).resolve() == Path(__file__).resolve().with_name("index.html")


class MindMapView(QWebEngineView):
    """Import file drops and raw chat/clipboard images without navigating away."""

    @staticmethod
    def _image_paths(mime):
        return [url.toLocalFile() for url in mime.urls()
                if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() in MindMapWindow.IMAGE_EXTENSIONS]

    @staticmethod
    def _image_formats(mime):
        # Windows virtual files: https://doc.qt.io/qt-6/qmimedata.html#platform-specific-mime-types
        formats = mime.formats()
        return [kind for kind in formats if kind.startswith("image/") or 'value="FileContents"' in kind]

    @staticmethod
    def _has_image(mime):
        if MindMapView._image_paths(mime) or mime.hasImage() or MindMapView._image_formats(mime):
            return True
        try:
            return bool(mime_reference(mime))
        except (ValueError, TypeError):
            return False

    @staticmethod
    def _image_payloads(mime):
        paths = MindMapView._image_paths(mime)
        if paths:
            return [{"sourcePath": path} for path in paths]
        payload = MindMapView._image_payload(mime)
        return [payload] if payload is not None else []

    @staticmethod
    def _image_payload(mime):
        paths = MindMapView._image_paths(mime)
        if paths:
            return {"sourcePath": paths[0]}
        if not mime.hasImage():
            for kind in MindMapView._image_formats(mime):
                encoded_image = mime.data(kind)
                if not encoded_image or encoded_image.size() > StorageBridge.MAX_IMAGE_BYTES:
                    continue
                buffer = QBuffer()
                buffer.setData(encoded_image)
                buffer.open(QIODevice.ReadOnly)
                image_format = bytes(QImageReader(buffer).format()).decode("ascii").lower()
                if image_format in StorageBridge.IMAGE_FORMATS:
                    data = bytes(encoded_image.toBase64()).decode("ascii")
                    return {"dataUrl": f"data:image/{image_format};base64,{data}"}
            try:
                return mime_reference(mime)
            except (ValueError, TypeError):
                return None
        data = mime.imageData()
        image = data.toImage() if hasattr(data, "toImage") else QImage(data)
        if image.isNull() or image.width() * image.height() > 40000000:
            return None
        buffer = QBuffer()
        buffer.open(QIODevice.WriteOnly)
        if not image.save(buffer, "PNG"):
            return None
        return {"dataUrl": "data:image/png;base64," + bytes(buffer.data().toBase64()).decode("ascii")}

    @staticmethod
    def _clipboard_mime_data():
        return QApplication.clipboard().mimeData()

    def _install_clipboard_filter(self):
        proxy = self.focusProxy()
        if proxy is not None:
            proxy.installEventFilter(self)

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self._install_clipboard_filter)

    def _paste_image(self, event):
        if not event.matches(QKeySequence.Paste):
            return False
        mime = self._clipboard_mime_data()
        payload = self._image_payloads(mime)
        if not payload:
            return False
        request = json.dumps(payload, ensure_ascii=False)
        clipboard_text = json.dumps(mime.text() if mime.hasText() else "", ensure_ascii=False)
        self.page().runJavaScript(
            f"window.receiveNativeClipboardImage?.({request}, {clipboard_text})"
        )
        event.accept()
        return True

    def eventFilter(self, watched, event):
        if event.type() == QEvent.KeyPress and self._paste_image(event):
            return True
        if watched is self.focusProxy() and event.type() in (QEvent.DragEnter, QEvent.DragMove, QEvent.Drop, QEvent.DragLeave):
            if event.type() == QEvent.DragLeave:
                self.page().runJavaScript("window.previewImageDrop?.(-1, -1)")
                event.accept()
                return True
            point = watched.mapTo(self, QPoint(round(event.position().x()), round(event.position().y())))
            event.setDropAction(Qt.CopyAction)
            event.accept()
            if event.type() == QEvent.Drop:
                self._deliver_drop(event.mimeData(), point.x(), point.y())
            else:
                self.page().runJavaScript(f"window.previewImageDrop?.({point.x()}, {point.y()})")
            return True
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event):
        if not self._paste_image(event):
            super().keyPressEvent(event)

    def _preview_drop(self, event):
        position = event.position()
        self.page().runJavaScript(f"window.previewImageDrop?.({position.x()}, {position.y()})")

    def dragEnterEvent(self, event):
        if self._has_image(event.mimeData()):
            event.setDropAction(Qt.CopyAction)
            event.accept()
            self._preview_drop(event)
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if self._has_image(event.mimeData()):
            event.setDropAction(Qt.CopyAction)
            event.accept()
            self._preview_drop(event)
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self.page().runJavaScript("window.previewImageDrop?.(-1, -1)")
        event.accept()

    def dropEvent(self, event):
        event.setDropAction(Qt.CopyAction)
        event.accept()
        self._deliver_drop(event.mimeData(), event.position().x(), event.position().y())

    def _deliver_drop(self, mime, x, y):
        try:
            payload = self._image_payloads(mime)
            if not payload:
                raise ValueError("来源没有可读取的图片，请先复制图片，再在框内右键粘贴")
            request = json.dumps(payload, ensure_ascii=False)
            self.page().runJavaScript(f"window.receiveNativeImageDrop?.({request}, {x}, {y})")
        except (OSError, ValueError, TypeError, AttributeError) as error:
            message = json.dumps(str(error), ensure_ascii=False)
            self.page().runJavaScript(f"window.showImageImportError?.({message})")


class MindMapWindow(QMainWindow):
    IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif"}
    update_ready = Signal(str)

    def __init__(self, data_root=None, gallery_root=None):
        super().__init__()
        self.version = Path(__file__).with_name("VERSION").read_text(encoding="utf-8").strip()
        self.setWindowTitle(f"浮想 · 气泡思维导图  ·  v{self.version}")
        self.setMinimumSize(900, 620)

        data_root = Path(data_root) if data_root is not None else Path(os.environ.get("LOCALAPPDATA", Path.home())) / "FuxiangMindMap"
        data_root.mkdir(parents=True, exist_ok=True)
        self.store = MindMapStore(data_root)
        self._close_ready = False
        self._closing = False

        # A named profile persists the old browser cache as a migration source.
        self.profile = QWebEngineProfile("Fuxiang", self)
        self.profile.setPersistentStoragePath(str(data_root / "storage"))
        self.profile.setCachePath(str(data_root / "cache"))

        self.view = MindMapView(self)
        self.view.setAcceptDrops(True)
        self.view.setPage(MindMapPage(self.profile, self.view))
        self.view.loadFinished.connect(lambda _: self.view._install_clipboard_filter())
        self.channel = QWebChannel(self.view.page())
        self.bridge = StorageBridge(self.store, self.channel)
        self.channel.registerObject("mindMapStorage", self.bridge)
        self.view.page().setWebChannel(self.channel)
        self.view.settings().setAttribute(QWebEngineSettings.FullScreenSupportEnabled, True)
        self.view.settings().setAttribute(QWebEngineSettings.LocalContentCanAccessFileUrls, True)
        self.view.page().fullScreenRequested.connect(self._handle_fullscreen)
        self.view.setContextMenuPolicy(Qt.NoContextMenu)
        self.setCentralWidget(self.view)

        page_path = Path(__file__).resolve().with_name("index.html")
        self.gallery_dir = (gallery_root or page_path.parent) / "图库"
        try:
            self.gallery_dir.mkdir(exist_ok=True)
        except OSError:
            pass  # Read-only installations can still use the built-in backgrounds.
        self.view.loadFinished.connect(lambda loaded: self._sync_gallery() if loaded else None)
        self.view.setUrl(QUrl.fromLocalFile(str(page_path)))

    def closeEvent(self, event):
        if self._close_ready:
            event.accept()
            return
        event.ignore()
        if self._closing:
            return
        self._closing = True
        self._request_close_snapshot()

    def _request_close_snapshot(self):
        self.view.page().runJavaScript(
            "JSON.stringify({pending: window.hasPendingImageImports?.() || false, "
            "state: window.serializeMindMapState ? window.serializeMindMapState() : null})", self._receive_close_snapshot
        )

    def _receive_close_snapshot(self, response):
        snapshot = json.loads(response) if isinstance(response, str) else {}
        if snapshot.get("pending"):
            QTimer.singleShot(80, self._request_close_snapshot)
        else:
            self._save_before_close(snapshot.get("state"))

    def _save_before_close(self, payload):
        if isinstance(payload, str):
            result = self.store.save(payload)
            if not result["ok"]:
                choice = QMessageBox.warning(
                    self, "保存失败", "数据尚未保存：" + result["error"] + "\n可重试，或取消关闭后继续编辑。",
                    QMessageBox.Retry | QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Cancel,
                )
                self._closing = False
                if choice == QMessageBox.Retry:
                    self.close()
                elif choice == QMessageBox.Discard:
                    self._close_ready = True
                    self.close()
                return
        self._close_ready = True
        self.close()

    def _sync_gallery(self):
        if not self.gallery_dir.is_dir():
            return
        files = sorted(
            (path for path in self.gallery_dir.iterdir() if path.is_file() and path.suffix.lower() in self.IMAGE_EXTENSIONS),
            key=lambda path: path.name.casefold(),
        )
        urls = [QUrl.fromLocalFile(str(path.resolve())).toString() for path in files]
        self.view.page().runJavaScript(f"window.setGalleryImages({json.dumps(urls, ensure_ascii=False)})")

    def _handle_fullscreen(self, request):
        request.accept()
        if request.toggleOn():
            self.showFullScreen()
        else:
            self.showMaximized()


    @Slot(str)
    def _show_update(self, version):
        self.setWindowTitle(f"浮想 · 气泡思维导图  ·  v{self.version}  ·  v{version} 已下载，重启后生效")

    def start_updates(self, install_dir):
        from updater import check_for_update, update_cache_dir

        def check():
            try:
                version = check_for_update(install_dir, update_cache_dir())
                if version:
                    self.update_ready.emit(version)
            except Exception as exc:
                # No network, rate limiting, or a bad package must never block editing or closing.
                if sys.stderr:
                    print(f"未能检查更新：{exc}", file=sys.stderr)

        def start_check():
            threading.Thread(target=check, name="FuxiangUpdate", daemon=True).start()

        self.update_ready.connect(self._show_update)
        self.update_timer = QTimer(self)
        self.update_timer.timeout.connect(start_check)
        self.update_timer.start(6 * 60 * 60 * 1000)
        start_check()


def main(install_dir=None):
    app = QApplication(sys.argv)
    app.setApplicationName("浮想")
    app.setOrganizationName("Fuxiang")
    app.setStyle("Fusion")
    app.setPalette(app.palette())

    install_dir = install_dir or Path(__file__).resolve().parent
    # PyInstaller keeps the web resources and version inside _internal. The
    # optional wallpaper folder stays beside the EXE across cached updates.
    gallery_root = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else install_dir
    window = MindMapWindow(gallery_root=gallery_root)
    window.showMaximized()
    window.start_updates(install_dir)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
