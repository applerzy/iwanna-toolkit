"""Unit tests for ZH/EN/JA localization and UI language switching."""

from __future__ import annotations

import os
from pathlib import Path
import string
import unittest

from iwtoolkit.qt_app import i18n


def _placeholders(template: str) -> set[str]:
    formatter = string.Formatter()
    return {field for _, field, _, _ in formatter.parse(template) if field is not None}


class I18nCatalogTest(unittest.TestCase):
    def tearDown(self):
        i18n.set_lang("zh")

    def test_all_keys_have_zh_en_ja_and_matching_placeholders(self):
        self.assertTrue(i18n._STRINGS)
        for key, entry in i18n._STRINGS.items():
            for code in ("zh", "en", "ja"):
                self.assertIn(code, entry, f"Missing {code} for {key}")
                self.assertTrue(entry[code].strip(), f"Empty {code} for {key}")
            zh_ph = _placeholders(entry["zh"])
            self.assertEqual(zh_ph, _placeholders(entry["en"]), f"Placeholder mismatch in en for {key}")
            self.assertEqual(zh_ph, _placeholders(entry["ja"]), f"Placeholder mismatch in ja for {key}")

    def test_no_unpack_wording_in_zh_ui_strings(self):
        for key, entry in i18n._STRINGS.items():
            self.assertNotIn("拆包", entry["zh"], f"Found 拆包 in {key}")

    def test_tr_supports_key_placeholder_and_lang_switch(self):
        i18n.set_lang("zh")
        self.assertEqual(i18n.tr("live.core_keys_pause", key="P"), "P 暂停 · ")
        self.assertEqual(i18n.tr("action.rooms"), "查看房间")

        i18n.set_lang("en")
        self.assertEqual(i18n.tr("live.core_keys_pause", key="P"), "P Pause · ")
        self.assertEqual(i18n.tr("action.rooms"), "Rooms")

        i18n.set_lang("ja")
        self.assertEqual(i18n.tr("live.core_keys_pause", key="P"), "P 停止 · ")
        self.assertEqual(i18n.tr("action.rooms"), "ルーム閲覧")

    def test_tr_backend_translates_common_status_messages(self):
        yyc = "此游戏使用 YYC 原生编译，没有 VM 字节码，可查看和导出资源。为防止启动闪退，请直接运行原版。"
        acrv = "此游戏含 ACRV 资源，工具无法安全移动它。为防止启动闪退，请直接运行原版。"
        unity = "检测到 Unity 引擎（非 GameMaker）。当前仅做识别提示，暂不支持补丁与拆包。"

        i18n.set_lang("zh")
        self.assertNotIn("拆包", i18n.tr_backend(unity))

        i18n.set_lang("en")
        self.assertIn("YYC", i18n.tr_backend(yyc))
        self.assertIn("ACRV", i18n.tr_backend(acrv))
        self.assertIn("Unity", i18n.tr_backend(unity))

        i18n.set_lang("ja")
        self.assertIn("YYC", i18n.tr_backend(yyc))
        self.assertIn("ACRV", i18n.tr_backend(acrv))
        self.assertIn("Unity", i18n.tr_backend(unity))

    def test_rapid_bindings_round_trip_and_reset(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from iwtoolkit.cheats import InputSettings
        from iwtoolkit.qt_app.trainer_window import InputDialog
        app = QApplication.instance() or QApplication([])
        for language in ("zh", "en", "ja"):
            i18n.set_lang(language)
            keys = InputSettings(shoot_key=88, rapid_toggle_key=84)
            dialog = InputDialog(keys)
            dialog.accept()
            self.assertEqual(dialog.settings, keys)
            dialog.reset()
            dialog.accept()
            self.assertEqual(dialog.settings, InputSettings())
            dialog.deleteLater()
        app.processEvents()

    def test_qt_windows_live_retranslate_across_all_languages(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from iwtoolkit.qt_app.inspector_window import InspectorWindow
        from iwtoolkit.qt_app.saves_window import SavesWindow
        from iwtoolkit.qt_app.splits_window import SplitsWindow
        from iwtoolkit.qt_app.trainer_window import TrainerWindow, _load_user_config, _save_user_config

        app = QApplication.instance() or QApplication([])
        orig_lang = _load_user_config().get("language", "zh")
        try:
            win = TrainerWindow()
            win._saves_win = SavesWindow()
            win._inspector = InspectorWindow()
            win._splits_win = SplitsWindow()
            for code, expected_rooms, expected_insp in (
                ("zh", "查看房间", "i wanna toolkit · 查看房间"),
                ("en", "Rooms", "i wanna toolkit · View Rooms"),
                ("ja", "ルーム閲覧", "i wanna toolkit · ルーム閲覧"),
            ):
                idx = win.cmb_lang.findData(code)
                self.assertGreaterEqual(idx, 0)
                win.cmb_lang.setCurrentIndex(idx)
                app.processEvents()
                self.assertEqual(win.btn_inspector.text(), expected_rooms)
                self.assertEqual(win._inspector.windowTitle(), expected_insp)
            win.close()
        finally:
            _save_user_config({"language": orig_lang})
            i18n.set_lang("zh")

    def test_library_rapid_reviews_overview_switching_and_close_midflight(self):
        """Regression test: rapidly switching Reviews <-> Overview & games while HTTP threads run must never crash."""
        import time
        from unittest.mock import patch
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from iwtoolkit import online
        from iwtoolkit.qt_app.library_widget import UnifiedLibraryWidget

        app = QApplication.instance() or QApplication([])
        games = [
            online.CatalogGame(source="archive", game_id=i, title=f"Game {i}",
                               creators=("Author",), rating=8.5, difficulty=60.0,
                               download_url=f"https://file.fangame-archive.com/Game/{i}.zip",
                               is_direct_download=True)
            for i in range(1, 6)
        ]
        revs = [online.GameReview(1, "Tester", 9.0, 70.0, "Fun!", "2026-12-01")]

        def slow_reviews(title, **_kw):
            time.sleep(0.08)
            return 100, revs

        def slow_detail(gid, **_kw):
            time.sleep(0.08)
            return online.CatalogGame(source="df", game_id=gid, title=f"DF {gid}", reviews=tuple(revs))

        with patch.object(online, "find_df_reviews_by_title", side_effect=slow_reviews), \
             patch.object(online, "fetch_df_detail", side_effect=slow_detail), \
             patch.object(online, "fetch_df_reviews", return_value=revs):
            hub = UnifiedLibraryWidget(Path.cwd() / "output" / "downloads")
            hub.archive_browser._loaded_once = True
            hub.df_browser._loaded_once = True
            hub.archive_browser._on_catalog_loaded(0, games, 5, False)
            hub.df_browser._on_catalog_loaded(0, [online.CatalogGame(source="df", game_id=10 + i, title=f"DF {i}") for i in range(4)], -1, False)

            # Rapidly switch between Reviews <-> Overview and different games while threads are in flight
            for cycle in range(12):
                hub.archive_browser.list_games.setCurrentRow(cycle % len(games))
                hub.archive_browser._switch_detail_tab(1)
                app.processEvents()
                hub.archive_browser._switch_detail_tab(0)
                app.processEvents()
                hub.df_browser.list_games.setCurrentRow(cycle % 4)
                hub.df_browser._switch_detail_tab(1)
                app.processEvents()
                hub.df_browser._switch_detail_tab(0)
                app.processEvents()

            # Close immediately while daemon threads are still in flight (must NOT abort!)
            hub.shutdown()
            hub.close()
            time.sleep(0.12)
            app.processEvents()


if __name__ == "__main__":
    unittest.main()
