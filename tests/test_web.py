"""Integration tests that send real HTTP requests to the loopback workbench."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

from iwtoolkit.detector import MMF2_MAGIC, detect
from iwtoolkit.gm8.crypto import pe_sections
from iwtoolkit.gm8.reader import read_game as read_gm8
from iwtoolkit.gms.reader import read_source as read_gms
from iwtoolkit.heuristics import event_code
from iwtoolkit.models import ROOT, workspace_temp
from iwtoolkit.web.server import WorkbenchServer

from test_core import COINSTACK, KAMILIA, MIGICAN, SAMPLES, sample_hashes, requires_samples


PNG = b"\x89PNG\r\n\x1a\n"


class WorkbenchHTTP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = sample_hashes()
        cls.server = WorkbenchServer(("127.0.0.1", 0))
        thread = Thread(target=cls.server.serve_forever)
        thread.start()
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(thread.join, 10)
        cls.addClassCleanup(cls.server.shutdown)

    @classmethod
    def tearDownClass(cls):
        if sample_hashes() != cls.before:
            raise AssertionError("Web API 修改了只读样本")

    def request(self, endpoint, *, params=None, body=None, headers=None, status=200):
        url = self.server.url + endpoint
        if params:
            url += "?" + urlencode(params)
        headers = dict(headers or {})
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        request = Request(url, data=data, headers=headers)
        try:
            response = urlopen(request, timeout=90)
        except HTTPError as error:
            response = error
        with response:
            raw = response.read()
            self.assertEqual(response.status if hasattr(response, "status") else response.code, status, raw[:400])
            if raw and response.headers.get_content_type() == "application/json":
                return json.loads(raw)
            return raw

    def load(self, name):
        return self.request("/api/load", body={"path": str(SAMPLES / name)})

    def resource(self, route, name, **params):
        return self.request("/api/" + route, params={"path": str(SAMPLES / name), **params})

    def visible_sprite_instance(self, name, game, first_room):
        rooms = (row["index"] for row in game["rooms"] if row["index"] != first_room["index"])
        for room_index in (first_room["index"], *rooms):
            room = first_room if room_index == first_room["index"] else self.resource(f"room/{room_index}", name)
            for instance in room["instances"]:
                if instance["visible"] and instance["sprite_index"] >= 0:
                    return room, instance
        self.fail("样本没有可见的精灵实例")

    def test_archive_load_status_requests_extraction(self):
        with workspace_temp() as temp:
            for suffix in (".zip", ".7Z", ".rar"):
                with self.subTest(suffix=suffix):
                    archive = Path(temp) / ("game" + suffix)
                    archive.touch()
                    result = self.request("/api/load", body={"path": str(archive)})
                    self.assertEqual(result["status"], "检测到压缩包文件，请先解压后再选择其中的游戏目录或主程序。")

    @requires_samples(MIGICAN, COINSTACK, KAMILIA)
    def test_static_config_and_directory_browse(self):
        self.assertIn("I Wanna 终极修改器".encode(), self.request("/"))
        self.assertIn(b"paintMap", self.request("/static/app.js"))
        self.assertIn(b".app-shell", self.request("/static/style.css"))
        self.request("/static/%2e%2e/server.py", status=404)
        config = self.request("/api/config")
        self.assertEqual(Path(config["library_dir"]), SAMPLES)
        self.assertEqual(Path(config["samples_dir"]), SAMPLES)
        self.assertEqual(Path(config["output_dir"]), ROOT / "output")
        listing = self.request("/api/browse", params={"dir": str(SAMPLES)})
        self.assertEqual(Path(listing["parent"]), SAMPLES.parent)
        self.assertLessEqual({MIGICAN, COINSTACK, KAMILIA}, {item["name"] for item in listing["games"]})

        with workspace_temp() as temp:
            path = Path(temp) / "Carnival"
            path.mkdir()
            (path / "data.win").write_bytes(b"not a FORM")
            (path / "unins000.exe").touch()
            (path / "notes.txt").touch()
            top = self.request("/api/browse", params={"dir": temp})
            self.assertEqual(top["directories"], [{"name": "Carnival", "path": str(path)}])
            inner = self.request("/api/browse", params={"dir": str(path)})
            self.assertEqual([game["name"] for game in inner["games"]], ["data.win"])

    @requires_samples(MIGICAN)
    def test_gm8_room_images_objects_and_search(self):
        game = self.load(MIGICAN)
        self.assertEqual(game["engine"], "gm80")
        self.assertIn("player", game["matches"]["player_objects"])
        self.assertIn("killPlayer", game["matches"]["kill_scripts"])
        room = self.resource("room/0", MIGICAN)
        for key in ("index", "name", "width", "height", "instance_count"):
            self.assertEqual(room[key], game["rooms"][0][key])
        self.assertRegex(room["bg_color"], r"^#[0-9a-f]{6}$")
        self.assertEqual(len(room["instances"]), room["instance_count"])
        depths = [inst["depth"] for inst in room["instances"]]
        self.assertEqual(depths, sorted(depths, reverse=True))
        sprite_room, inst = self.visible_sprite_instance(MIGICAN, game, room)
        self.assertGreater(inst["sprite_w"], 0)
        image_route = f"sprite/{inst['sprite_index']}.png"
        with ThreadPoolExecutor(4) as threads:
            images = list(threads.map(lambda _: self.resource(image_route, MIGICAN), range(4)))
        self.assertTrue(images[0].startswith(PNG))
        self.assertTrue(all(image == images[0] for image in images))
        self.assertTrue(self.resource("background/0.png", MIGICAN).startswith(PNG))
        project = self.server.projects.get(SAMPLES / MIGICAN).project
        empty = next(sprite for sprite in project.sprites if not sprite.frames or not sprite.frames[0].bgra)
        self.request(f"/api/sprite/{empty.index}.png", params={"path": str(SAMPLES / MIGICAN)}, status=204)

        player = next(obj for obj in game["objects"] if obj["name"] == "player")
        events = self.resource(f"object/{player['index']}", MIGICAN)["events"]
        self.assertTrue(any(event["name"] == "Step" and event["code"] for event in events))
        self.assertTrue(any(event["name"].startswith("Collision (") for event in events))
        death = next(script for script in game["scripts"] if script["name"] == "killPlayer")
        script = self.resource(f"script/{death['index']}", MIGICAN)
        self.assertTrue(script["code"])
        hits = self.resource("search", MIGICAN, q="KiLlPlAyEr")["results"]
        self.assertGreater(len(hits), 0)
        self.assertLessEqual(len(hits), 100)
        self.assertTrue(any(hit["type"] == "object" for hit in hits))
        self.assertTrue(all(hit["line"] > 0 and "killplayer" in hit["snippet"].casefold() for hit in hits))
        room_code = next(row for row in game["rooms"] if self.resource(f"room/{row['index']}", MIGICAN)["creation_code"].strip())
        text = self.resource(f"room/{room_code['index']}", MIGICAN)["creation_code"].splitlines()
        keyword = next(line.strip() for line in text if line.strip())
        room_hits = self.resource("search", MIGICAN, q=keyword)["results"]
        self.assertTrue(any(hit["type"] == "room" and hit["index"] == room_code["index"] for hit in room_hits))
        with_creation = next(inst for inst in sprite_room["instances"] if inst["creation_code"].strip())
        keyword = next(line.strip() for line in with_creation["creation_code"].splitlines() if line.strip())
        instance_hits = self.resource("search", MIGICAN, q=keyword)["results"]
        self.assertTrue(any(hit["type"] == "instance" and hit["instance_id"] == with_creation["id"]
                            for hit in instance_hits))

    @requires_samples(MIGICAN)
    def test_gm8_overrides_patch_export_and_protected_output(self):
        game = self.load(MIGICAN)
        player = next(obj for obj in game["objects"] if obj["name"] == "player")
        death = next(script for script in game["scripts"] if script["name"] == "killPlayer")
        config = {"player_override": player["index"], "kill_override": death["index"],
                  "hud": True, "inf_jump": True, "reveal": True, "teleport_button": "right"}
        with workspace_temp() as temp:
            path = str(SAMPLES / MIGICAN)
            root = Path(temp)
            out = root / "修改版"
            result = self.request("/api/patch", body={"path": path, "out_dir": str(out), "config": config})
            executable = Path(result["launch_exe"])
            self.assertEqual(executable.parent, out)
            self.assertTrue(executable.name.endswith("_iwmod.exe"))
            self.assertNotRegex(executable.name.casefold(), r"patch|setup|update")
            self.assertEqual(list(out.glob("*.exe")), [executable])
            reopened, _, _ = read_gm8(executable.read_bytes(), detect(executable))
            obj = next(obj for obj in reopened.objects if obj.index == player["index"])
            step = next(event_code(event) for event in obj.events if (event.kind, event.subtype) == (3, 0))
            self.assertIn("global.__iw_hud = 1", step)
            self.assertIn("mouse_check_button(mb_right)", step)
            self.assertTrue(next(s for s in reopened.scripts if s.index == death["index"]).code.startswith("// iwtoolkit"))

            event = next(event for event in self.resource(f"object/{player['index']}", MIGICAN)["events"]
                         if event["kind"] == 4)
            config["kill_override"] = {"object_index": player["index"], "kind": event["kind"],
                                       "subtype": event["subtype"]}
            self.request("/api/patch", body={"path": path, "out_dir": str(out), "config": config})
            reopened, _, _ = read_gm8(executable.read_bytes(), detect(executable))
            obj = next(obj for obj in reopened.objects if obj.index == player["index"])
            selected = next(row for row in obj.events
                            if (row.kind, row.subtype) == (event["kind"], event["subtype"]))
            self.assertIn("if (global.__iw_god && global.__iw_hp_max == 0) exit;", event_code(selected))
            self.assertFalse(next(s for s in reopened.scripts if s.index == death["index"]).code.startswith("// iwtoolkit"))

            for format in ("gm81", "gmk"):
                result = self.request("/api/export", body={"path": path, "out_dir": str(root / format),
                                                          "format": format})
                self.assertEqual(Path(result["output_path"]).suffix, "." + format)
                self.assertTrue(Path(result["output_path"]).is_file())
                self.assertEqual(result["stats"]["rooms"], game["resources"]["rooms"])
            for endpoint in ("/api/patch", "/api/export"):
                self.request(endpoint, body={"path": path, "out_dir": str(SAMPLES / "blocked")}, status=400)
                self.assertFalse((SAMPLES / "blocked").exists())
            self.request("/api/patch", body={"path": path, "out_dir": str(root / "bad"),
                                           "config": {"player_override": "missing"}}, status=422)
            self.assertFalse((root / "bad").exists())

    @requires_samples(COINSTACK)
    def test_gms_cab_vm_patch_runner_and_gmx_export(self):
        game = self.load(COINSTACK)
        self.assertEqual(game["engine"], "gms_cab_sfx")
        self.assertFalse(game["yyc"])
        self.assertEqual(game["bytecode"], 16)
        self.assertTrue(game["can_patch"])
        room = self.resource("room/0", COINSTACK)
        _, inst = self.visible_sprite_instance(COINSTACK, game, room)
        self.assertTrue(self.resource(f"sprite/{inst['sprite_index']}.png", COINSTACK).startswith(PNG))
        self.assertTrue(self.resource("search", COINSTACK, q="instance_destroy")["results"])
        with workspace_temp() as temp:
            root = Path(temp)
            path = str(SAMPLES / COINSTACK)
            with patch("iwtoolkit.web.server.subprocess") as process:
                result = self.request("/api/patch", body={"path": path, "out_dir": str(root / "patched"),
                    "launch": True, "config": {"player_override": "objPlayer", "kill_override": "scrKillPlayer"}})
                runner = Path(result["launch_exe"])
                process.Popen.assert_called_once_with([str(runner)], cwd=runner.parent)
            win = Path(result["patched_path"])
            self.assertTrue(runner.is_file())
            self.assertEqual(runner.parent, win.parent)
            self.assertEqual(win.name, "data.win")
            project, _ = read_gms(detect(win))
            death = next(script for script in project.scripts if script.name == "scrKillPlayer")
            self.assertIn("global.__iw_god", death.code)

            exported = self.request("/api/export", body={"path": path, "out_dir": str(root / "exported")})
            self.assertTrue(exported["output_path"].endswith(".project.gmx"))
            self.assertEqual(ET.parse(exported["output_path"]).getroot().tag, "assets")

    @requires_samples(KAMILIA)
    def test_yyc_resources_and_export(self):
        game = self.load(KAMILIA)
        self.assertEqual(game["engine"], "gms_embedded")
        self.assertTrue(game["yyc"])
        self.assertFalse(game["can_patch"])
        self.assertIn("YYC", game["status"])
        room = self.resource("room/0", KAMILIA)
        self.assertEqual((room["width"], room["height"]), (game["rooms"][0]["width"], game["rooms"][0]["height"]))
        _, inst = self.visible_sprite_instance(KAMILIA, game, room)
        self.assertTrue(self.resource(f"sprite/{inst['sprite_index']}.png", KAMILIA).startswith(PNG))
        with workspace_temp() as temp:
            root = Path(temp)
            path = str(SAMPLES / KAMILIA)
            self.request("/api/patch", body={"path": path, "out_dir": str(root / "patch")}, status=422)
            self.assertFalse((root / "patch").exists())
            exported = self.request("/api/export", body={"path": path, "out_dir": str(root / "assets")})
            index = json.loads(Path(exported["output_path"]).read_text(encoding="utf-8"))
            self.assertTrue(index["yyc"])
            self.assertEqual(exported["stats"]["objects"], len(index["objects"]))

    @requires_samples(MIGICAN)
    def test_unsupported_invalid_paths_and_open_folder(self):
        with workspace_temp() as temp:
            root = Path(temp)
            unknown = root / "unknown.exe"
            unknown.write_bytes(b"unknown")
            game = self.request("/api/load", body={"path": str(unknown)})
            self.assertEqual(game["engine"], "unknown")
            self.assertFalse(game["can_patch"])
            self.assertTrue(game["status"])

            raw = (SAMPLES / MIGICAN).read_bytes()
            overlay = max(start + size for _, _, size, start in pe_sections(raw).values() if size)
            mmf2 = root / "clickteam.exe"
            mmf2.write_bytes(raw[:overlay] + MMF2_MAGIC)
            game = self.request("/api/load", body={"path": str(mmf2)})
            self.assertEqual(game["engine"], "mmf2")
            self.assertIn("Clickteam", game["status"])

            self.request("/api/browse", params={"dir": str(unknown)}, status=400)
            self.request("/api/load", body={"path": str(root / "absent.exe")}, status=404)
            self.request("/api/open-folder", body={"path": str(unknown)}, status=400)
            self.request("/api/config", headers={"Origin": "http://example.invalid"}, status=403)
            with patch("iwtoolkit.web.server.os.startfile") as open_folder:
                self.assertEqual(self.request("/api/open-folder", body={"path": temp})["path"], temp)
                open_folder.assert_called_once_with(temp, "explore")

    @requires_samples(MIGICAN)
    def test_cache_refreshes_when_selected_file_changes(self):
        with workspace_temp() as temp:
            root = Path(temp)
            path = root / "change.exe"
            shutil.copyfile(SAMPLES / MIGICAN, path)
            self.assertEqual(self.request("/api/load", body={"path": temp})["engine"], "gm80")
            self.assertEqual(self.request("/api/load", body={"path": str(path)})["engine"], "gm80")
            first = self.server.projects.get(path)
            self.assertIs(first, self.server.projects.get(root))
            current = path.stat().st_mtime_ns
            os.utime(path, ns=(current, current + 2_000_000_000))
            self.assertEqual(self.request("/api/load", body={"path": temp})["engine"], "gm80")
            self.assertIsNot(first, self.server.projects.get(path))


if __name__ == "__main__":
    unittest.main()

