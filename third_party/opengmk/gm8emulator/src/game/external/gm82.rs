mod buffer;
mod core;

use super::{default_value, dll};
use crate::{game::{log_text, Game}, gml::Value};
use serde::{Deserialize, Serialize};
use std::{collections::{BTreeMap, HashSet}, path::Path, time::Instant};

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub(in crate::game) enum Library {
    Core,
    Buffer,
    Dx,
    Timer,
    Live,
    Joy,
    Drag,
    CleanMem,
    Sdl,
    D3dx,
    Zlib,
    FmodEx,
    InstMeta,
}

impl Library {
    pub(super) fn from_dll(dll: &str) -> Option<Self> {
        Some(match dll.rsplit(['/', '\\']).next()?.to_ascii_lowercase().as_str() {
            "gm82core.dll" => Self::Core,
            "gm82net.dll" | "gm82buf.dll" => Self::Buffer,
            "gm82dx8.dll" | "gm82dx9.dll" => Self::Dx,
            "highrestimer2.dll" => Self::Timer,
            "gm82live.dll" => Self::Live,
            "gm82joy.dll" => Self::Joy,
            "gm82drag.dll" | "draggerdll.dll" => Self::Drag,
            "cleanmem.dll" => Self::CleanMem,
            "sdl2.dll" => Self::Sdl,
            "d3dx9_43.dll" => Self::D3dx,
            "zlibwapi.dll" => Self::Zlib,
            "fmodex.dll" => Self::FmodEx,
            "inst_meta.dll" => Self::InstMeta,
            _ => return None,
        })
    }
}

#[derive(Clone, Copy)]
struct Args<'a> {
    values: &'a [Value],
    return_type: dll::ValueType,
    path: &'a str,
}

impl<'a> Args<'a> {
    fn len(self) -> usize {
        self.values.len()
    }
    fn real(self, i: usize) -> f64 {
        match self.values.get(i) {
            Some(Value::Real(value)) => f64::from(*value),
            _ => 0.0,
        }
    }
    fn index(self, i: usize) -> usize {
        match self.real(i) {
            value if value.is_finite() && value >= 0.0 => value as usize,
            _ => usize::MAX,
        }
    }
    fn bytes(self, i: usize) -> &'a [u8] {
        self.values.get(i).map(<&[u8]>::from).unwrap_or_default()
    }
    fn path(self) -> &'a Path {
        Path::new(self.path)
    }
    fn returns_string(self) -> bool {
        matches!(self.return_type, dll::ValueType::Str)
    }
    fn default(self) -> Value {
        default_value(self.return_type)
    }
}

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub(in crate::game) struct Snapshot {
    legacy: LegacySnapshot,
    instance_names: InstanceNames,
}

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
struct LegacySnapshot {
    buffers: buffer::Bank,
    roomend_clear: bool,
    viewport: Option<[i32; 4]>,
    timer: Option<TimerSnapshot>,
}

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
struct InstanceNames {
    names: Vec<crate::gml::String>,
    next: usize,
}

impl InstanceNames {
    fn start(&mut self, names: Vec<crate::gml::String>) -> Value {
        self.next = 0;
        self.names = names;
        self.names.len().into()
    }

    fn next(&mut self) -> Value {
        match self.names.get(self.next) {
            Some(name) => {
                self.next += 1;
                name.clone().into()
            },
            None => "".into(),
        }
    }
}

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
struct TimerSnapshot {
    // Keep persisted elapsed times and marker positions in seconds.
    elapsed: f64,
    last: f64,
    markers: BTreeMap<u32, f64>,
    next_marker: u32,
    resolution: f64,
}

#[derive(Default)]
pub(in crate::game) struct State {
    snapshot: Snapshot,
    epoch: Option<Instant>,
    reported: HashSet<(Library, String)>,
    dx8_started: bool,
    dx9_started: bool,
}

