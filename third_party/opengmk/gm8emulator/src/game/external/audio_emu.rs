mod tracker;
mod pack;
mod pcm;

use self::pcm::{Cache, Format, Pcm};
use crate::{game::{audio::mixer::MixerHandle, log_text}, gml::Value};
use serde::{Deserialize, Serialize};
use std::{
    collections::BTreeMap,
    path::{Path, PathBuf},
    sync::Arc,
};

// Source frames in Q32.32. The fractional phase survives a snapshot, including
// when the output device and source run at different sample rates.
const FRAME: u64 = 1 << 32;
const PCM_FRAME_BYTES: u64 = 4;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(in crate::game) enum Library {
    Fmod,
    SuperSound,
}

impl Library {
    pub fn from_dll(dll: &str) -> Option<Self> {
        let name = dll.rsplit(['/', '\\']).next()?;
        if name.eq_ignore_ascii_case("gmfmodsimple.dll") || name.eq_ignore_ascii_case("gm82snd.dll") {
            Some(Self::Fmod)
        } else if name.eq_ignore_ascii_case("ssound.dll") || name.eq_ignore_ascii_case("supersound.dll") {
            Some(Self::SuperSound)
        } else {
            None
        }
    }
}

#[derive(Clone, Copy, Serialize, Deserialize)]
struct Controls {
    volume: f64,
    pan: f64,
    pitch: f64,
    frequency: f64,
    paused: bool,
    muted: bool,
}

impl Default for Controls {
    fn default() -> Self {
        Self { volume: 1.0, pan: 0.0, pitch: 1.0, frequency: 0.0, paused: false, muted: false }
    }
}

#[derive(Clone, Serialize, Deserialize)]
struct Sound {
    original: String,
    canonical: PathBuf,
    password: Option<Arc<[u8]>>,
    group: usize,
    max_volume: f64,
    loop_count: Option<i32>,
    loop_start: f64,
    loop_end: f64,
    controls: Controls,
    ss_volume: i32,
    ss_pan: i32,
    idle_position: u64,
}

impl Sound {
    fn new(original: String, canonical: PathBuf, password: Option<Arc<[u8]>>) -> Self {
        Self {
            original, canonical, password, group: 0, max_volume: 1.0, loop_count: None,
            loop_start: 0.0, loop_end: 1.0, controls: Controls::default(),
            ss_volume: 0, ss_pan: 0, idle_position: 0,
        }
    }
}

#[derive(Clone, Serialize, Deserialize)]
struct Channel {
    sound: u32,
    cursor: u64,
    resample_remainder: u32,
    resample_rate: u32,
    remaining_loops: i32,
    controls: Controls,
    #[serde(skip)]
    pcm: Option<Arc<Pcm>>,
}

#[derive(Clone, Serialize, Deserialize)]
struct Bank {
    sounds: BTreeMap<u32, Sound>,
    channels: BTreeMap<u32, Channel>,
    next_sound: u32,
    next_channel: u32,
    master: f64,
    password: Arc<[u8]>,
    groups: [Controls; 5],
}

impl Default for Bank {
    fn default() -> Self {
        Self {
            sounds: BTreeMap::new(), channels: BTreeMap::new(), next_sound: 1, next_channel: 1,
            master: 1.0, password: Arc::default(), groups: [Controls::default(); 5],
        }
    }
}

impl Bank {
    fn add(&mut self, sound: Sound) -> u32 {
        let id = self.next_sound;
        self.next_sound += 1;
        self.sounds.insert(id, sound);
        id
    }

    fn free(&mut self, sound: u32) -> bool {
        self.channels.retain(|_, channel| channel.sound != sound);
        self.sounds.remove(&sound).is_some()
    }

