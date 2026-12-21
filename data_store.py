"""Versioned user data, kept outside the application source directory."""

import json
import math
import os
from pathlib import Path
import re
import tempfile
from datetime import datetime


SCHEMA_VERSION = 1
_IMAGE_PATH = re.compile(r"images/[A-Za-z0-9_-][A-Za-z0-9._-]*\.[A-Za-z0-9]{1,10}\Z")


class UnsupportedVersion(ValueError):
    pass


def validate_state(state):
    if not isinstance(state, dict) or not isinstance(state.get("nodes"), list):
        raise ValueError("存档缺少气泡列表")
    version = state.get("schemaVersion", 1)
    if not isinstance(version, int) or version < 1:
        raise ValueError("存档版本无效")
    if version > SCHEMA_VERSION:
        raise UnsupportedVersion("存档来自较新版本，请使用新版程序打开，原数据已保留")
    pages = state.get("drawingPages", [])
    if not isinstance(pages, list):
        raise ValueError("绘图页面列表无效")
    page_ids = set()
    card_ids = set()
    for page in pages:
        if not isinstance(page, dict) or not isinstance(page.get("id"), str) or not page["id"]:
            raise ValueError("绘图页面编号无效")
        if page["id"] == "home" or page["id"] in page_ids or page["id"] in card_ids:
            raise ValueError("绘图页面编号重复或占用保留编号")
        page_ids.add(page["id"])
        if not isinstance(page.get("name"), str):
            raise ValueError("绘图页面名称无效")
        if not _finite_number(page.get("createdAt")):
            raise ValueError("绘图页面时间无效")
        cards = page.get("cards")
        if not isinstance(cards, list):
            raise ValueError("绘图卡片列表无效")
        card_width = page.get("cardWidth")
        if "cardWidth" in page and (isinstance(card_width, bool) or not isinstance(card_width, int)
                                    or not 180 <= card_width <= 720):
            raise ValueError("绘图卡片宽度无效")
        page_card_ids = set()
        for card in cards:
            if not isinstance(card, dict) or not isinstance(card.get("id"), str) or not card["id"]:
                raise ValueError("绘图卡片编号无效")
            if card["id"] in card_ids or card["id"] in page_ids:
                raise ValueError("绘图卡片编号重复")
            card_ids.add(card["id"])
            page_card_ids.add(card["id"])
            if not isinstance(card.get("text"), str):
                raise ValueError("绘图卡片文字无效")
            if "link" in card and not isinstance(card["link"], str):
                raise ValueError("绘图卡片链接无效")
            if not _finite_number(card.get("createdAt")):
                raise ValueError("绘图卡片时间无效")
            image = card.get("image")
            if image is not None and (not isinstance(image, str) or not _IMAGE_PATH.fullmatch(image)
                                      or ".." in image):
                raise ValueError("绘图卡片图片路径无效")
            images = card.get("images")
            if "images" in card and (not isinstance(images, list) or any(
                    not isinstance(path, str) or not _IMAGE_PATH.fullmatch(path) or ".." in path
                    for path in images)):
                raise ValueError("绘图卡片图片列表无效")
        selected_card_id = page.get("selectedCardId")
        if selected_card_id is not None and (not isinstance(selected_card_id, str)
                                             or selected_card_id not in page_card_ids):
            raise ValueError("选中卡片编号无效")
    active_page_id = state.get("activePageId", "home")
    if not isinstance(active_page_id, str) or (active_page_id != "home" and active_page_id not in page_ids):
        raise ValueError("当前绘图页面编号无效")
    ids = set()
    for node in state["nodes"]:
        if not isinstance(node, dict) or not isinstance(node.get("id"), str) or not node["id"]:
            raise ValueError("气泡编号无效")
        if node["id"] in ids or not isinstance(node.get("text"), str):
            raise ValueError("气泡编号重复或文字无效")
        ids.add(node["id"])
        for key in ("x", "y", "size", "hue"):
            value = node.get(key)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError(f"气泡的 {key} 无效")
        if node["size"] <= 0:
            raise ValueError("气泡尺寸无效")
        if node.get("parentId") is not None and not isinstance(node["parentId"], str):
            raise ValueError("气泡分支编号无效")
    for node in state["nodes"]:
        if node.get("parentId") is not None and (node["parentId"] not in ids or node["parentId"] == node["id"]):
            raise ValueError("气泡分支关系无效")
    return state


def _finite_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


class MindMapStore:
    def __init__(self, data_root):
        self.data_root = Path(data_root)
        self.path = self.data_root / "mindmap.json"
        self.backup_path = self.data_root / "mindmap.backup.json"
        self.read_error = None

    def _read(self, path):
        return validate_state(json.loads(path.read_text(encoding="utf-8")))

    def load(self):
        self.read_error = None
        errors = []
        for path in (self.path, self.backup_path):
            if not path.exists():
                continue
            try:
                state = self._read(path)
                return {"ok": True, "state": state, "recovered": path == self.backup_path,
                        "path": str(self.path)}
            except UnsupportedVersion as error:
                self.read_error = str(error)
                return {"ok": False, "error": str(error), "path": str(self.path)}
            except (OSError, ValueError) as error:
                errors.append(f"{path.name}: {error}")
        if errors:
            self.read_error = "；".join(errors)
            return {"ok": False, "error": self.read_error, "path": str(self.path)}
        return {"ok": True, "state": None, "path": str(self.path)}

    @staticmethod
    def _atomic_write(path, content):
        descriptor, temporary = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(content.encode("utf-8") if isinstance(content, str) else content)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def save(self, payload):
        try:
            if self.read_error:
                raise ValueError("存档读取失败，已禁止覆盖：" + self.read_error)
            state = validate_state(json.loads(payload))
            state["schemaVersion"] = SCHEMA_VERSION
            content = json.dumps(state, ensure_ascii=False, indent=2, allow_nan=False)
            self.data_root.mkdir(parents=True, exist_ok=True)
            if self.path.exists():
                previous = self.path.read_bytes()
                try:
                    validate_state(json.loads(previous.decode("utf-8")))
                except UnsupportedVersion:
                    raise
                except ValueError:
                    # Keep the damaged original as evidence when recovering a backup.
                    damaged = self.data_root / ("mindmap.corrupt-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".json")
                    self._atomic_write(damaged, previous)
                else:
                    if previous == content.encode("utf-8"):
                        return {"ok": True, "path": str(self.path)}
                    self._atomic_write(self.backup_path, previous)
            self._atomic_write(self.path, content)
            return {"ok": True, "path": str(self.path)}
        except (OSError, ValueError) as error:
            return {"ok": False, "error": str(error), "path": str(self.path)}
