import unittest
from pathlib import Path

from iwtoolkit.cheats import CheatConfig, assess_patch_safety
from iwtoolkit.heuristics import analyze, native_runner_dlls
from iwtoolkit.models import GameSource, Instance, Project, Room, Script


class Gm82RunnerRouting(unittest.TestCase):
    def test_standard_extensions_use_opengmk(self):
        libraries = (
            r"extensions\GM82Core.DLL", "gm82snd.dll", "gm82net.dll", "gm82buf.dll",
            "gm82dx8.dll", "gm82dx9.dll", "gm82live.dll", "gm82joy.dll", "gm82drag.dll",
            "draggerdll.dll", "highrestimer2.dll", "cleanmem.dll", "sdl2.dll", "d3dx9_43.dll",
            "zlibwapi.dll", "gmfmodsimple.dll", "supersound.dll", "ssound.dll", "fmodex.dll", r"extensions\INST_META.DLL",
        )
        project = Project(GameSource(Path("game.exe"), "gm81"), "", "",
                          scripts=[Script(0, "draw", 'show_debug_message("shader_pixel_create_()");\n'
                                                        '// shader_draw_shadertoy(); "ignored.dll"')],
                          metadata={"extensions": [{"files": [{"name": name} for name in libraries]}]})
        caps = assess_patch_safety(project, analyze(project), CheatConfig())
        self.assertEqual(set(caps["external_dlls"]), set(libraries))
        self.assertEqual(caps["native_runner_dlls"], ())
        self.assertFalse(caps["requires_native_runner"])

    def test_unknown_native_libraries_keep_the_original_runner(self):
        libraries = ("extremephysics.dll", "ultimate3d.dll", "gmogre.dll",
                     "gmphysics.dll", "gmbox2d.dll", "gm82custom.dll", "vendor/d3d8.dll")
        self.assertCountEqual(native_runner_dlls((*libraries, "gm82core.dll", "bass.dll", "Custom.DLL")), libraries)
        project = Project(GameSource(Path("game.exe"), "gm81"), "", "",
                          scripts=[Script(0, "init", r'external_define("plugins\gm82custom.dll", "init", 0, 0, 0)')])
        caps = assess_patch_safety(project, analyze(project), CheatConfig())
        self.assertEqual(caps["native_runner_dlls"], ("gm82custom.dll",))
        self.assertTrue(caps["requires_native_runner"])

    def test_custom_pixel_shader_calls_route_to_native_runner(self):
        for code in ('shader_pixel_create_from_file("effect.hlsl")', 'shader_draw_shadertoy(12)'):
            with self.subTest(code=code):
                room = Room(0, "room", "", 640, 480, 50, False, 0,
                            instances=[Instance(0, 0, 0, 100001, creation_code=code)])
                project = Project(GameSource(Path("game.exe"), "gm81"), "", "", rooms=[room],
                                  metadata={"extensions": [{"files": [{"name": "GM82DX9.DLL"}]}]})
                caps = assess_patch_safety(project, analyze(project), CheatConfig())
                self.assertEqual(caps["native_runner_dlls"], ("GM82DX9.DLL",))
                self.assertTrue(caps["requires_native_runner"])


if __name__ == "__main__":
    unittest.main()