    fn play(&mut self, library: Library, sound_id: u32, pcm: Arc<Pcm>, looping: bool, paused: bool) -> u32 {
        let Some(sound) = self.sounds.get_mut(&sound_id) else { return 0 };
        let id = match library {
            Library::Fmod => {
                let id = self.next_channel;
                self.next_channel += 1;
                id
            },
            Library::SuperSound => sound_id,
        };
        let cursor = std::mem::take(&mut sound.idle_position).min(pcm.frames() * FRAME - 1);
        let mut controls = sound.controls;
        controls.paused = paused;
        if controls.frequency == 0.0 {
            controls.frequency = f64::from(pcm.rate);
        }
        self.channels.insert(id, Channel {
            sound: sound_id,
            cursor,
            resample_remainder: 0,
            resample_rate: 0,
            remaining_loops: sound.loop_count.unwrap_or(if looping { -1 } else { 0 }),
            controls,
            pcm: Some(pcm),
        });
        id
    }
}

#[derive(Clone, Default, Serialize, Deserialize)]
pub(in crate::game) struct Snapshot {
    fmod: Bank,
    ss: Bank,
}

impl Snapshot {
    fn banks(&self) -> [(Library, &Bank); 2] {
        [(Library::Fmod, &self.fmod), (Library::SuperSound, &self.ss)]
    }

    fn bank(&mut self, library: Library) -> &mut Bank {
        match library {
            Library::Fmod => &mut self.fmod,
            Library::SuperSound => &mut self.ss,
        }
    }

    pub fn log(&self, event: &str, slot: u8, rendered: u64) {
        for (library, bank) in self.banks() {
            if bank.sounds.is_empty() {
                continue;
            }
            eprintln!("[EXT_AUDIO_STATE] event={event} slot={slot} library={library:?} sounds={} voices={} nonzero_frames={rendered}",
                bank.sounds.len(), bank.channels.len());
            for (id, channel) in &bank.channels {
                let sound = &bank.sounds[&channel.sound];
                eprintln!("[EXT_AUDIO_CURSOR] event={event} slot={slot} library={library:?} id={id} cursor={} phase={}/{} loops={} paused={} file={}",
                    channel.cursor, channel.resample_remainder, channel.resample_rate,
                    channel.remaining_loops, channel.controls.paused, log_text(&sound.original));
            }
        }
    }
}

#[derive(Default)]
pub(in crate::game) struct Playback {
    pub state: Snapshot,
    pub trace: bool,
    pub nonzero_frames: u64,
}

impl Playback {
    pub fn mix(&mut self, buffer: &mut [f32], rate: u32, channels: usize) {
        for (library, bank) in [(Library::Fmod, &mut self.state.fmod), (Library::SuperSound, &mut self.state.ss)] {
            let mut nonzero = 0;
            bank.channels.retain(|_, channel| {
                let sound = &bank.sounds[&channel.sound];
                let group = bank.groups[sound.group];
                if channel.controls.paused || group.paused {
                    return true;
                }
                let pcm = channel.pcm.as_ref().unwrap();
                let end = pcm.frames() * FRAME;
                let loop_start = (sound.loop_start * pcm.frames() as f64) as u64 * FRAME;
                let loop_end = ((sound.loop_end * pcm.frames() as f64).ceil() as u64 * FRAME).max(loop_start + FRAME);
                let controls = channel.controls;
                let frequency = if group.frequency > 0.0 { group.frequency } else { controls.frequency };
                let numerator = ((frequency * controls.pitch * group.pitch).clamp(0.0, f64::from(rate) * 64.0)
                    * FRAME as f64).round() as u64;
                let step = numerator / u64::from(rate);
                let remainder = numerator % u64::from(rate);
                if channel.resample_rate != rate {
                    channel.resample_remainder = if channel.resample_rate == 0 { 0 } else {
                        (u64::from(channel.resample_remainder) * u64::from(rate) / u64::from(channel.resample_rate)) as u32
                    };
                    channel.resample_rate = rate;
                }
                let volume = if group.muted || controls.muted { 0.0 }
                    else { (bank.master * group.volume * controls.volume * sound.max_volume) as f32 };
                let pan = (controls.pan + group.pan).clamp(-1.0, 1.0);
                let attenuate = |amount: f64| match library {
                    Library::Fmod => 1.0 - amount as f32,
                    Library::SuperSound => ds_gain(-(amount * 10_000.0) as i32) as f32,
                };
                let gains = [volume * attenuate(pan.max(0.0)), volume * attenuate((-pan).max(0.0))];
                for out in buffer.chunks_mut(channels) {
                    if channel.cursor >= end {
                        break;
                    }
                    let frame = channel.cursor / FRAME;
                    if volume != 0.0 {
                        let next = if channel.remaining_loops != 0 && frame + 1 == loop_end / FRAME {
                            loop_start / FRAME
                        } else {
                            (frame + 1).min(pcm.frames() - 1)
                        };
                        let [left, right] = pcm.frame(frame);
                        let [next_left, next_right] = pcm.frame(next);
                        let phase = (channel.cursor % FRAME) as f32 / FRAME as f32;
                        let left = (left + (next_left - left) * phase) * gains[0];
                        let right = (right + (next_right - right) * phase) * gains[1];
                        let center = (left + right) * 0.5;
                        if out.len() == 1 {
                            out[0] += center;
                        } else {
                            out[0] += left;
                            out[1] += right;
                        }
                        nonzero += u64::from(self.trace && (left != 0.0 || right != 0.0));
                    }
                    let phase = u64::from(channel.resample_remainder) + remainder;
                    let next = channel.cursor.saturating_add(step + phase / u64::from(rate));
                    channel.resample_remainder = (phase % u64::from(rate)) as u32;
                    channel.cursor = if channel.remaining_loops != 0 && channel.cursor < loop_end && next >= loop_end {
                        let span = loop_end - loop_start;
                        let crossed = 1 + (next - loop_end) / span;
                        let loops = if channel.remaining_loops < 0 {
                            crossed
                        } else {
                            let used = crossed.min(channel.remaining_loops as u64);
                            channel.remaining_loops -= used as i32;
                            used
                        };
                        next - loops * span
                    } else {
                        next
                    };
                }
                channel.cursor < end
            });
            self.nonzero_frames += nonzero;
        }
    }
}