impl State {
    fn initialization_result(&mut self, library: Library, name: &str) -> Option<Value> {
        Some(match (library, name) {
            (Library::Core, "__gm82core_dllcheck")
            | (Library::Dx, "__gm82dx8_dllcheck" | "__gm82dx9_dllcheck") => 820.0.into(),
            (Library::Core, "__gm82core_checkstart") => 1.0.into(),
            (Library::Core, "get_window_col") => 0.0.into(),
            // The DX GML initializers exit when checkstart reports a previous call.
            (Library::Dx, "__gm82dx8_checkstart") => std::mem::replace(&mut self.dx8_started, true).into(),
            (Library::Dx, "__gm82dx9_checkstart") => std::mem::replace(&mut self.dx9_started, true).into(),
            _ => return None,
        })
    }

    pub(super) fn snapshot(&self) -> Snapshot {
        let mut state = self.snapshot.clone();
        if let (Some(epoch), Some(timer)) = (self.epoch, &mut state.legacy.timer) {
            timer.elapsed += epoch.elapsed().as_secs_f64();
        }
        state
    }

    pub(super) fn restore(&mut self, snapshot: Snapshot) {
        self.epoch = snapshot.legacy.timer.as_ref().map(|_| Instant::now());
        self.snapshot = snapshot;
    }

    pub(in crate::game) fn room_changed(&mut self) -> bool {
        self.snapshot.legacy.viewport = None;
        self.snapshot.legacy.roomend_clear
    }

    fn clock(&mut self) -> (f64, &mut TimerSnapshot) {
        let elapsed = self.epoch.get_or_insert_with(Instant::now).elapsed().as_secs_f64();
        let timer = self.snapshot.legacy.timer.get_or_insert_with(TimerSnapshot::default);
        (timer.elapsed + elapsed, timer)
    }

    fn timer(&mut self, name: &str, args: Args<'_>) -> Option<Value> {
        const FREQUENCY: f64 = 1_000_000.0;
        let (now, timer) = self.clock();
        let marker = args.index(0) as u32;
        Some(match name {
            "initialize" => true.into(),
            "getfrequency" => FREQUENCY.into(),
            "getresolution" => (if timer.resolution > 0.0 { timer.resolution } else { 1.0 / FREQUENCY }).into(),
            "setresolution" => {
                timer.resolution = args.real(0).max(0.0);
                true.into()
            },
            "timenow" | "hrt_now" | "hrt_init" | "__hrt_init" => (now * FREQUENCY).into(),
            "deltatime" | "hrt_delta" => {
                let start = if args.len() > 0 { args.real(0) / FREQUENCY } else { std::mem::replace(&mut timer.last, now) };
                ((now - start) * FREQUENCY).into()
            },
            "addmarker" => {
                timer.next_marker = timer.next_marker.checked_add(1)?;
                timer.markers.insert(timer.next_marker, now);
                timer.next_marker.into()
            },
            "setmarker" if timer.markers.contains_key(&marker) => {
                timer.markers.insert(marker, if args.len() > 1 { args.real(1) / FREQUENCY } else { now });
                true.into()
            },
            "getmarker" => (timer.markers.get(&marker).copied().unwrap_or(0.0) * FREQUENCY).into(),
            "timemarker" => (timer.markers.get(&marker).map_or(0.0, |&start| now - start) * FREQUENCY).into(),
            "deletemarker" => timer.markers.remove(&marker).is_some().into(),
            "setmarker" => false.into(),
            _ => return None,
        })
    }
}

impl Snapshot {
    pub(in crate::game) fn read_v1(data: impl std::io::Read) -> bincode::Result<Self> {
        Ok(Self { legacy: bincode::deserialize_from(data)?, instance_names: InstanceNames::default() })
    }

    pub(in crate::game) fn is_empty(&self) -> bool {
        self == &Self::default()
    }
}

