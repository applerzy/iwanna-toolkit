use std::{
    cell::RefCell,
    collections::HashMap,
    fs, io,
    path::{Path, PathBuf},
    rc::Rc,
    time::{Duration, Instant},
};

use crate::{action::Tree, gml::{self, ev, Value}, input::Button, instance::Field};

use super::{savestate::Buffer, Game, GameClock, Replay, SaveState};

// The desktop patch puts its IPC-only GML in this trainer object event.
const PAUSED_IPC_EVENT: u32 = 16000;

struct OverlayTemplate {
    object_id: usize,
    events: [HashMap<u32, Rc<RefCell<Tree>>>; 12],
    fields: Vec<Box<[u8]>>,
}

pub fn matches_pause_key(pause_key: u8, key: u8) -> bool {
    if pause_key == 0 {
        return false;
    }
    let key_group = match key {
        160 | 161 => Button::Shift as u8,
        162 | 163 => Button::Control as u8,
        164 | 165 => Button::Alt as u8,
        _ => key,
    };
    key == pause_key || key_group == pause_key
}

enum Action {
    Save,
    Load { fresh: bool },
}

pub struct Practice {
    root: PathBuf,
    header: Vec<u8>,
    buffer: Buffer,
    start_slot: Option<u8>,
    pub pause_key: u8,
    pub practice_paused: bool,
    paused_elapsed: Option<Duration>,
    overlay_object: Option<usize>,
    overlay_template: Option<OverlayTemplate>,
    warned_external_state: bool,
}

impl Practice {
    pub fn new(root: PathBuf, identity: &str, start_slot: Option<u8>, pause_key: u8) -> io::Result<Self> {
        if identity.len() != 64 || !identity.bytes().all(|c| c.is_ascii_hexdigit()) {
            return Err(io::Error::new(io::ErrorKind::InvalidInput, "invalid practice game identity"));
        }
        let root = std::path::absolute(root)?;
        fs::create_dir_all(&root)?;
        Ok(Self {
            root,
            header: format!("IWGMK01\n{identity}\n").into_bytes(),
            buffer: Buffer::new(),
            start_slot,
            pause_key,
            practice_paused: false,
            paused_elapsed: None,
            overlay_object: None,
            overlay_template: None,
            warned_external_state: false,
        })
    }

    pub fn start(&mut self, game: &mut Game) -> Result<bool, String> {
        self.overlay_object = game.assets.objects.iter().position(|asset| asset.as_ref()
            .is_some_and(|object| object.name.as_ref().starts_with(b"iwtoolkit_overlay_")
                && object.events[ev::OTHER].contains_key(&PAUSED_IPC_EVENT)));
        self.overlay_template = self.overlay_object.and_then(|id| {
            let object = game.assets.objects.get(id)?.as_ref()?;
            Some(OverlayTemplate {
                object_id: id,
                events: object.events.clone(),
                fields: game.compiler.field_names().to_vec(),
            })
        });
        let Some(slot) = self.start_slot.take() else { return Ok(false) };
        self.load(game, slot, false, true)?;
        println!("practice: loaded {slot}");
        Ok(true)
    }

    fn action(game: &mut Game) -> Option<Action> {
        let cmd_load = number(game, b"__iw_cmd_load");
        let cmd_save = number(game, b"__iw_cmd_save");
        if cmd_load != 0.0 {
            set_number(game, b"__iw_cmd_load", 0.0);
        }
        if cmd_save != 0.0 {
            set_number(game, b"__iw_cmd_save", 0.0);
        }

        let mut keys = None;
        if !game.input.keyboard_check(Button::Control as u8) {
            let save = game.input.keyboard_check_pressed(Button::F7 as u8);
            let load = game.input.keyboard_check_pressed(Button::F8 as u8);
            if save || load {
                let fresh = game.input.keyboard_check(Button::Shift as u8);
                for (pressed, key) in [(save, Button::F7), (load, Button::F8)] {
                    if pressed {
                        game.input.keyboard_clear(key as u8);
                        if game.input.keyboard_lastkey() == key as u8 {
                            game.input.set_keyboard_lastkey(0);
                        }
                    }
                }
                keys = Some(if load { Action::Load { fresh } } else { Action::Save });
            }
        }
        if cmd_load != 0.0 {
            Some(Action::Load { fresh: cmd_load == 2.0 })
        } else if cmd_save != 0.0 {
            Some(Action::Save)
        } else {
            keys
        }
    }

