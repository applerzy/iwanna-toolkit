use crate::{
    game::{
    audio::{AudioPlayback, AudioState}, draw, external, external::audio_emu, includedfile::IncludedFile, model::Model, particle,
        pathfinding::{MpGrid, PotentialStepSettings}, surface::Surface, transition::UserTransition, Assets,
        Game, GameClock, Replay, RoomState, Version,
    },
    gml::{self, ds, rand::Random, Compiler},
    handleman::HandleList,
    input::Input,
    instance::DummyFieldHolder,
    math::Real,
    render::{RendererState, SavedTexture, Scaling},
    types::{Colour, ID},
};
use byteorder::{ReadBytesExt, WriteBytesExt, LE};
use indexmap::IndexMap;
use lzzzz::lz4;
use serde::{Deserialize, Serialize};
use std::{
    cell::RefCell,
    collections::{HashMap, HashSet},
    fs::{File, OpenOptions},
    io::{self, Read, Write},
    path::{Path, PathBuf},
    rc::Rc,
};

/// Represents a savestate. Very similar to the Game struct, but without things which aren't serialized.
#[derive(Clone, Serialize, Deserialize)]
pub struct SaveState {
    pub compiler: Compiler,
    pub rand: Random,
    pub input: Input,
    pub assets: Assets,
    pub event_holders: [IndexMap<u32, Rc<RefCell<Vec<ID>>>>; 12],
    pub custom_draw_objects: HashSet<ID>,

    pub background_colour: Colour,
    pub textures: Vec<Option<SavedTexture>>,

    pub externals: external::ExternalState,
    pub surface_fix: bool,

    pub view_current: usize,

    pub last_instance_id: ID,
    pub last_tile_id: ID,

    pub particles: particle::Manager,

    pub room: RoomState,
    pub stored_rooms: Vec<RoomState>,
    pub room_order: Box<[i32]>,
    pub user_transitions: HashMap<i32, UserTransition>,

    pub globals: DummyFieldHolder,
    pub globalvars: HashSet<usize>,
    pub game_start: bool,

    pub stacks: HandleList<ds::Stack>,
    pub queues: HandleList<ds::Queue>,
    pub lists: HandleList<ds::List>,
    pub maps: HandleList<ds::Map>,
    pub priority_queues: HandleList<ds::Priority>,
    pub grids: HandleList<ds::Grid>,
    pub ds_precision: Real,
    mpgrids: HandleList<MpGrid>,

    pub draw_font_id: ID,
    pub draw_colour: Colour,
    pub draw_alpha: Real,
    pub draw_halign: draw::Halign,
    pub draw_valign: draw::Valign,
    pub surfaces: HandleList<Surface>,
    pub surface_target: Option<i32>,
    pub models: HandleList<Model>,
    pub model_matrix_stack: Vec<[f32; 16]>,
    pub auto_draw: bool,
    pub renderer_state: RendererState,

    pub uninit_fields_are_zero: bool,
    pub uninit_args_are_zero: bool,

    pub potential_step_settings: PotentialStepSettings,

    pub fps: u32,
    pub frame_counter: u32,
    pub transition_kind: i32,
    pub transition_steps: i32,
    pub cursor_sprite: i32,
    pub cursor_sprite_frame: u32,
    pub score: i32,
    pub score_capt: gml::String,
    pub score_capt_d: bool,
    pub has_set_show_score: bool,
    pub lives: i32,
    pub lives_capt: gml::String,
    pub lives_capt_d: bool,
    pub health: Real,
    pub health_capt: gml::String,
    pub health_capt_d: bool,
    pub error_occurred: bool,
    pub error_last: gml::String,

    pub game_id: i32,
    pub program_directory: gml::String,
    pub included_files: Vec<IncludedFile>,
    pub gm_version: Version,
    pub clock: GameClock,

    pub clean_state: bool,

    scaling: Scaling,
    unscaled_width: u32,
    unscaled_height: u32,
    window_width: u32,
    window_height: u32,