pub(in crate::game) fn call(
    game: &mut Game, library: Library, symbol: &str, return_type: dll::ValueType, values: &[Value],
) -> Value {
    let symbol = symbol.to_ascii_lowercase();
    let name = symbol.as_str();
    if let Some(value) = game.externals.gm82.initialization_result(library, name) {
        return value;
    }
    let path_index = match name {
        "file_size" | "file_get_timestamp" | "file_create" | "__gm82core_shortfn" => Some(0),
        "buffer_read_from_file" | "buffer_read_from_file_part" | "buffer_write_to_file" | "buffer_append_to_file" => Some(1),
        _ => None,
    };
    let path = path_index.map(|i| {
        let bytes = values.get(i).map(<&[u8]>::from).unwrap_or_default();
        let bytes = &bytes[..bytes.iter().position(|&byte| byte == 0).unwrap_or(bytes.len())];
        game.decode_str(bytes).replace('\\', std::path::MAIN_SEPARATOR_STR)
    });
    let args = Args { values, return_type, path: path.as_deref().unwrap_or_default() };
    let result = match library {
        Library::Core => core::call(game, name, args),
        Library::Dx => dx(game, name, args),
        Library::InstMeta => inst_meta(game, name, args),
        Library::Buffer => name.strip_prefix("buffer_").and_then(|name| {
            game.externals.gm82.snapshot.legacy.buffers.call(name, args)
        }).or_else(|| match name {
            "__gm82net_checkstart" | "__gm82buf_checkstart" => Some(true.into()),
            _ => None,
        }),
        Library::Timer => game.externals.gm82.timer(name, args),
        Library::Zlib if name == "zlibversion" => Some("1.2.11".into()),
        Library::D3dx if name == "d3dxcheckversion" => Some(true.into()),
        Library::Live if name == "__gm82live_dll_fw_init" => Some(true.into()),
        Library::Joy if matches!(name, "__gm82joy_checkstart" | "__gm82joy_dll_init") => Some(true.into()),
        Library::Drag if matches!(name, "acceptfiles" | "clearlastdrop") => Some(true.into()),
        Library::FmodEx if name == "fmod_errorstring" => Some("FMOD OK".into()),
        // SDL success, no controllers connected. Utility DLLs have no active native state.
        Library::Live | Library::Joy | Library::Drag | Library::CleanMem | Library::Sdl => Some(args.default()),
        _ => None,
    };
    match result {
        Some(Value::Str(path)) if name == "buffer_write_to_temp_file" => {
            game.encode_system_path(&path.decode_utf8()).into()
        },
        Some(value) => value,
        None => {
            if game.externals.gm82.reported.insert((library, symbol.clone())) {
                eprintln!("[GM82_EXT_DEFAULT] library={library:?} symbol={}", log_text(&symbol));
            }
            args.default()
        },
    }
}

fn inst_meta(game: &mut Game, name: &str, args: Args<'_>) -> Option<Value> {
    let names = &mut game.externals.gm82.snapshot.instance_names;
    Some(match name {
        "__gm82_inst_meta_init" | "__gm82_inst_meta_final" => {
            *names = InstanceNames::default();
            1.0.into()
        },
        "__gm82_inst_meta_next" | "variable_instance_names_next" => names.next(),
        "__gm82_inst_meta_count" | "variable_instance_names_start" => {
            let id = args.real(0);
            let fields = if id.is_finite() && id >= f64::from(i32::MIN) && id <= f64::from(i32::MAX) {
                game.find_instance_with(id as i32, |_| true).map(|handle| {
                    let fields = game.room.instance_list.get(handle).fields.borrow();
                    let mut ids = fields.keys().copied().collect::<Vec<_>>();
                    ids.sort_unstable();
                    ids.into_iter().map(|id| game.compiler.field_names()[id].as_ref().into()).collect()
                }).unwrap_or_default()
            } else {
                Vec::new()
            };
            game.externals.gm82.snapshot.instance_names.start(fields)
        },
        _ => return None,
    })
}

// GM8.2 compares this byte budget against the size of its colour/depth buffers.
// Core OpenGL has no portable remaining-VRAM counter.
const TEXTURE_MEMORY_BUDGET: u32 = 512 * 1024 * 1024;

fn video_memory(name: &str) -> Option<Value> {
    matches!(name, "__gm82dx8_getvideomem" | "__gm82dx9_getvideomem" | "dx8_get_free_video_memory")
        .then(|| TEXTURE_MEMORY_BUDGET.into())
}