#[derive(Default)]
pub(in crate::game) struct Emulator {
    cache: Cache,
    trace: bool,
}

impl Emulator {
    pub fn new() -> Self {
        Self { trace: std::env::var_os("OPENGMK_AUDIO_TRACE").is_some_and(|value| value == "1"), ..Self::default() }
    }

    pub fn trace(&self) -> bool {
        self.trace
    }

    pub fn restore(&mut self, state: &mut Snapshot, program: &Path) {
        for bank in [&mut state.fmod, &mut state.ss] {
            bank.sounds.retain(|_, sound| {
                sound.group < bank.groups.len()
                    && (0.0..sound.loop_end).contains(&sound.loop_start)
                    && (0.0..=1.0).contains(&sound.loop_end)
            });
            bank.channels.retain(|_, channel| {
                let Some(sound) = bank.sounds.get(&channel.sound) else { return false };
                channel.pcm = self.load_pcm(sound, program);
                channel.pcm.as_ref().is_some_and(|pcm| channel.cursor < pcm.frames() * FRAME)
            });
        }
    }

    fn load_pcm(&mut self, sound: &Sound, program: &Path) -> Option<Arc<Pcm>> {
        let path = resolve(&sound.original, program).unwrap_or_else(|_| sound.canonical.clone());
        match self.cache.get(path, sound.password.clone()) {
            Ok(pcm) => Some(pcm),
            Err(error) => {
                eprintln!("[EXT_AUDIO_ERROR] file={} error={error}", log_text(&sound.original));
                None
            },
        }
    }

    fn add(
        &mut self, library: Library, symbol: &str, original: String, program: &Path, password: Arc<[u8]>,
        access: impl FnOnce(Sound) -> u32,
    ) -> f64 {
        let result = (|| {
            let canonical = resolve(&original, program)?;
            let (format, deferred, encrypted) = Format::probe(&canonical, &password)?;
            let password = encrypted.then_some(password);
            // A room may register an entire soundtrack while needing PCM for
            // only one track. Probe compressed songs before decoding on play.
            if !deferred {
                self.cache.get(canonical.clone(), password.clone())?;
            }
            let id = access(Sound::new(original.clone(), canonical, password));
            if self.trace {
                eprintln!("[EXT_AUDIO_ADD] library={library:?} symbol={symbol} id={id} format={format:?} file={}", log_text(&original));
            }
            Ok::<_, std::io::Error>(f64::from(id))
        })();
        result.unwrap_or_else(|error| {
            eprintln!("[EXT_AUDIO_ERROR] library={library:?} symbol={symbol} file={} error={error}", log_text(&original));
            0.0
        })
    }

