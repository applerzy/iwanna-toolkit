"""Offline tests for online catalogs, downloads, and archive handling."""

from dataclasses import FrozenInstanceError
from io import BytesIO
from pathlib import Path
from threading import Event
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch
import json
import stat
import tarfile
import tempfile
import unittest
import zipfile

from iwtoolkit import online


def _response(data, **headers):
    response = BytesIO(data)
    response.headers = headers
    return response


def _json_response(payload):
    return _response(json.dumps(payload).encode())


def _zip(items):
    output = BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for name, data in items:
            archive.writestr(name, data)
    return output.getvalue()


def _archive_item(game_id=1, title="Test Game", url="https://files.example/game.zip"):
    return {"id": game_id, "title": title, "url": url}


class CatalogTests(unittest.TestCase):
    def setUp(self):
        request = patch.object(online, "urlopen", side_effect=AssertionError("Unmocked HTTP request"))
        self.request = request.start()
        self.addCleanup(request.stop)

    def respond(self, payload):
        self.request.side_effect = None
        self.request.return_value = _json_response(payload)

    def test_direct_url_and_windows_folder_sanitization(self):
        for url in (
            "https://file.fangame-archive.com/id/123",
            "https://cdn.example.invalid/payload.ZIP?token=1",
            "https://www.dropbox.com/s/example/payload.zip?dl=1",
        ):
            with self.subTest(url=url):
                self.assertTrue(online.is_direct_download_url(url))
        for url in (
            "file:///payload.zip", "https:///payload.zip", "https://example.invalid/?file=x.zip",
            "https://drive.google.com/file/x.zip", "https://www.mediafire.com/file/x.zip",
            "https://mega.nz/file/x.zip", "https://www.dropbox.com/s/x.zip?dl=0",
        ):
            with self.subTest(url=url):
                self.assertFalse(online.is_direct_download_url(url))
        self.assertEqual(online.sanitize_folder_name('  a/b:c*?\t .'), "abc")
        self.assertEqual(online.sanitize_folder_name("CON.txt"), "_CON.txt")
        self.assertEqual(online.sanitize_folder_name("LPT²"), "_LPT²")
        self.assertEqual(online.sanitize_folder_name(" .. ", 15), "game_15")
        self.assertEqual(online.sanitize_folder_name("a" + "😀" * 40), "a" + "😀" * 39)

    def test_df_search_maps_query_pagination_and_game_fields(self):
        self.respond([
            {"id": "9", "name": "Game", "author": ["Mia", "JC"], "rating": "87.56",
             "difficulty": "72.24", "rating_count": "19", "dateCreated": "2024-09-10T12:00:00",
             "url": " https://example.invalid/game.exe "},
            {"id": 10, "author": "K", "rating": "NaN", "difficulty": 101},
        ])
        games, more = online.search_df(query=" Test Game ", author=" M ", tag="needle", sort="name",
                                       page=-1, limit=2, timeout=8)
        request = self.request.call_args.args[0]
        uri = urlsplit(request.full_url)
        self.assertEqual((uri.netloc, uri.path), ("api.delicious-fruit.com", "/games"))
        self.assertEqual(parse_qs(uri.query), {
            "limit": ["2"], "page": ["0"], "name": ["Test Game"], "author": ["M"],
            "tags": ["needle"], "orderCol": ["name"], "orderDir": ["ASC"],
        })
        self.assertEqual(self.request.call_args.kwargs, {"timeout": 8})
        self.assertTrue(more)
        self.assertEqual(games[0], online.CatalogGame(
            "df", 9, "Game", ("Mia", "JC"), 8.76, 72.2, 19, "2024-09-10",
            download_url="https://example.invalid/game.exe",
            page_url="https://delicious-fruit.com/ratings/game_details.php?id=9", is_direct_download=True,
        ))
        self.assertEqual(games[1].creators, ("K",))
        self.assertIsNone(games[1].rating)
        self.assertIsNone(games[1].difficulty)
        with self.assertRaises(FrozenInstanceError):
            games[1].title = "Changed"

    def test_df_detail_parses_composite_response_and_approved_screenshots(self):
        self.respond({
            "game": {"id": 14, "name": "Detail", "date_created": "2020-12-03T00:00:00"},
            "ratings": {"rating": "90", "difficulty": 22.56, "rating_count": 17},
            "tags": [{"name": "needle"}, "short", {}, None],
            "owner_bio": "Description",
            "screenshots": [
                {"approved": 1, "url": "https://images.invalid/1.jpg", "deleted": "0"},
                {"approved": "true", "filename": "2.jpg"},
                {"approved": 0, "url": "https://images.invalid/3.jpg"},
                {"approved": True, "deleted": True, "url": "https://images.invalid/4.jpg"},
                {"approved": True, "url": "file:///5.jpg"}, {"approved": True}, None,
            ],
        })
        game = online.fetch_df_detail(14)
        self.assertTrue(self.request.call_args.args[0].full_url.endswith("/composite/games/14/all"))
        self.assertEqual((game.rating, game.difficulty, game.rating_count), (9.0, 22.6, 17))
        self.assertEqual((game.tags, game.description), (("needle", "short"), "Description"))
        self.assertEqual(game.screenshot_urls,
                         ("https://images.invalid/1.jpg", "https://delicious-fruit.com/screenshots/2.jpg"))

    def test_df_detail_rating_rows_fill_missing_summary(self):
        self.respond({
            "game": {"id": 15, "name": "Detail", "rating": 85},
            "ratings": [{"rating": 90, "difficulty": 40}, {"rating": "80", "difficulty": 60},
                        {"rating": None, "difficulty": "invalid"}, None],
        })
        game = online.fetch_df_detail(15)
        self.assertEqual((game.rating, game.difficulty, game.rating_count), (8.5, 50.0, 2))

    def test_archive_normalization_direct_filter_and_total(self):
        rows = [_archive_item(1, url="https://drive.google.com/example"),
                {**_archive_item(2), "creator": "A, B; Unknown", "rating": "6.78", "difficulty": "30",
                 "rating_count": "4", "release_date": "2025-08-28T00:00:00", "engine": " GM8 ",
                 "tags": ["needle", "", 3], "file_size": "120"},
                _archive_item(3)]
        self.respond({"games": rows, "total": 21095})
        games, total = online.search_archive(query="game", tag="needle", sort="unknown",
                                             offset=-1, limit=1, direct_only=True)
        self.assertEqual(total, 21095)
        self.assertEqual(games, [online.CatalogGame(
            "archive", 2, "Test Game", ("A", "B"), 6.78, 30.0, 4, "2025-08-28", "GM8", ("needle", "3"),
            "https://files.example/game.zip", "https://fangame-archive.com/?game=2", 120,
            is_direct_download=True,
        )])
        request = urlsplit(self.request.call_args.args[0].full_url)
        self.assertEqual((request.netloc, request.path), ("fangame-archive.com", "/api/all"))
        self.assertEqual(parse_qs(request.query), {"q": ["game"], "tag": ["needle"], "sort": ["rating"],
                                                  "offset": ["0"], "limit": ["3"]})

    def test_random_and_archive_mirror_prefer_exact_direct_match(self):
        self.respond({"games": [_archive_item()]})
        self.assertEqual([game.game_id for game in online.random_archive(count=8)], [1])
        self.assertTrue(self.request.call_args.args[0].full_url.endswith("/api/random?count=8"))

        extended = _archive_item(2, "Test Game II")
        exact = _archive_item(3, "test game!")
        indirect = _archive_item(4, "Test Game", "https://mega.nz/something")
        self.respond([extended, indirect, exact])
        self.assertEqual(online.find_archive_mirror("TEST GAME").game_id, 3)
        self.respond([extended, indirect])
        self.assertIsNone(online.find_archive_mirror("Lost Kingdom"))
        self.respond([_archive_item(6, "Test Game Adventure II")])
        self.assertEqual(online.find_archive_mirror("Test Game Adventure").game_id, 6)

    def test_catalog_http_and_payload_errors(self):
        self.request.side_effect = URLError("offline")
        with self.assertRaisesRegex(online.OnlineError, "offline"):
            online.search_df()
        self.respond({"games": [{"name": "no id"}]})
        with self.assertRaises(online.OnlineError):
            online.search_df()
        self.respond({"unexpected": True})
        with self.assertRaises(online.OnlineError):
            online.random_archive()

    def test_image_limit_header_and_actual_size(self):
        self.request.side_effect = None
        self.request.return_value = _response(b"1234", **{"Content-Length": "4"})
        self.assertEqual(online.fetch_image_bytes("https://images.invalid/ok", max_bytes=4), b"1234")
        self.request.return_value = _response(b"12345")
        with self.assertRaisesRegex(online.OnlineError, "size limit"):
            online.fetch_image_bytes("https://images.invalid/chunked", max_bytes=4)
        response = _response(b"12345", **{"Content-Length": "5"})
        self.request.return_value = response
        with patch.object(response, "read", wraps=response.read) as read:
            with self.assertRaisesRegex(online.OnlineError, "size limit"):
                online.fetch_image_bytes("https://images.invalid/oversized", max_bytes=4)
        read.assert_not_called()


class GameDownloadTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.http = self.enterContext(patch.object(online, "urlopen", side_effect=AssertionError("Unmocked HTTP")))
        self.url = "https://files.invalid/download"

    def download(self, data, folder="Game", *, headers=None, **kwargs):
        self.http.side_effect = None
        self.http.return_value = _response(data, **(headers or {}))
        return online.download_and_extract(self.url, self.root, folder, **kwargs)

    def test_zip_progress_same_name_flatten_and_main_detection(self):
        data = _zip([("Game/Game.exe", b"MZgame"), ("Game/data.win", b"data"),
                     ("Game/setup.exe", b"MZ" * 100)])
        calls = []
        result = self.download(data, headers={"Content-Length": str(len(data))},
                               progress_cb=lambda *args: calls.append(args))
        self.assertEqual(result, online.DownloadResult(None, self.root / "Game",
                                                       self.root / "Game" / "Game.exe", True))
        self.assertEqual(result.primary_game_path.read_bytes(), b"MZgame")
        self.assertEqual(calls[0][:2], (len(data), len(data)))
        self.assertGreater(calls[0][2], 0)
        self.assertEqual([call[3] for call in calls], ["downloading", "extracting"])
        self.assertEqual(list(self.root.iterdir()), [result.extract_dir])

    def test_exe_prefers_content_disposition_and_existing_folder_survives(self):
        original = self.root / "Game"
        original.mkdir()
        (original / "keep").write_text("untouched")
        result = self.download(b"MZnew", headers={"Content-Disposition":
                               "attachment; filename=legacy.exe; filename*=UTF-8''%E6%B8%B8%E6%88%8F.exe"})
        self.assertEqual(result.extract_dir, self.root / "Game (2)")
        self.assertEqual(result.primary_game_path.name, "游戏.exe")
        self.assertFalse(result.extracted)
        self.assertIsNone(result.archive_path)
        self.assertEqual((original / "keep").read_text(), "untouched")

    def test_archive_is_preserved_when_no_safe_external_reader(self):
        with patch.object(online, "_extract_external", return_value=False) as extract:
            result = self.download(b"7z\xbc\xaf'payload")
        extract.assert_called_once()
        self.assertFalse(result.extracted)
        self.assertIsNone(result.primary_game_path)
        self.assertEqual(result.archive_path, result.extract_dir / "Game.7z")
        self.assertEqual(result.archive_path.read_bytes(), b"7z\xbc\xaf'payload")
        self.assertIn("manually", result.note)

    def test_zip_legacy_and_unicode_filenames(self):
        names = [("日本語テスト.txt", "shift_jis"), ("表ゲーム.txt", "cp932"),
                 ("中文测试.txt", "gbk"), ("未标记😀.txt", "utf-8")]
        for index, (name, encoding) in enumerate(names):
            with self.subTest(encoding=encoding):
                raw = name.encode(encoding)
                placeholder = b"x" * len(raw)
                data = _zip([(placeholder.decode(), b"content")]).replace(placeholder, raw)
                result = self.download(data, folder=f"Game{index}")
                self.assertEqual((result.extract_dir / name).read_bytes(), b"content")
        result = self.download(_zip([("UTF标记😀.txt", b"marked")]), folder="Flag")
        self.assertEqual((result.extract_dir / "UTF标记😀.txt").read_bytes(), b"marked")

    def test_zip_rejects_invalid_paths_and_links_without_publishing(self):
        symlink = zipfile.ZipInfo("link")
        symlink.create_system = 3
        symlink.external_attr = (stat.S_IFLNK | 0o777) << 16
        for path in ("../escape", "..\\escape", "/absolute", "C:\\absolute", "folder/CON.txt",
                     "dir/file:stream", "dir/trailing. ", "dir//blank", "AUX .zip", symlink):
            with self.subTest(path=path):
                with self.assertRaises(online.OnlineError):
                    self.download(_zip([("good.exe", b"MZ"), (path, b"content")]))
                self.assertEqual(list(self.root.iterdir()), [])

    def test_tar_members_use_same_path_validation_and_reject_links(self):
        for name, kind in (("../escape", tarfile.REGTYPE), ("link", tarfile.SYMTYPE),
                           ("NUL/file.exe", tarfile.REGTYPE)):
            with self.subTest(name=name):
                data = BytesIO()
                with tarfile.open(mode="w", fileobj=data) as bundle:
                    member = tarfile.TarInfo(name)
                    member.type = kind
                    bundle.addfile(member)
                data.seek(0)
                with tarfile.open(fileobj=data) as bundle, self.assertRaises(online.OnlineError):
                    online._write_members(self.root, online._tar_members(bundle), bundle.extractfile, None)
                self.assertEqual(list(self.root.iterdir()), [])

    def test_cancel_before_request_during_download_and_before_extraction(self):
        event = Event()
        event.set()
        with self.assertRaises(online.DownloadCancelled):
            online.download_and_extract(self.url, self.root, "Game", cancel_event=event)
        self.http.assert_not_called()
        for cancel_phase in ("downloading", "extracting"):
            with self.subTest(cancel_phase=cancel_phase):
                event.clear()

                def progress(received, total, speed, phase):
                    if phase == cancel_phase:
                        event.set()

                with self.assertRaises(online.DownloadCancelled):
                    self.download(_zip([("game.exe", b"MZ")]), progress_cb=progress, cancel_event=event)
                self.assertEqual(list(self.root.iterdir()), [])

    def test_cancel_mid_extraction_removes_staged_files(self):
        cancel = Event()
        original_read = zipfile.ZipExtFile.read

        def read(source, size):
            chunk = original_read(source, size)
            cancel.set()
            return chunk

        data = _zip([("game.exe", b"MZ" * online._CHUNK)])
        with patch.object(zipfile.ZipExtFile, "read", read), self.assertRaises(online.DownloadCancelled):
            self.download(data, cancel_event=cancel)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_incomplete_download_leaves_no_files(self):
        with self.assertRaisesRegex(online.OnlineError, "incomplete"):
            self.download(b"MZ", headers={"Content-Length": "100"})
        self.assertEqual(list(self.root.iterdir()), [])

    def test_primary_detection_depth_and_helper_exclusion(self):
        for relative, size in (("small.exe", 5), ("a/large.exe", 10), ("a/install.exe", 200),
                               ("a/game_iwmod.exe", 300), ("a/7z.exe", 400), ("a/b/c/d/too_deep.exe", 500)):
            path = self.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"x" * size)
        self.assertEqual(online.detect_primary_game_file(self.root), self.root / "a/large.exe")
        (self.root / "a/b/data.win").write_bytes(b"data")
        self.assertEqual(online.detect_primary_game_file(self.root), self.root / "a/b/data.win")
        (self.root / "a/b/game.exe").write_bytes(b"MZ")
        self.assertEqual(online.detect_primary_game_file(self.root), self.root / "a/b/game.exe")

    def test_find_local_downloaded_game(self):
        self.assertIsNone(online.find_local_downloaded_game(self.root, "My Needle", 1))
        game_dir = self.root / online.sanitize_folder_name("My Needle", 1)
        game_dir.mkdir()
        exe = game_dir / "needle.exe"
        exe.write_bytes(b"MZ" * 10)
        self.assertEqual(online.find_local_downloaded_game(self.root, "My Needle", 1), exe)

    def test_advanced_filters_and_df_reviews_parsing(self):
        seen_urls = []

        def fake_open(req, timeout=0):
            seen_urls.append(req.full_url)
            if "/games/14681/reviews" in req.full_url:
                return _response(json.dumps([
                    {"id": 1, "user_name": "Alice", "rating": 90, "difficulty": 85,
                     "comment": "Great game!", "date_created": "2026-12-01T00:00:00.000Z", "removed": 0},
                    {"id": 2, "user_name": "Spam", "rating": 10, "difficulty": 10,
                     "comment": "deleted", "removed": 1},
                ]).encode("utf-8"))
            if "fangame-archive.com" in req.full_url:
                return _response(json.dumps({"total": 1, "results": [
                    {"id": 7, "title": "Test", "creator": "Bob", "rating": 8.5, "difficulty": 60,
                     "url": "https://file.fangame-archive.com/Game/7.zip", "engine": "GameMaker 8"}
                ]}).encode("utf-8"))
            return _response(json.dumps([
                {"id": 14681, "name": "Test DF", "author": ["Bob"], "rating": "85.0",
                 "difficulty": "70.0", "url": "https://example.com/a.zip", "date_created": "2024-05-01T00:00:00Z"},
                {"id": 14682, "name": "No Link", "author": ["Bob"], "rating": "85.0",
                 "difficulty": "70.0", "url": "", "date_created": "2024-05-01T00:00:00Z"},
            ]).encode("utf-8"))

        self.http.side_effect = fake_open
        df_games, _ = online.search_df(
            query="Test", author="Bob", tag="needle", sort="rating", order_dir="ASC",
            rating_min=8.0, rating_max=9.5, difficulty_min=50, difficulty_max=80,
            year_from=2022, year_to=2025, has_download=True,
        )
        self.assertEqual([g.game_id for g in df_games], [14681])
        self.assertIn("ratingFrom=80", seen_urls[-1])
        self.assertIn("ratingTo=95", seen_urls[-1])
        self.assertIn("difficultyFrom=50", seen_urls[-1])
        self.assertIn("difficultyTo=80", seen_urls[-1])
        self.assertIn("createdFrom=2022-01-01", seen_urls[-1])
        self.assertIn("createdTo=2025-12-31", seen_urls[-1])
        self.assertIn("orderDir=ASC", seen_urls[-1])

        ar_games, total = online.search_archive(
            query="Test", creator="Bob", tag="needle", tag_not="trap", engine="GameMaker 8",
            sort="difficulty", order_dir="asc", rating_min=7.5, rating_max=10.0,
            difficulty_min=40, difficulty_max=90, year_from=2020, year_to=2025,
        )
        self.assertEqual(total, 1)
        self.assertEqual(len(ar_games), 1)
        self.assertIn("creator=Bob", seen_urls[-1])
        self.assertIn("tag_not=trap", seen_urls[-1])
        self.assertIn("engine=GameMaker+8", seen_urls[-1])
        self.assertIn("date_in=2020-01-01%3A2025-12-31", seen_urls[-1])
        self.assertIn("order=asc", seen_urls[-1])

        revs = online.fetch_df_reviews(14681)
        self.assertEqual(len(revs), 1)
        self.assertEqual(revs[0].author, "Alice")
        self.assertEqual(revs[0].rating, 9.0)
        self.assertEqual(revs[0].difficulty, 85.0)
        self.assertEqual(revs[0].comment, "Great game!")


if __name__ == "__main__":
    unittest.main()