fn dx(game: &mut Game, name: &str, args: Args<'_>) -> Option<Value> {
    if let Some(memory) = video_memory(name) {
        return Some(memory);
    }
    let extension = name.strip_prefix("__gm82dx8_").or_else(|| name.strip_prefix("__gm82dx9_"));
    let colour = args.real(0) as i64 as u32;
    let argb = |colour: u32, alpha: f64| {
        let alpha = (alpha.clamp(0.0, 1.0) * 255.0).round() as u32;
        (alpha << 24) | swap_red_blue(colour)
    };
    if let Some(name) = extension {
        return Some(match name {
            "dll_init" | "not_xp" => true.into(),
            "cleardepth" => {
                game.renderer.clear_zbuf();
                true.into()
            },
            "getmaxwidth" | "getmaxheight" => game.renderer.max_texture_size().into(),
            "getviewportx" | "getviewporty" | "getviewportw" | "getviewporth" => {
                let viewport = game.externals.gm82.snapshot.legacy.viewport.unwrap_or_else(|| {
                    if let Some(view) = game.room.views.get(game.view_current).filter(|_| game.room.views_enabled) {
                        [view.port_x, view.port_y, view.port_w as i32, view.port_h as i32]
                    } else {
                        [0, 0, game.unscaled_width as i32, game.unscaled_height as i32]
                    }
                });
                let i = match name { "getviewportx" => 0, "getviewporty" => 1, "getviewportw" => 2, _ => 3 };
                viewport[i].into()
            },
            "setviewport" => {
                let viewport = std::array::from_fn(|i| args.real(i) as i32);
                if viewport[2] <= 0 || viewport[3] <= 0 { return Some(false.into()); }
                game.externals.gm82.snapshot.legacy.viewport = Some(viewport);
                true.into()
            },
            "time_now" => game.externals.gm82.clock().0.into(),
            _ => true.into(),
        });
    }
    Some(match name {
        "argb_make_color" if args.len() == 4 => {
            let byte = |i| u32::from(args.real(i).clamp(0.0, 255.0) as u8);
            ((byte(0) << 24) | (byte(1) << 16) | (byte(2) << 8) | byte(3)).into()
        },
        "argb_make_color" | "color_to_d3dcolor" => argb(colour, if args.len() > 1 { args.real(1) } else { 1.0 }).into(),
        "argb_get_alpha" => (f64::from(colour >> 24) / 255.0).into(),
        "argb_get_color" => swap_red_blue(colour).into(),
        "d3d_get_fog_enabled" => game.renderer.get_fog().is_some().into(),
        "d3d_get_fog_color" => game.renderer.get_fog().map_or(0, |fog| fog.colour).into(),
        "d3d_get_fog_start" => f64::from(game.renderer.get_fog().map_or(0.0, |fog| fog.begin)).into(),
        "d3d_get_fog_end" => f64::from(game.renderer.get_fog().map_or(0.0, |fog| fog.end)).into(),
        "d3d_get_lighting" => game.renderer.get_lighting_enabled().into(),
        "d3d_light_enabled" => game.renderer.get_lights().get(args.index(0)).is_some_and(|light| light.0).into(),
        _ if name.starts_with("dx8_") || name.starts_with("d3d_") => true.into(),
        _ => return None,
    })
}