    pub fn call(
        &mut self, mixer: &MixerHandle,
        library: Library, symbol: &str, args: &[Value], filename: Option<String>, program: &Path,
    ) -> Value {
        if library == Library::SuperSound && symbol.eq_ignore_ascii_case("SS_Init") {
            return "Yes".into();
        }
        let symbol = symbol.to_ascii_lowercase();
        let number = |index: usize| {
            let value = match args.get(index) {
                Some(Value::Real(real)) => f64::from(*real),
                Some(Value::Str(string)) => std::str::from_utf8(string.as_ref()).ok()
                    .and_then(|text| text.trim().parse().ok()).unwrap_or_default(),
                None => 0.0,
            };
            if value.is_finite() { value } else { 0.0 }
        };
        let id = number(0) as u32;
        let arg = number(1);
        let result = match symbol.as_str() {
            "fmodsetpassword" => {
                let password = args.first().map(<&[u8]>::from).unwrap_or_default();
                let end = password.iter().position(|&byte| byte == 0).unwrap_or(password.len());
                mixer.external(|playback| playback.state.bank(library).password = Arc::from(&password[..end]));
                1.0
            },
            "fmodsoundadd" | "ss_loadsound" => {
                let original = filename.unwrap_or_default();
                let password = mixer.external(|playback| playback.state.bank(library).password.clone());
                self.add(library, &symbol, original, program, password, |sound| {
                    mixer.external(|playback| playback.state.bank(library).add(sound))
                })
            },
            "fmodsoundplay" | "fmodsoundloop" | "fmodsoundplay3d" | "fmodsoundloop3d" | "ss_playsound" | "ss_loopsound"
            | "fmodsoundgetlength" | "ss_getsoundlength" | "ss_getsoundbytespersecond" | "ss_getsoundfreq"
            | "ss_setsoundposition" => {
                let sound = mixer.external(|playback| playback.state.bank(library).sounds.get(&id).cloned());
                let missing = if symbol == "ss_getsoundfreq" || symbol == "ss_setsoundposition" { -1.0 } else { 0.0 };
                if let Some((sound, pcm)) = sound.and_then(|sound| self.load_pcm(&sound, program).map(|pcm| (sound, pcm))) {
                    match symbol.as_str() {
                        "fmodsoundgetlength" => (pcm.frames() * 1000 / u64::from(pcm.rate)) as f64,
                        "ss_getsoundlength" => (pcm.frames() * PCM_FRAME_BYTES) as f64,
                        "ss_getsoundbytespersecond" => f64::from(pcm.rate) * PCM_FRAME_BYTES as f64,
                        "ss_getsoundfreq" => if sound.controls.frequency > 0.0 { sound.controls.frequency } else { f64::from(pcm.rate) },
                        "ss_setsoundposition" => mixer.external(|playback| {
                            let bank = playback.state.bank(library);
                            let position = (arg as u64 / PCM_FRAME_BYTES).min(pcm.frames() - 1) * FRAME;
                            if let Some(channel) = bank.channels.get_mut(&id) {
                                channel.cursor = position;
                                channel.resample_remainder = 0;
                            } else {
                                bank.sounds.get_mut(&id).unwrap().idle_position = position;
                            }
                            1.0
                        }),
                        _ => {
                            let paused = library == Library::Fmod && number(if symbol.ends_with("3d") { 4 } else { 1 }) != 0.0;
                            let looping = symbol.contains("loop");
                            let frames = pcm.frames();
                            let rate = pcm.rate;
                            let channel = mixer.external(|playback| playback.state.bank(library).play(library, id, pcm, looping, paused));
                            if self.trace {
                                eprintln!("[EXT_AUDIO_PLAY] library={library:?} symbol={symbol} sound={id} channel={channel} frames={} rate={} file={}",
                                    frames, rate, log_text(&sound.original));
                            }
                            f64::from(channel)
                        },
                    }
                } else {
                    missing
                }
            },
            _ => mixer.external(|playback| {
                let bank = playback.state.bank(library);
                match library {
                Library::Fmod => fmod(bank, &symbol, number(0), arg, number(2)),
                Library::SuperSound => super_sound(bank, &symbol, id, arg),
                }
            }),
        };
        match library {
            Library::Fmod => result.into(),
            Library::SuperSound => (if result > 0.0 && matches!(symbol.as_str(), "ss_playsound" | "ss_loopsound") { 1.0 }
                else { result }).to_string().into(),
        }
    }
}