    audio_state: AudioState,
    #[serde(skip)]
    pub(super) practice_audio: Option<AudioPlayback>,
    #[serde(skip)]
    pub(super) practice_external_audio: Option<audio_emu::Snapshot>,

    replay: Replay,
    screenshot: Box<[u8]>,
    zbuffer: Box<[f32]>,
}

impl SaveState {
    /// Creates a new SaveState from the given components.
    pub fn from(game: &Game, replay: Replay, renderer_state: RendererState, clean_state: bool) -> Self {
        let (window_width, window_height) = game.renderer.stored_size();
        let screenshot = game.renderer.stored_pixels();
        let zbuffer = game.renderer.stored_zbuffer();

        Self {
            compiler: game.compiler.clone(),
            rand: game.rand.clone(),
            input: game.input.clone(),
            assets: game.assets.clone(),
            event_holders: game.event_holders.clone(),
            custom_draw_objects: game.custom_draw_objects.clone(),
            background_colour: game.background_colour,
            textures: game.renderer.dump_dynamic_textures(),
            externals: game.externals.save_state(),
            surface_fix: game.surface_fix.clone(),
            view_current: game.view_current,
            last_instance_id: game.last_instance_id.clone(),
            last_tile_id: game.last_tile_id.clone(),
            particles: game.particles.clone(),
            room: game.room.clone(),
            stored_rooms: game.stored_rooms.clone(),
            room_order: game.room_order.clone(),
            user_transitions: game.user_transitions.clone(),
            globals: game.globals.clone(),
            globalvars: game.globalvars.clone(),
            game_start: game.game_start.clone(),
            stacks: game.stacks.clone(),
            queues: game.queues.clone(),
            lists: game.lists.clone(),
            maps: game.maps.clone(),
            priority_queues: game.priority_queues.clone(),
            grids: game.grids.clone(),
            ds_precision: game.ds_precision.clone(),
            mpgrids: game.mpgrids.clone(),
            draw_font_id: game.draw_font_id.clone(),
            draw_colour: game.draw_colour.clone(),
            draw_alpha: game.draw_alpha.clone(),
            draw_halign: game.draw_halign.clone(),
            draw_valign: game.draw_valign.clone(),
            surfaces: game.surfaces.clone(),
            surface_target: game.surface_target,
            models: game.models.clone(),
            model_matrix_stack: game.model_matrix_stack.clone(),
            auto_draw: game.auto_draw,
            renderer_state,
            uninit_fields_are_zero: game.uninit_fields_are_zero.clone(),
            uninit_args_are_zero: game.uninit_args_are_zero.clone(),
            potential_step_settings: game.potential_step_settings.clone(),
            fps: game.fps,
            frame_counter: game.frame_counter,
            transition_kind: game.transition_kind.clone(),
            transition_steps: game.transition_steps.clone(),
            cursor_sprite: game.cursor_sprite.clone(),
            cursor_sprite_frame: game.cursor_sprite_frame.clone(),
            score: game.score.clone(),
            score_capt: game.score_capt.clone(),
            score_capt_d: game.score_capt_d.clone(),
            has_set_show_score: game.has_set_show_score.clone(),
            lives: game.lives.clone(),
            lives_capt: game.lives_capt.clone(),
            lives_capt_d: game.lives_capt_d.clone(),
            health: game.health.clone(),
            health_capt: game.health_capt.clone(),
            health_capt_d: game.health_capt_d.clone(),
            error_occurred: game.error_occurred,
            error_last: game.error_last.clone(),
            game_id: game.game_id.clone(),
            program_directory: game.program_directory.clone(),
            included_files: game.included_files.clone(),
            gm_version: game.gm_version.clone(),
            clock: game.clock.clone(),
            scaling: game.scaling,
            unscaled_width: game.unscaled_width,
            unscaled_height: game.unscaled_height,
            window_width,
            window_height,
            audio_state: game.audio.state(),
            practice_audio: None,
            practice_external_audio: None,
            replay,
            screenshot,
            zbuffer,
            clean_state,
        }
    }

