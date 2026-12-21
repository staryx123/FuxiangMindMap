import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from data_store import MindMapStore


def snapshot(text="想法"):
    return {"nodes": [{"id": "root", "text": text, "parentId": None, "x": 230, "y": 280,
                       "size": 140, "hue": 240, "createdAt": 123456789}],
            "theme": "monochrome", "camera": {"x": 22, "y": 33, "scale": 1.2},
            "draft": "未发送文字", "extension": {"keep": True}}


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.store = MindMapStore(Path(self.temporary.name))

    def save(self, state):
        result = self.store.save(json.dumps(state, ensure_ascii=False))
        self.assertTrue(result["ok"], result)

    def test_restart_preserves_content_preferences_and_extensions(self):
        state = snapshot()
        self.save(state)
        loaded = MindMapStore(self.store.data_root).load()["state"]
        self.assertEqual(loaded, {**state, "schemaVersion": 1})

    def test_identical_save_skips_writes_and_observes_external_changes(self):
        self.save(snapshot("第一版"))
        self.save(snapshot("第二版"))
        previous = self.store.path.read_bytes()
        backup = self.store.backup_path.read_bytes()
        with patch.object(self.store, "_atomic_write", wraps=self.store._atomic_write) as write:
            self.save(snapshot("第二版"))
            write.assert_not_called()
        self.assertEqual(self.store.backup_path.read_bytes(), backup)
        external = previous.replace("第二版".encode(), "外部版".encode())
        self.store.path.write_bytes(external)
        with patch.object(self.store, "_atomic_write", wraps=self.store._atomic_write) as write:
            self.save(snapshot("第二版"))
            self.assertEqual(write.call_count, 2)
            self.assertEqual([call.args[0] for call in write.call_args_list],
                             [self.store.backup_path, self.store.path])
        self.assertEqual(self.store.backup_path.read_bytes(), external)
        self.assertEqual(self.store.path.read_bytes(), previous)

    def test_drawing_pages_round_trip_with_legacy_fields_and_extensions(self):
        state = snapshot()
        state["drawingPages"] = [{"id": "page-1", "name": "page", "createdAt": 123456789,
                                  "cards": [{"id": "card-1", "text": "text", "createdAt": 123456790,
                                             "image": "images/01234567-89ab-cdef-0123-456789abcdef.png"}],
                                  "selectedCardId": "card-1", "draft": "draft"}]
        state["activePageId"] = "page-1"
        self.save(state)
        loaded = MindMapStore(self.store.data_root).load()["state"]
        self.assertEqual(loaded, {**state, "schemaVersion": 1})

    def test_multiple_owned_images_and_page_card_width_round_trip(self):
        state = snapshot()
        state["drawingPages"] = [{"id": "page-1", "name": "page", "createdAt": 1,
                                  "cardWidth": 480,
                                  "cards": [{"id": "card-1", "text": "text", "createdAt": 2,
                                             "image": "images/first.png",
                                             "images": ["images/first.png", "images/second.jpg"]}]}]
        self.save(state)
        self.assertEqual(MindMapStore(self.store.data_root).load()["state"],
                         {**state, "schemaVersion": 1})

    def test_bad_images_and_card_width_rejected_without_overwrite(self):
        self.save(snapshot())
        original = self.store.path.read_bytes()
        for field, value in (("images", None), ("images", "images/a.png"), ("images", ["../secret.png"]),
                             ("cardWidth", None), ("cardWidth", True), ("cardWidth", 179), ("cardWidth", 721),
                             ("cardWidth", 240.0), ("cardWidth", "240")):
            state = snapshot()
            page = {"id": "page-1", "name": "page", "createdAt": 1, "cards": []}
            if field == "images":
                page["cards"] = [{"id": "card-1", "text": "text", "createdAt": 2, field: value}]
            else:
                page[field] = value
            state["drawingPages"] = [page]
            with self.subTest(field=field, value=value):
                self.assertFalse(self.store.save(json.dumps(state, ensure_ascii=False))["ok"])
                self.assertEqual(original, self.store.path.read_bytes())

    def test_drawing_page_fields_are_optional_for_legacy_states(self):
        state = snapshot()
        self.save(state)
        self.assertEqual(MindMapStore(self.store.data_root).load()["state"],
                         {**state, "schemaVersion": 1})

    def test_drawing_card_links_round_trip_without_url_validation(self):
        state = snapshot()
        state["drawingPages"] = [{"id": "page-1", "name": "page", "createdAt": 1,
                                  "cards": [{"id": "card-1", "text": "valid", "createdAt": 2,
                                             "link": "https://example.test/image.png"},
                                            {"id": "card-2", "text": "plain text", "createdAt": 3,
                                             "link": "这不是网址"},
                                            {"id": "card-3", "text": "empty", "createdAt": 4,
                                             "link": ""}]}]
        state["activePageId"] = "page-1"
        self.save(state)
        loaded = MindMapStore(self.store.data_root).load()["state"]
        self.assertEqual(loaded, {**state, "schemaVersion": 1})

    def test_non_string_drawing_card_link_is_rejected_without_overwrite(self):
        self.save(snapshot())
        original = self.store.path.read_bytes()
        invalid = snapshot()
        invalid["drawingPages"] = [{"id": "page-1", "name": "page", "createdAt": 1,
                                    "cards": [{"id": "card-1", "text": "text", "createdAt": 2,
                                               "link": None}]}]
        result = self.store.save(json.dumps(invalid, ensure_ascii=False))
        self.assertFalse(result["ok"])
        self.assertEqual(original, self.store.path.read_bytes())

    def test_invalid_drawing_page_references_and_image_paths_are_rejected(self):
        invalid_states = []
        duplicate = snapshot()
        duplicate["drawingPages"] = [{"id": "page-1", "name": "one", "createdAt": 1, "cards": []},
                                     {"id": "page-1", "name": "two", "createdAt": 2, "cards": []}]
        invalid_states.append(duplicate)
        bad_time = snapshot()
        bad_time["drawingPages"] = [{"id": "page-1", "name": "page", "createdAt": float("nan"), "cards": []}]
        invalid_states.append(bad_time)
        bad_cards = snapshot()
        bad_cards["drawingPages"] = [{"id": "page-1", "name": "page", "createdAt": 1, "cards": None}]
        invalid_states.append(bad_cards)
        bad_active = snapshot()
        bad_active["drawingPages"] = [{"id": "page-1", "name": "page", "createdAt": 1, "cards": []}]
        bad_active["activePageId"] = "missing"
        invalid_states.append(bad_active)
        bad_selection = snapshot()
        bad_selection["drawingPages"] = [{"id": "page-1", "name": "page", "createdAt": 1,
                                           "cards": [], "selectedCardId": "missing"}]
        invalid_states.append(bad_selection)
        for unsafe_image in ("../secret.png", "images/../../secret.png", "images\\secret.png",
                             "file:///secret.png", "https://example.test/image.png", "/images/a.png"):
            bad_image = snapshot()
            bad_image["drawingPages"] = [{"id": "page-1", "name": "page", "createdAt": 1,
                                           "cards": [{"id": "card-1", "text": "text", "createdAt": 2,
                                                      "image": unsafe_image}]}]
            invalid_states.append(bad_image)
        for state in invalid_states:
            with self.subTest(state=state):
                self.assertFalse(self.store.save(json.dumps(state, ensure_ascii=False))["ok"])

    def test_backup_recovers_and_preserves_damaged_original(self):
        self.save(snapshot("第一版"))
        self.save(snapshot("第二版"))
        self.store.path.write_text("broken JSON", encoding="utf-8")
        result = self.store.load()
        self.assertTrue(result["recovered"])
        self.assertEqual(result["state"]["nodes"][0]["text"], "第一版")
        self.save(result["state"])
        self.assertEqual(len(list(self.store.data_root.glob("mindmap.corrupt-*.json"))), 1)
        self.assertTrue(self.store.load()["ok"])

    def test_invalid_input_does_not_overwrite_valid_file(self):
        self.save(snapshot())
        original = self.store.path.read_bytes()
        invalid = snapshot()
        invalid["nodes"][0]["x"] = "invalid"
        self.assertFalse(self.store.save(json.dumps(invalid))["ok"])
        self.assertEqual(original, self.store.path.read_bytes())

    def test_non_utf8_damage_can_recover_from_backup(self):
        self.save(snapshot("备份"))
        self.save(snapshot("主档"))
        self.store.path.write_bytes(b"\xff\xfe\x00damaged")
        result = self.store.load()
        self.assertTrue(result["recovered"])
        self.save(result["state"])
        self.assertEqual(self.store.load()["state"]["nodes"][0]["text"], "备份")

    def test_corrupt_all_files_blocks_empty_overwrite(self):
        self.store.path.write_text("broken JSON", encoding="utf-8")
        self.assertFalse(self.store.load()["ok"])
        self.assertFalse(self.store.save('{"nodes": []}')["ok"])
        self.assertEqual(self.store.path.read_text(encoding="utf-8"), "broken JSON")

    def test_newer_schema_blocks_downgrade(self):
        self.save(snapshot())
        newer = {**snapshot(), "schemaVersion": 2}
        self.store.path.write_text(json.dumps(newer), encoding="utf-8")
        self.assertFalse(self.store.load()["ok"])
        self.assertFalse(self.store.save('{"nodes": []}')["ok"])
        self.assertEqual(json.loads(self.store.path.read_text(encoding="utf-8")), newer)

    def test_failed_atomic_replace_keeps_last_snapshot(self):
        self.save(snapshot("原存档"))
        original = self.store.path.read_bytes()
        with patch("data_store.os.replace", side_effect=OSError("disk failure")):
            self.assertFalse(self.store.save(json.dumps(snapshot("新存档")))["ok"])
        self.assertEqual(original, self.store.path.read_bytes())
        self.assertFalse(list(self.store.data_root.glob("*.tmp")))


if __name__ == "__main__":
    unittest.main()