fn resolve(original: &str, program: &Path) -> std::io::Result<PathBuf> {
    let normalized = original.replace(['/', '\\'], std::path::MAIN_SEPARATOR_STR);
    let path = Path::new(&normalized);
    let canonical_file = |path: &Path| {
        let opened = path.canonicalize()?;
        if opened.is_file() {
            Ok(opened)
        } else {
            Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "expected an audio file"))
        }
    };
    canonical_file(path).or_else(|error| {
        if path.is_relative() && !normalized.is_empty() { canonical_file(&program.join(path)) } else { Err(error) }
    })
}

fn flag(value: bool) -> f64 {
    if value { 1.0 } else { 0.0 }
}

fn control(controls: &mut Controls, property: &str, arg: f64) -> f64 {
    match property {
        "setvolume" => controls.volume = arg.clamp(0.0, 1.0),
        "setpaused" => controls.paused = arg != 0.0,
        "setmuted" => controls.muted = arg != 0.0,
        "setfrequency" => controls.frequency = arg.clamp(1.0, 1_000_000.0),
        "setpitch" => controls.pitch = arg.clamp(0.01, 16.0),
        "setpan" => controls.pan = arg.clamp(-1.0, 1.0),
        "getvolume" => return controls.volume,
        "getpaused" => return flag(controls.paused),
        "getmuted" => return flag(controls.muted),
        "getfrequency" => return controls.frequency,
        "getpitch" => return controls.pitch,
        "getpan" => return controls.pan,
        _ => (),
    }
    1.0
}

fn fmod(bank: &mut Bank, symbol: &str, first: f64, arg: f64, third: f64) -> f64 {
    let id = first as u32;
    match symbol {
        "fmodgetlasterror" => return 0.0,
        "fmodfree" => *bank = Bank::default(),
        "fmodallstop" => bank.channels.clear(),
        "fmodmastersetvolume" => bank.master = first.clamp(0.0, 1.0),
        "fmodmastergetvolume" => return bank.master,
        "fmodsoundfree" => return flag(bank.free(id)),
        "fmodsoundgetmaxvolume" => return bank.sounds.get(&id).map_or(0.0, |sound| sound.max_volume),
        "fmodinstancestop" => return flag(bank.channels.remove(&id).is_some()),
        "fmodsoundsetgroup" | "fmodsoundsetmaxvolume" | "fmodsoundsetloopcount" | "fmodsoundsetlooppoints" => {
            let Some(sound) = bank.sounds.get_mut(&id) else { return 0.0 };
            match symbol {
                "fmodsoundsetgroup" => sound.group = (arg as usize).min(4),
                "fmodsoundsetmaxvolume" => sound.max_volume = arg.clamp(0.0, 1.0),
                "fmodsoundsetloopcount" => sound.loop_count = Some((arg as i32).max(-1)),
                _ if (0.0..=1.0).contains(&arg) && third <= 1.0 && arg < third => {
                    sound.loop_start = arg;
                    sound.loop_end = third;
                },
                _ => return 0.0,
            }
        },
        _ => {
            if let Some(property) = symbol.strip_prefix("fmodinstance") {
                let Some(channel) = bank.channels.get_mut(&id) else {
                    return if matches!(property, "setvolume" | "getvolume" | "setpaused" | "getpaused" | "setmuted"
                        | "getmuted" | "setfrequency" | "getfrequency" | "setpitch" | "getpitch" | "setpan" | "getpan"
                        | "isplaying" | "getsound" | "getloopcount" | "setloopcount" | "setposition" | "getposition"
                        | "soundgetlength") { 0.0 } else { 1.0 };
                };
                return match property {
                    "isplaying" => 1.0,
                    "getsound" => f64::from(channel.sound),
                    "soundgetlength" => {
                        let pcm = channel.pcm.as_ref().unwrap();
                        (pcm.frames() * 1000 / u64::from(pcm.rate)) as f64
                    },
                    "getloopcount" => f64::from(channel.remaining_loops),
                    "setloopcount" => { channel.remaining_loops = (arg as i32).max(-1); 1.0 },
                    "getposition" => channel.cursor as f64 / (channel.pcm.as_ref().unwrap().frames() * FRAME) as f64,
                    "setposition" => {
                        let end = channel.pcm.as_ref().unwrap().frames() * FRAME;
                        channel.cursor = ((arg.clamp(0.0, 1.0) * end as f64) as u64).min(end - FRAME);
                        channel.resample_remainder = 0;
                        1.0
                    },
                    _ => control(&mut channel.controls, property, arg),
                };
            }
            if let Some(property) = symbol.strip_prefix("fmodgroup") {
                if !(1..=4).contains(&id) {
                    return 0.0;
                }
                if property == "stop" {
                    bank.channels.retain(|_, channel| bank.sounds[&channel.sound].group != id as usize);
                } else {
                    return control(&mut bank.groups[id as usize], property, arg);
                }
            }
        },
    }
    1.0
}