    /// Loads this SaveState into the given Game struct, returning the Replay and RendererState it contained.
    pub fn load_into(self, game: &mut Game) -> (Replay, RendererState) {
        game.renderer.upload_dynamic_textures(&self.textures);

        game.renderer.set_stored(self.screenshot, self.zbuffer, self.window_width, self.window_height);

        if let Some(surf) = self.surface_target.and_then(|id| self.surfaces.get(id)) {
            game.renderer.set_target(surf.atlas_ref);
        } else {
            game.renderer.reset_target();
        }

        game.externals.load_state(self.externals);

        game.surface_fix = self.surface_fix;

        game.compiler = self.compiler;
        game.rand = self.rand;
        game.input = self.input;
        game.assets = self.assets;
        game.event_holders = self.event_holders;
        game.custom_draw_objects = self.custom_draw_objects;
        game.background_colour = self.background_colour;
        game.last_instance_id = self.last_instance_id;
        game.last_tile_id = self.last_tile_id;
        game.view_current = self.view_current;
        game.particles = self.particles;
        game.room = self.room;
        game.stored_rooms = self.stored_rooms;
        game.room_order = self.room_order;
        game.user_transitions = self.user_transitions;
        game.globals = self.globals;
        game.globalvars = self.globalvars;
        game.game_start = self.game_start;
        game.stacks = self.stacks;
        game.queues = self.queues;
        game.lists = self.lists;
        game.maps = self.maps;
        game.priority_queues = self.priority_queues;
        game.grids = self.grids;
        game.ds_precision = self.ds_precision;
        game.mpgrids = self.mpgrids;
        game.draw_font_id = self.draw_font_id;
        game.draw_colour = self.draw_colour;
        game.draw_alpha = self.draw_alpha;
        game.draw_halign = self.draw_halign;
        game.draw_valign = self.draw_valign;
        game.surfaces = self.surfaces;
        game.surface_target = self.surface_target;
        game.models = self.models;
        game.model_matrix_stack = self.model_matrix_stack;
        game.auto_draw = self.auto_draw;
        game.uninit_fields_are_zero = self.uninit_fields_are_zero;
        game.uninit_args_are_zero = self.uninit_args_are_zero;
        game.potential_step_settings = self.potential_step_settings;
        game.fps = self.fps;
        game.frame_counter = self.frame_counter;
        game.transition_kind = self.transition_kind;
        game.transition_steps = self.transition_steps;
        game.cursor_sprite = self.cursor_sprite;
        game.cursor_sprite_frame = self.cursor_sprite_frame;
        game.score = self.score;
        game.score_capt = self.score_capt;
        game.score_capt_d = self.score_capt_d;
        game.has_set_show_score = self.has_set_show_score;
        game.lives = self.lives;
        game.lives_capt = self.lives_capt;
        game.lives_capt_d = self.lives_capt_d;
        game.health = self.health;
        game.health_capt = self.health_capt;
        game.health_capt_d = self.health_capt_d;
        game.error_occurred = self.error_occurred;
        game.error_last = self.error_last;
        game.game_id = self.game_id;
        game.program_directory = self.program_directory;
        game.included_files = self.included_files;
        game.gm_version = self.gm_version;
        game.clock = self.clock;
        game.audio.set_state(self.audio_state);
        game.scaling = self.scaling;
        game.unscaled_width = self.unscaled_width;
        game.unscaled_height = self.unscaled_height;
        (self.replay, self.renderer_state)
    }

    pub fn write_preview(&self, path: &Path) -> image::ImageResult<()> {
        practice_preview(self.window_width, self.window_height, &self.screenshot)
            .save_with_format(path, image::ImageFormat::Png)
    }

