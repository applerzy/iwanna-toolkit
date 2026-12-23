"""GMS startup and legacy HTTP event regressions using a generated FORM."""

import unittest

from iwtoolkit.cheats import CheatConfig
from iwtoolkit.gms import patcher
from iwtoolkit.gms.assembler import Assembler, Symbols
from iwtoolkit.gms.reader import read_game
from iwtoolkit.models import Action, Event

from test_gms_snapshot import DSFrameMachine, empty_room_form


def event_form(code, *, subtype=62, version=16):
    _, form = read_game(empty_room_form(version))
    symbols = Symbols(form)
    body = Assembler(symbols).compile(code)
    project, form = read_game(patcher.relocate_form(form, symbols, {form.codes[0].address: body}))
    project.objects[0].events = [Event(7, subtype, [Action(form.gml(0), code_id=0)])]
    return project, form


class HttpMachine(DSFrameMachine):
    def __init__(self, decoded):
        super().__init__()
        self.values["async_load"] = 81
        self.maps[81] = {"result": "payload"}
        self.decoded = decoded

    def call(self, name, args):
        if name == "json_decode":
            if args != ["payload"]:
                raise AssertionError(args)
            return self.decoded
        if name == "is_undefined":
            return args[0] is None
        if name == "ds_map_find_value":
            return self.maps[args[0]].get(args[1])
        return super().call(name, args)


class GmsStartupTests(unittest.TestCase):
    def test_game_start_alone_boots_tracking_before_first_native_list(self):
        for version in (14, 15, 16, 17):
            with self.subTest(version=version):
                project, form = event_form("ids = ds_list_create();", subtype=2, version=version)
                _, result = read_game(patcher.patch_data(None, project.source, CheatConfig(), parsed=(project, form)))
                body = result.gml(0)
                self.assertLess(body.index("instance_create"), body.index("ds_list_create()"))
                self.assertIn("ds_map_replace(global.__iw_vm_ds_list", body)

    def patched_event(self, code, version=16):
        project, form = event_form(code, version=version)
        symbols = Symbols(form)
        guards = patcher.http_response_guards(symbols, project)
        _, result = read_game(patcher.relocate_form(form, symbols, guards))
        return result.gml(0)

    def test_direct_http_decode_skips_invalid_map_and_missing_text(self):
        for version in (14, 15, 16, 17):
            with self.subTest(version=version):
                body = self.patched_event("""
document = json_decode(ds_map_find_value(async_load, "result"));
text = ds_map_find_value(document, "label");
message = "Result: " + text;
""", version)
                for invalid in (-1, None, 433):
                    vm = HttpMachine(invalid)
                    vm.run(body)
                    self.assertNotIn("document", vm.values)
                vm = HttpMachine(55)
                vm.maps[55] = {"error": "offline"}
                vm.run(body)
                self.assertNotIn(55, vm.maps)
                self.assertNotIn("message", vm.values)
                vm.maps[55] = {"label": "ready"}
                vm.run(body)
                self.assertEqual(vm.values["message"], "Result: ready")
                self.assertEqual(vm.maps[55]["label"], "ready")

    def test_intermediate_global_and_list_handle_validation(self):
        body = self.patched_event("""
global.payload = ds_map_find_value(async_load, "result");
data = json_decode(global.payload);
rows = ds_map_find_value(data, "entries");
count = ds_list_size(rows);
""")
        for item in (None, "invalid", -1, 37):
            with self.subTest(item=item):
                vm = HttpMachine(53)
                vm.maps[53] = {"entries": item}
                vm.run(body)
                self.assertNotIn("count", vm.values)
                self.assertNotIn(53, vm.maps)
        vm = HttpMachine(53)
        vm.maps[53] = {"entries": 37}
        vm.lists[37] = [1, 2]
        vm.run(body)
        self.assertEqual(vm.values["count"], 2)
        self.assertEqual(vm.values["data"], 53)

    def test_only_guard_list_items_used_as_maps(self):
        body = self.patched_event("""
doc = json_decode(ds_map_find_value(async_load, "result"));
rows = ds_map_find_value(doc, "items");
count = ds_list_size(rows);
row = ds_list_find_value(rows, 0);
field = ds_map_find_first(row);
""")
        for item in (-1, "not a map", 99, 44):
            with self.subTest(item=item):
                vm = HttpMachine(53)
                vm.maps[53] = {"items": 37}
                vm.maps[44] = {"value": 1}
                vm.lists[37] = [item]
                vm.run(body)
                self.assertEqual(vm.values.get("field"), "value" if item == 44 else None)
                self.assertIn(53, vm.maps)

    def test_missing_optional_field_keeps_native_default(self):
        body = self.patched_event("""
doc = json_decode(ds_map_find_value(async_load, "result"));
text = ds_map_find_value(doc, "label");
if (is_undefined(text)) text = "fallback";
message = "Result: " + text;
""")
        vm = HttpMachine(31)
        vm.maps[31] = {}
        vm.run(body)
        self.assertEqual(vm.values["message"], "Result: fallback")

    def test_preserves_existing_checks_and_non_http_json(self):
        original = """
doc = json_decode(ds_map_find_value(async_load, "result"));
if (ds_exists(doc, ds_type_map)) item = ds_map_find_value(doc, "label");
saved = json_decode(base64_decode(buffer));
score = ds_map_find_value(saved, "score");
"""
        for subtype in (62, 68):
            project, form = event_form(original, subtype=subtype)
            self.assertEqual(patcher.http_response_guards(Symbols(form), project), {})
        project, form = event_form("""
doc = json_decode(ds_map_find_value(async_load, "result"));
item = ds_map_find_value(doc, "label");
""", subtype=68)
        self.assertEqual(patcher.http_response_guards(Symbols(form), project), {})