fn ds_gain(volume: i32) -> f64 {
    if volume <= -10_000 { 0.0 } else { 10.0_f64.powf(f64::from(volume) / 2000.0) }
}

fn super_sound(bank: &mut Bank, symbol: &str, id: u32, arg: f64) -> f64 {
    if symbol == "ss_unload" {
        *bank = Bank::default();
        return 1.0;
    }
    if symbol == "ss_freesound" {
        return if bank.free(id) { 1.0 } else { -1.0 };
    }
    let Some(sound) = bank.sounds.get_mut(&id) else { return -1.0 };
    let channel = bank.channels.get_mut(&id);
    match symbol {
        "ss_stopsound" => {
            bank.channels.remove(&id);
            sound.idle_position = 0;
        },
        "ss_pausesound" | "ss_resumesound" => {
            if let Some(channel) = channel {
                channel.controls.paused = symbol == "ss_pausesound";
            }
        },
        "ss_setsoundvol" => {
            sound.ss_volume = (arg as i32).clamp(-10_000, 0);
            sound.controls.volume = ds_gain(sound.ss_volume);
            if let Some(channel) = channel { channel.controls.volume = sound.controls.volume; }
        },
        "ss_getsoundvol" => return f64::from(sound.ss_volume),
        "ss_setsoundpan" => {
            sound.ss_pan = (arg as i32).clamp(-10_000, 10_000);
            sound.controls.pan = f64::from(sound.ss_pan) / 10_000.0;
            if let Some(channel) = channel { channel.controls.pan = sound.controls.pan; }
        },
        "ss_getsoundpan" => return f64::from(sound.ss_pan),
        "ss_setsoundfreq" => {
            sound.controls.frequency = arg.round().clamp(100.0, 200_000.0);
            if let Some(channel) = channel { channel.controls.frequency = sound.controls.frequency; }
        },
        "ss_issoundplaying" => return flag(channel.is_some_and(|channel| !channel.controls.paused)),
        "ss_issoundlooping" => return flag(channel.is_some_and(|channel| channel.remaining_loops != 0)),
        "ss_issoundpaused" => return flag(channel.is_some_and(|channel| channel.controls.paused)),
        "ss_getsoundposition" => return (channel.map_or(sound.idle_position, |channel| channel.cursor) / FRAME * PCM_FRAME_BYTES) as f64,
        _ => return 0.0,
    }
    1.0
}