    pub fn restore_practice(mut self, game: &mut Game, cold_start: bool) {
        self.input.resume_live_input(&game.input);
        let program_directory = game.program_directory.clone();
        let playback = self.practice_audio.take();
        let external_audio = self.practice_external_audio.take();
        let (_, renderer) = self.load_into(game);
        game.program_directory = program_directory;
        game.scene_change = None;
        if cold_start {
            game.resize_os_window(game.unscaled_width, game.unscaled_height);
        }
        game.practice_fit_window = !cold_start;
        // The saved colour and depth buffers become the live game framebuffer.
        game.renderer.activate_stored();
        if let Some(surface) = game.surface_target.and_then(|id| game.surfaces.get(id)) {
            game.renderer.set_target(surface.atlas_ref);
        }
        game.renderer.set_state(&renderer);
        if let Some(playback) = playback {
            game.audio.restore_playback(playback, &game.assets.sounds, game.clock.as_nanos());
        } else {
            game.audio.stop_all();
        }
        let program = game.decode_str(game.program_directory.as_ref()).into_owned();
        game.audio.restore_external(external_audio, Path::new(&program));
    }

    /// Consumes this SaveState and returns just its Replay component.
    pub fn into_replay(self) -> Replay {
        self.replay
    }

    /// Loads a SaveState from a file. The format will always match the one used by `save_to_file()`.
    pub fn from_file(path: &PathBuf, buffer: &mut Buffer) -> Result<Self, ReadError> {
        Self::read_with_header(path, buffer, &[])
    }

    pub fn read_with_header(path: &Path, buffer: &mut Buffer, header: &[u8]) -> Result<Self, ReadError> {
        let open = || {
            let mut file = File::open(path)?;
            read_header(&mut file, header)?;
            Ok(file)
        };
        match open().map(|f| (f.metadata().map(|m| m.len() as usize + 1).unwrap_or(0), f)) {
            Ok((init_size, mut file)) => {
                buffer.lz4_buf.clear();
                buffer.lz4_buf.reserve(init_size);
                match file.read_to_end(&mut buffer.lz4_buf) {
                    Ok(_) => {
                        match (buffer.lz4_buf.as_slice().read_u64::<LE>().map(|x| x as usize), buffer.lz4_buf.get(8..))
                        {
                            (Ok(len), Some(block)) => {
                                buffer.bin_buf.clear();
                                if len == 0 || len > i32::MAX as usize || len > block.len().saturating_mul(255) {
                                    return Err(ReadError::IOErr(io::Error::new(io::ErrorKind::InvalidData, "invalid snapshot size")));
                                }
                                buffer.bin_buf.try_reserve(len).map_err(|e| ReadError::IOErr(io::Error::other(e)))?;
                                buffer.bin_buf.resize(len, 0);
                                match lz4::decompress(block, buffer.bin_buf.as_mut_slice()) {
                                    Ok(len) => {
                                        buffer.bin_buf.truncate(len);
                                        let mut data = io::Cursor::new(buffer.bin_buf.as_slice());
                                        let mut state: Self = bincode::deserialize_from(&mut data)
                                            .map_err(ReadError::DeserializeErr)?;
                                        if !header.is_empty() {
                                            state.externals.placeholders = read_tail(&mut data)
                                                .map_err(ReadError::DeserializeErr)?.unwrap_or_default();
                                            if !has_gm82_tail(&data) {
                                                state.practice_audio = read_tail(&mut data)
                                                    .map_err(ReadError::DeserializeErr)?;
                                            }
                                            if !has_gm82_tail(&data) {
                                                state.practice_external_audio = read_external_audio(&mut data)
                                                    .map_err(ReadError::DeserializeErr)?;
                                            }
                                        }
                                        state.externals.gm82 = read_gm82(&mut data)
                                            .map_err(ReadError::DeserializeErr)?.unwrap_or_default();
                                        Ok(state)
                                    },
                                    Err(err) => Err(ReadError::DecompressErr(err)),
                                }
                            },
                            (Ok(_), None) => Err(ReadError::IOErr(io::Error::from(io::ErrorKind::UnexpectedEof))),
                            (Err(err), _) => Err(ReadError::IOErr(err)),
                        }
                    },
                    Err(err) => Err(ReadError::IOErr(err)),
                }
            },
            Err(err) => Err(ReadError::IOErr(err)),
        }
    }