    fn path(&self, slot: u8) -> PathBuf {
        self.root.join(format!("s{slot}.bin"))
    }

    fn save(&mut self, game: &mut Game, slot: u8) -> Result<(), String> {
        game.renderer.flush_queue();
        game.renderer.discard_stored();
        let (playback, external_audio) = game.audio.practice_playback(game.clock.as_nanos(), slot);
        let mut state = SaveState::from(game, Replay::new(0, 0), game.renderer.state(), false);
        state.practice_audio = Some(playback);
        state.practice_external_audio = Some(external_audio);
        let path = self.path(slot);
        write_slot_file(&path, |tmp| {
            state.save_with_header(tmp, &mut self.buffer, &self.header).map_err(|e| format!("{e:?}"))
        })?;
        if !self.warned_external_state && state.externals.has_unemulated_declarations() {
            eprintln!("practice: external DLL internal state is not captured; the engine snapshot can be restored");
            self.warned_external_state = true;
        }

        let meta = path.with_extension("txt");
        let name = format!("Slot {slot:02}");
        let body = format!("{name}\n{}\n0\n0\n0\n-1\n", game.room.id);
        if let Err(err) = write_slot_file(&meta, |tmp| fs::write(tmp, body).map_err(|e| e.to_string())) {
            eprintln!("practice metadata: {err}");
        }
        let preview = path.with_extension("png");
        if let Err(err) = write_slot_file(&preview, |tmp| state.write_preview(tmp).map_err(|e| e.to_string())) {
            let _ = fs::remove_file(preview);
            eprintln!("practice screenshot: {err}");
        }
        Ok(())
    }

    fn load(&mut self, game: &mut Game, slot: u8, fresh: bool, cold_start: bool) -> Result<(), String> {
        let state = SaveState::read_with_header(&self.path(slot), &mut self.buffer, &self.header)
            .map_err(|err| format!("slot {slot}: {err:?}"))?;
        if state.game_id != game.game_id {
            return Err(format!("slot {slot} belongs to another game"));
        }
        let ack = number(game, b"__iw_cmd_seq");
        let load_id = number(game, b"__iw_sl_load_id");
        game.audio.set_paused(true, game.clock.as_nanos());
        state.restore_practice(game, cold_start);
        game.audio.trace_external(if cold_start { "cold_load" } else if fresh { "fresh_load" } else { "load" }, slot);
        if let Some(template) = &self.overlay_template {
            if let Some(object) = game.assets.objects.get_mut(template.object_id).and_then(|o| o.as_mut()) {
                if object.name.as_ref().starts_with(b"iwtoolkit_overlay_") {
                    // Upgrade older slots' trainer overlay events (shield rules, HUD, IPC) using
                    // the freshly patched overlay while remapping field IDs into the restored compiler.
                    for (ev_type, src_map) in template.events.iter().enumerate() {
                        let mut upgraded = HashMap::with_capacity(src_map.len());
                        for (&sub, tree) in src_map {
                            let remapped = tree.borrow().remap_fields(&template.fields, &mut game.compiler);
                            upgraded.insert(sub, Rc::new(RefCell::new(remapped)));
                        }
                        object.events[ev_type] = upgraded;
                    }
                    game.refresh_event_holders();
                }
            }
        }
        if self.pause_key != 0 {
            game.input.keyboard_clear(self.pause_key);
            if matches_pause_key(self.pause_key, game.input.keyboard_lastkey()) {
                game.input.set_keyboard_lastkey(0);
            }
        }
        self.set_paused(game, false);
        if fresh {
            let seed = game.rand.seed();
            game.rand.randomize();
            if game.rand.seed() == seed {
                game.rand.cycle();
            }
        }
        // Keep acknowledgments monotonic across the live session.
        set_number(game, b"__iw_cmd_seq", ack);
        set_number(game, b"__iw_sl_load_id", load_id);
        self.load_status(game, slot, 2.0);
        set_number(game, b"__iw_sl_slot", f64::from(slot));
        set_number(game, b"__iw_sl_page", f64::from((slot - 1) / 10));
        Ok(())
    }