fn swap_red_blue(colour: u32) -> u32 {
    ((colour & 0xff) << 16) | (colour & 0xff00) | ((colour >> 16) & 0xff)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn both_directx_exports_report_a_texture_budget_in_bytes() {
        for name in ["__gm82dx8_getvideomem", "__gm82dx9_getvideomem", "dx8_get_free_video_memory"] {
            assert_eq!(video_memory(name), Some(536_870_912.into()));
        }
    }

    #[test]
    fn instance_names_resume_at_the_saved_cursor() {
        assert_eq!(Library::from_dll(r"extensions\INST_META.dll"), Some(Library::InstMeta));
        let mut state = State::default();
        let names = &mut state.snapshot.instance_names;
        assert_eq!(names.start(vec!["first".into(), b"\xe9".as_slice().into()]), 2.into());
        assert_eq!(names.next(), "first".into());
        let bytes = bincode::serialize(&state.snapshot()).unwrap();
        let mut restored = State::default();
        restored.restore(bincode::deserialize(&bytes).unwrap());
        let names = &mut restored.snapshot.instance_names;
        assert_eq!(<&[u8]>::from(&names.next()), b"\xe9");
        assert_eq!(names.next(), "".into());
        assert_eq!(names.start(Vec::new()), 0.into());
        assert_eq!(names.next(), "".into());
    }

    #[test]
    fn legacy_snapshot_keeps_existing_gm82_state() {
        let legacy = LegacySnapshot { roomend_clear: true, viewport: Some([1, 2, 3, 4]), ..Default::default() };
        let bytes = bincode::serialize(&legacy).unwrap();
        let restored = Snapshot::read_v1(bytes.as_slice()).unwrap();
        assert_eq!(restored.legacy, legacy);
        assert_eq!(restored.instance_names, InstanceNames::default());
    }

    #[test]
    fn initialization_exports_return_the_expected_real_values() {
        let mut state = State::default();
        for (dll, symbol, expected) in [
            ("gm82core.dll", "__gm82core_dllcheck", 820.0),
            ("gm82core.dll", "__gm82core_checkstart", 1.0),
            ("gm82core.dll", "get_window_col", 0.0),
            ("gm82dx9.dll", "__gm82dx9_dllcheck", 820.0),
            ("gm82dx8.dll", "__gm82dx8_dllcheck", 820.0),
        ] {
            let library = Library::from_dll(dll).unwrap();
            assert_eq!(state.initialization_result(library, symbol), Some(expected.into()), "{dll}: {symbol}");
        }
    }

    #[test]
    fn directx_checkstart_guards_each_extension_for_the_process_lifetime() {
        let mut state = State::default();
        let snapshot = state.snapshot();
        let symbols = ["__gm82dx8_checkstart", "__gm82dx9_checkstart"];

        for symbol in symbols {
            assert_eq!(state.initialization_result(Library::Dx, symbol), Some(0.0.into()), "{symbol}");
        }
        assert_eq!(state.snapshot(), snapshot);
        state.restore(snapshot);
        for symbol in symbols {
            assert_eq!(state.initialization_result(Library::Dx, symbol), Some(1.0.into()), "{symbol}");
        }
    }

    #[test]
    fn timer_markers_read_a_monotonic_clock_after_restore() {
        let args = |values| Args { values, return_type: dll::ValueType::Real, path: "" };
        let mut state = State::default();
        let before = f64::from(state.timer("timenow", args(&[])).unwrap());
        let marker = state.timer("addmarker", args(&[])).unwrap();
        let mark = f64::from(state.timer("getmarker", args(std::slice::from_ref(&marker))).unwrap());
        assert!(mark >= before);
        let mut cold = State::default();
        cold.restore(state.snapshot());
        assert_eq!(cold.timer("getmarker", args(std::slice::from_ref(&marker))), Some(mark.into()));
        assert!(f64::from(cold.timer("timenow", args(&[])).unwrap()) >= mark);
    }

    #[test]
    fn timer_exports_microseconds_and_keeps_saved_seconds() {
        fn args(values: &[Value]) -> Args<'_> {
            Args { values, return_type: dll::ValueType::Real, path: "" }
        }
        let mut state = State::default();
        state.snapshot.legacy.timer = Some(TimerSnapshot {
            elapsed: 2.0, last: 0.5, markers: [(1, 0.25)].into(), ..Default::default()
        });
        for (name, values, start) in [
            ("hrt_now", &[][..], 0.0),
            ("hrt_init", &[], 0.0),
            ("__hrt_init", &[], 0.0),
            ("timenow", &[], 0.0),
            ("hrt_delta", &[500_000.0.into()], 0.5),
            ("deltatime", &[], 0.5),
            ("timemarker", &[1.0.into()], 0.25),
        ] {
            let before = state.clock().0;
            let value = f64::from(state.timer(name, args(values)).unwrap());
            let after = state.clock().0;
            assert!(((before - start) * 1e6..=(after - start) * 1e6).contains(&value), "{name}: {value}");
        }
        assert_eq!(state.timer("getresolution", args(&[])), Some(1e-6.into()));
        assert_eq!(state.timer("getmarker", args(&[1.0.into()])), Some(250_000.0.into()));
        state.timer("setmarker", args(&[1.0.into(), 750_000.0.into()])).unwrap();
        let snapshot = state.snapshot();
        let saved = snapshot.legacy.timer.as_ref().unwrap();
        assert!(saved.elapsed >= saved.last && saved.last >= 2.0);
        assert_eq!(saved.markers[&1], 0.75);
        state.restore(snapshot);
        assert_eq!(state.timer("getmarker", args(&[1.0.into()])), Some(750_000.0.into()));
    }
}