    /// Saves a SaveState to a file. The SaveState object is formatted with Serde/bincode and compressed with lz4.
    /// A Buffer object is needed for the lz4 compression. Ideally, the same buffer should be re-used on each call.
    pub fn save_to_file(&self, path: &PathBuf, buffer: &mut Buffer) -> Result<(), WriteError> {
        self.save_with_header(path, buffer, &[])
    }

    pub fn save_with_header(&self, path: &Path, buffer: &mut Buffer, header: &[u8]) -> Result<(), WriteError> {
        buffer.bin_buf.clear();
        buffer.lz4_buf.clear();
        let serialize = |data: &mut Vec<u8>| {
            bincode::serialize_into(&mut *data, self)?;
            if !header.is_empty() {
                bincode::serialize_into(&mut *data, &self.externals.placeholders)?;
                if let Some(audio) = &self.practice_audio {
                    bincode::serialize_into(&mut *data, audio)?;
                    if let Some(external) = &self.practice_external_audio {
                        data.extend_from_slice(b"IWEXTA01");
                        bincode::serialize_into(&mut *data, external)?;
                    }
                }
            }
            if !self.externals.gm82.is_empty() {
                data.extend_from_slice(GM82_TAG);
                bincode::serialize_into(data, &self.externals.gm82)?;
            }
            Ok(())
        };
        match serialize(&mut buffer.bin_buf) {
            Ok(()) => {
                match lz4::compress_to_vec(buffer.bin_buf.as_slice(), buffer.lz4_buf.as_mut(), lz4::ACC_LEVEL_DEFAULT) {
                    Ok(_length) => {
                        match OpenOptions::new().create(true).write(true).truncate(true).open(path).and_then(|mut f| {
                            f.write_all(header)
                                .and_then(|_| f.write_u64::<LE>(buffer.bin_buf.len() as u64))
                                .and_then(|_| f.write_all(buffer.lz4_buf.as_slice()))
                        }) {
                            Ok(()) => Ok(()),
                            Err(e) => Err(WriteError::IOErr(e)),
                        }
                    },
                    Err(err) => Err(WriteError::CompressErr(err)),
                }
            },
            Err(err) => Err(WriteError::SerializeErr(err)),
        }
    }
}

pub struct Buffer {
    bin_buf: Vec<u8>,
    lz4_buf: Vec<u8>,
}

impl Buffer {
    pub fn new() -> Self {
        Self { bin_buf: Vec::new(), lz4_buf: Vec::new() }
    }
}

#[derive(Debug)]
pub enum ReadError {
    IOErr(io::Error),
    DecompressErr(lzzzz::Error),
    DeserializeErr(Box<bincode::ErrorKind>),
}

#[derive(Debug)]
pub enum WriteError {
    IOErr(io::Error),
    CompressErr(lzzzz::Error),
    SerializeErr(Box<bincode::ErrorKind>),
}

fn read_header(mut data: impl Read, header: &[u8]) -> io::Result<()> {
    let mut actual = vec![0; header.len()];
    data.read_exact(&mut actual)?;
    if actual != header {
        return Err(io::Error::new(io::ErrorKind::InvalidData, "different game or snapshot format"));
    }
    Ok(())
}

// Older practice slots may end after the engine state or after the external placeholders.
fn read_tail<T: serde::de::DeserializeOwned>(data: &mut io::Cursor<&[u8]>) -> bincode::Result<Option<T>> {
    if data.position() == data.get_ref().len() as u64 {
        return Ok(None);
    }
    bincode::deserialize_from(data).map(Some)
}

fn read_external_audio(data: &mut io::Cursor<&[u8]>) -> bincode::Result<Option<audio_emu::Snapshot>> {
    match read_tail::<[u8; 8]>(data)? {
        None => Ok(None),
        Some(tag) if &tag == b"IWEXTA01" => bincode::deserialize_from(data).map(Some),
        Some(_) => Err(bincode::ErrorKind::Custom("unknown external audio snapshot version".into()).into()),
    }
}

const GM82_V1_TAG: &[u8; 8] = b"IWGM8201";
const GM82_TAG: &[u8; 8] = b"IWGM8202";