    fn load_status(&self, game: &mut Game, slot: u8, result: f64) {
        let next = number(game, b"__iw_sl_load_id") + 1.0;
        set_number(game, b"__iw_sl_load_id", next);
        set_number(game, b"__iw_sl_load_slot", f64::from(slot));
        set_number(game, b"__iw_sl_load_result", result);
        set_global(game, b"__iw_last_st", Value::Str("".into()));
    }

    fn set_paused(&mut self, game: &mut Game, paused: bool) {
        game.audio.set_paused(paused, game.clock.as_nanos());
        self.practice_paused = paused;
        self.paused_elapsed = match (&game.clock, paused) {
            (GameClock::StartupEpoch(epoch), true) => Some(epoch.elapsed()),
            _ => None,
        };
        let title = game.get_window_title();
        if paused {
            game.window.set_title(&format!("{title} [PAUSED]"));
        } else {
            game.window.set_title(title.as_ref());
        }
    }

    pub fn step(&mut self, game: &mut Game) -> gml::Result<bool> {
        if let (Some(elapsed), GameClock::StartupEpoch(epoch)) = (self.paused_elapsed, &mut game.clock) {
            *epoch = Instant::now() - elapsed;
        }
        let toggle = std::mem::take(&mut game.practice_pause_toggle);
        if toggle {
            if self.practice_paused {
                game.audio.trace_external("resume", 0);
                self.set_paused(game, false);
            } else {
                self.set_paused(game, true);
                game.audio.trace_external("pause", 0);
            }
        }
        if self.practice_paused {
            if let Some(object) = self.overlay_object {
                let mut iter = game.room.instance_list.iter_by_object(object as _);
                if let Some(instance) = iter.next(&game.room.instance_list) {
                    game.run_instance_event(ev::OTHER, PAUSED_IPC_EVENT, instance, instance, None)?;
                }
            }
            if game.scene_change.is_some() {
                self.set_paused(game, false);
                return Ok(true);
            }
        }
        let Some(action) = Self::action(game) else { return Ok(toggle) };
        let slot = (number(game, b"__iw_sl_slot") as u8).clamp(1, 50);
        let (status, result) = match action {
            Action::Save => ("saved", self.save(game, slot)),
            Action::Load { fresh } => ("loaded", self.load(game, slot, fresh, false)),
        };
        Ok(match result {
            Ok(()) => {
                println!("practice: {status} {slot}");
                true
            },
            Err(err) => {
                self.load_status(game, slot, if matches!(action, Action::Save) { 10.0 } else { 4.0 });
                eprintln!("practice: {err}");
                toggle
            },
        })
    }
}

fn number(game: &Game, name: &[u8]) -> f64 {
    game.compiler.find_field_id(name)
        .and_then(|id| game.globals.fields.get(&id))
        .and_then(|field| field.get(0))
        .and_then(|value| value.as_real())
        .map_or(0.0, |value| value.into_inner())
}

fn set_number(game: &mut Game, name: &[u8], value: f64) {
    set_global(game, name, Value::Real(value.into()));
}

fn set_global(game: &mut Game, name: &[u8], value: Value) {
    if let Some(id) = game.compiler.find_field_id(name) {
        game.globals.fields.insert(id, Field::new(0, value));
    }
}

fn write_slot_file(path: &Path, write: impl FnOnce(&Path) -> Result<(), String>) -> Result<(), String> {
    let temp = path.with_extension(format!("{}.{}.tmp", path.extension().unwrap().to_string_lossy(), std::process::id()));
    let result = write(&temp).and_then(|_| fs::rename(&temp, path).map_err(|e| e.to_string()));
    if result.is_err() {
        let _ = fs::remove_file(temp);
    }
    result
}