fn has_gm82_tail(data: &io::Cursor<&[u8]>) -> bool {
    data.get_ref().get(data.position() as usize..)
        .is_some_and(|tail| tail.starts_with(GM82_TAG) || tail.starts_with(GM82_V1_TAG))
}

fn read_gm82(data: &mut io::Cursor<&[u8]>) -> bincode::Result<Option<external::gm82::Snapshot>> {
    match read_tail::<[u8; 8]>(data)? {
        None => Ok(None),
        Some(tag) if &tag == GM82_V1_TAG => external::gm82::Snapshot::read_v1(data).map(Some),
        Some(tag) if &tag == GM82_TAG => bincode::deserialize_from(data).map(Some),
        Some(_) => Err(bincode::ErrorKind::Custom("unknown GM8.2 snapshot version".into()).into()),
    }
}

fn practice_preview(width: u32, height: u32, pixels: &[u8]) -> image::RgbaImage {
    let mut rgba = image::RgbaImage::from_raw(width, height, pixels.to_vec())
        .expect("savestate framebuffer dimensions");
    // The live framebuffer already stores the top row first.
    for pixel in rgba.pixels_mut() {
        pixel.0[3] = 255;
    }
    rgba
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn practice_audio_reads_legacy_header_and_optional_tail() {
        let header = format!("IWGMK01\n{}\n", "a".repeat(64));
        for placeholders in [None, Some(vec![Some(gml::Value::from(7))])] {
            let mut bytes = header.as_bytes().to_vec();
            if let Some(values) = &placeholders {
                bincode::serialize_into(&mut bytes, values).unwrap();
            }
            let mut data = io::Cursor::new(bytes.as_slice());
            read_header(&mut data, header.as_bytes()).unwrap();
            assert_eq!(read_tail::<Vec<Option<gml::Value>>>(&mut data).unwrap(), placeholders);
            assert!(read_tail::<AudioPlayback>(&mut data).unwrap().is_none());
        }
        assert!(read_header(header.as_bytes(), &vec![0; header.len()]).is_err());
    }

    #[test]
    fn external_audio_tail_is_optional_and_versioned() {
        assert!(read_external_audio(&mut io::Cursor::new(&[])).unwrap().is_none());
        let mut bytes = b"IWEXTA01".to_vec();
        bincode::serialize_into(&mut bytes, &audio_emu::Snapshot::default()).unwrap();
        assert!(read_external_audio(&mut io::Cursor::new(bytes.as_slice())).unwrap().is_some());
        assert!(read_external_audio(&mut io::Cursor::new(&bytes[..bytes.len() - 1])).is_err());
        assert!(read_external_audio(&mut io::Cursor::new(b"IWEXTA99")).is_err());
    }

    #[test]
    fn gm82_tail_follows_external_audio_and_is_optional_for_legacy_slots() {
        let mut bytes = b"IWEXTA01".to_vec();
        bincode::serialize_into(&mut bytes, &audio_emu::Snapshot::default()).unwrap();
        let mut old = io::Cursor::new(bytes.as_slice());
        assert!(read_external_audio(&mut old).unwrap().is_some());
        assert!(read_gm82(&mut old).unwrap().is_none());

        bytes.extend_from_slice(GM82_TAG);
        bincode::serialize_into(&mut bytes, &external::gm82::Snapshot::default()).unwrap();
        let mut new = io::Cursor::new(bytes.as_slice());
        assert!(read_external_audio(&mut new).unwrap().is_some());
        assert!(has_gm82_tail(&new));
        assert!(read_gm82(&mut new).unwrap().unwrap().is_empty());
        assert_eq!(new.position() as usize, bytes.len());
        assert!(read_gm82(&mut io::Cursor::new(GM82_TAG.as_slice())).is_err());
    }

    #[test]
    fn practice_preview_keeps_framebuffer_row_order() {
        let image = practice_preview(1, 2, &[255, 0, 0, 0, 0, 0, 255, 0]);
        assert_eq!(image.get_pixel(0, 0).0, [255, 0, 0, 255]);
        assert_eq!(image.get_pixel(0, 1).0, [0, 0, 255, 255]);
    }
}
