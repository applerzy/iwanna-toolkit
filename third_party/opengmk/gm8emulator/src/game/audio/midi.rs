mod dls;

use super::SoundParams;
use byteorder::{ReadBytesExt, BE};
use dls::{Bank, Region, Wave};
use serde::{Deserialize, Serialize};
use std::{
    num::{NonZeroU16, NonZeroU32},
    sync::{atomic::{AtomicU32, Ordering}, Arc, OnceLock},
};
use udon::source::{ChannelCount, Sample, SampleRate, Source};

const RATE: u32 = 44_100;

#[derive(Clone, Serialize, Deserialize)]
pub(super) struct Song {
    events: Box<[(u64, [u8; 3])]>,
    frames: u64,
}

#[derive(Clone, Copy)]
enum Event {
    Tempo(u32),
    Message([u8; 3]),
}

impl Song {
    pub(super) fn read(mut file: &[u8]) -> Option<Self> {
        let mut header = take_chunk(&mut file, b"MThd")?;
        let format = header.read_u16::<BE>().ok()?;
        let tracks = header.read_u16::<BE>().ok()?;
        let division = header.read_u16::<BE>().ok()?;
        if !matches!((format, tracks), (0, 1) | (1, 1..)) || division == 0 {
            return None;
        }

        let mut events = Vec::new();
        let mut end = 0;
        for _ in 0..tracks {
            end = end.max(read_track(take_chunk(&mut file, b"MTrk")?, &mut events)?);
        }
        events.sort_by_key(|&(tick, _)| tick);

        let timecode = division & 0x8000 != 0;
        let (mut tick_length, denominator) = if timecode {
            let ticks_per_frame = u128::from(division & 0xff);
            let (num, den) = match (division >> 8) as i8 {
                -24 => (24, 1),
                -25 => (25, 1),
                -29 => (30_000, 1001),
                -30 => (30, 1),
                _ => return None,
            };
            if ticks_per_frame == 0 {
                return None;
            }
            (den, num * ticks_per_frame)
        } else {
            (500_000, u128::from(division) * 1_000_000)
        };
        let mut clock = 0;
        let mut last_tick = 0;
        let mut messages = Vec::new();
        for (tick, event) in events {
            clock += u128::from(tick - last_tick) * tick_length;
            last_tick = tick;
            match event {
                Event::Tempo(tempo) if !timecode => tick_length = u128::from(tempo),
                Event::Tempo(_) => (),
                Event::Message(message) => {
                    let frame = u64::try_from(clock * u128::from(RATE) / denominator).ok()?;
                    messages.push((frame, message));
                },
            }
        }
        clock += u128::from(end - last_tick) * tick_length;
        let frames = u64::try_from((clock * u128::from(RATE)).div_ceil(denominator)).ok()?;
        (frames != 0).then_some(Self { events: messages.into_boxed_slice(), frames })
    }

    pub(super) fn duration_ns(&self) -> u128 {
        u128::from(self.frames) * 1_000_000_000 / u128::from(RATE)
    }
}

fn take_chunk<'a>(bytes: &mut &'a [u8], tag: &[u8; 4]) -> Option<&'a [u8]> {
    *bytes = bytes.strip_prefix(tag)?;
    let len = bytes.read_u32::<BE>().ok()? as usize;
    take(bytes, len)
}

fn take<'a>(bytes: &mut &'a [u8], len: usize) -> Option<&'a [u8]> {
    let chunk = bytes.get(..len)?;
    *bytes = &bytes[len..];
    Some(chunk)
}

fn vlq(bytes: &mut &[u8]) -> Option<u32> {
    let mut value = 0;
    for _ in 0..4 {
        let byte = bytes.read_u8().ok()?;
        value = (value << 7) | u32::from(byte & 0x7f);
        if byte < 0x80 {
            return Some(value);
        }
    }
    None
}

fn read_track(mut track: &[u8], events: &mut Vec<(u64, Event)>) -> Option<u64> {
    let mut tick = 0;
    let mut running = 0;
    while !track.is_empty() {
        tick += u64::from(vlq(&mut track)?);
        let mut status = *track.first()?;
        if status >= 0x80 {
            track = &track[1..];
            running = if status < 0xf0 { status } else { 0 };
        } else {
            status = running;
        }
        match status {
            0xff => {
                let kind = track.read_u8().ok()?;
                let len = vlq(&mut track)? as usize;
                let data = take(&mut track, len)?;
                match (kind, data) {
                    (0x2f, []) => break,
                    (0x51, [a, b, c]) => {
                        let tempo = u32::from_be_bytes([0, *a, *b, *c]);
                        if tempo != 0 {
                            events.push((tick, Event::Tempo(tempo)));
                        }
                    },
                    _ => (),
                }
            },
            0xf0 | 0xf7 => {
                let len = vlq(&mut track)? as usize;
                let data = take(&mut track, len)?;
                if matches!(data, [0x7e, _, 0x09, 0x01 | 0x03, 0xf7]) {
                    events.push((tick, Event::Message([0xff, 0, 0])));
                }
            },
            0x80..=0xef => {
                let len = if matches!(status >> 4, 0xc | 0xd) { 1 } else { 2 };
                let data = take(&mut track, len)?;
                if data.iter().any(|&byte| byte >= 0x80) {
                    return None;
                }
                events.push((tick, Event::Message([status, data[0], data.get(1).copied().unwrap_or(0)])));
            },
            _ => return None,
        }
    }
    Some(tick)
}

pub(super) fn available() -> bool {
    system_bank().is_some()
}

fn system_bank() -> Option<&'static Bank> {
    static BANK: OnceLock<Option<Bank>> = OnceLock::new();
    BANK.get_or_init(|| {
        #[cfg(windows)]
        {
            let path = std::path::PathBuf::from(std::env::var_os("SystemRoot")?).join("System32/drivers/gm.dls");
            std::fs::read(path).ok().and_then(|bytes| Bank::read(&bytes))
        }
        #[cfg(not(windows))]
        None
    }).as_ref()
}

#[derive(Clone, Copy)]
struct Channel {
    bank: u32,
    program: u8,
    volume: u8,
    expression: u8,
    pan: u8,
    hold: bool,
    bend: i16,
    bend_range: u8,
    rpn: (u8, u8),
}

impl Default for Channel {
    fn default() -> Self {
        Self { bank: 0, program: 0, volume: 100, expression: 127, pan: 64, hold: false, bend: 0, bend_range: 2,
            rpn: (127, 127) }
    }
}

struct Note {
    region: &'static Region,
    wave: &'static Wave,
    channel: usize,
    key: u8,
    velocity: f32,
    position: f64,
    age: u64,
    held: bool,
    gain: f32,
    release_step: Option<f32>,
}

impl Note {
    fn release(&mut self) {
        self.release_step.get_or_insert(self.gain / (self.region.envelope.release * RATE as f32).max(1.0));
    }

    fn mix(&mut self, output: &mut [Sample], channel: Channel, master: f32) -> bool {
        let bend = f64::from(channel.bend) / 8192.0 * f64::from(channel.bend_range);
        let pitch = f64::from(self.key) - self.region.root + bend;
        let step = f64::from(self.wave.rate) / f64::from(RATE) * 2.0f64.powf(pitch / 12.0);
        let gain = master * self.region.gain * self.velocity
            * (f32::from(channel.volume) * f32::from(channel.expression) / (127.0 * 127.0)).powi(2);
        let pan = f32::from(channel.pan) / 127.0 * std::f32::consts::FRAC_PI_2;
        let (right, left) = pan.sin_cos();
        let envelope = self.region.envelope;
        for frame in output.chunks_exact_mut(2) {
            let sample_loop = self.region.sample_loop.as_ref();
            if let Some(looping) = sample_loop {
                if self.position >= looping.end as f64 {
                    self.position = looping.start as f64 + (self.position - looping.end as f64) % looping.len() as f64;
                }
            }
            let index = self.position as usize;
            let Some(&sample) = self.wave.samples.get(index) else { return false };
            let next_index = sample_loop.filter(|looping| index + 1 == looping.end)
                .map_or(index + 1, |looping| looping.start);
            let next = self.wave.samples.get(next_index).copied().unwrap_or(sample);
            let value = f32::from(sample) + (f32::from(next) - f32::from(sample)) * self.position.fract() as f32;
            frame[0] += value * (gain * self.gain * left / 32768.0);
            frame[1] += value * (gain * self.gain * right / 32768.0);
            self.position += step;
            self.age += 1;
            if let Some(step) = self.release_step {
                self.gain -= step;
                if self.gain <= 0.0 {
                    return false;
                }
            } else {
                let time = self.age as f32 / RATE as f32;
                self.gain = if time < envelope.attack {
                    time / envelope.attack
                } else if time < envelope.attack + envelope.decay {
                    1.0 - (1.0 - envelope.sustain) * (time - envelope.attack) / envelope.decay
                } else {
                    envelope.sustain
                };
            }
        }
        true
    }
}

pub(super) struct Player {
    bank: &'static Bank,
    song: Arc<Song>,
    params: Arc<SoundParams>,
    master: Arc<AtomicU32>,
    channels: [Channel; 16],
    notes: Vec<Note>,
    frame: u64,
    next_event: usize,
}

impl Player {
    pub(super) fn new(song: Arc<Song>, params: Arc<SoundParams>, master: Arc<AtomicU32>) -> Option<Self> {
        Some(Self {
            bank: system_bank()?, song, params, master, channels: [Channel::default(); 16],
            notes: Vec::with_capacity(128), frame: 0, next_event: 0,
        })
    }

    fn message(&mut self, [status, a, b]: [u8; 3]) {
        if status == 0xff {
            self.channels.fill(Channel::default());
            self.notes.clear();
            return;
        }
        let index = usize::from(status & 0xf);
        let channel = &mut self.channels[index];
        match status >> 4 {
            0x9 if b != 0 => {
                for (region, wave) in self.bank.regions(channel.bank, channel.program, index == 9, a, b) {
                    if region.key_group != 0 {
                        self.notes.retain(|n| n.channel != index || n.region.key_group != region.key_group || n.key == a);
                    }
                    if self.notes.len() == 128 {
                        self.notes.remove(0);
                    }
                    let gain = if region.envelope.attack == 0.0 { 1.0 } else { 0.0 };
                    self.notes.push(Note {
                        region, wave, channel: index, key: a, velocity: (f32::from(b) / 127.0).powi(2),
                        position: 0.0, age: 0, held: true, gain, release_step: None,
                    });
                }
            },
            0x8 | 0x9 => {
                for note in self.notes.iter_mut().filter(|n| n.channel == index && n.key == a && n.held) {
                    note.held = false;
                    if !channel.hold {
                        note.release();
                    }
                }
            },
            0xb => match a {
                0 => channel.bank = (channel.bank & 0x7f) | (u32::from(b) << 8),
                6 if channel.rpn == (0, 0) => channel.bend_range = b.min(24),
                7 => channel.volume = b,
                10 => channel.pan = b,
                11 => channel.expression = b,
                32 => channel.bank = (channel.bank & !0x7f) | u32::from(b),
                64 => {
                    channel.hold = b >= 64;
                    if !channel.hold {
                        self.notes.iter_mut().filter(|n| n.channel == index && !n.held).for_each(Note::release);
                    }
                },
                100 => channel.rpn.1 = b,
                101 => channel.rpn.0 = b,
                120 => self.notes.retain(|n| n.channel != index),
                121 => {
                    channel.expression = 127;
                    channel.hold = false;
                    channel.bend = 0;
                    channel.rpn = (127, 127);
                    self.notes.iter_mut().filter(|n| n.channel == index && !n.held).for_each(Note::release);
                },
                123 => {
                    for note in self.notes.iter_mut().filter(|n| n.channel == index) {
                        note.held = false;
                        if !channel.hold {
                            note.release();
                        }
                    }
                },
                _ => (),
            },
            0xc => channel.program = a,
            0xe => channel.bend = (i16::from(b) << 7 | i16::from(a)) - 8192,
            _ => (),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn midi_merges_tracks_with_tempo_changes_and_running_status() {
        let file = b"MThd\0\0\0\x06\0\x01\0\x02\0\x60\
            MTrk\0\0\0\x0b\x60\xff\x51\x03\x0f\x42\x40\x60\xff\x2f\0\
            MTrk\0\0\0\x0f\0\xc0\x0a\0\x90\x3c\x70\x81\x40\x3c\0\0\xff\x2f\0";
        let song = Song::read(file).unwrap();
        assert_eq!(&*song.events, &[(0, [0xc0, 10, 0]), (0, [0x90, 60, 112]), (66_150, [0x90, 60, 0])]);
        assert_eq!(song.duration_ns(), 1_500_000_000);
        assert!(Song::read(&file[..file.len() - 1]).is_none());
        assert!(vlq(&mut &[0x80, 0x80, 0x80, 0x80, 0][..]).is_none());
    }
}

impl Source for Player {
    fn channel_count(&self) -> ChannelCount {
        NonZeroU16::new(2).unwrap()
    }

    fn sample_rate(&self) -> SampleRate {
        NonZeroU32::new(RATE).unwrap()
    }

    fn write_samples(&mut self, output: &mut [Sample]) -> usize {
        let frames = (output.len() as u64 / 2).min(self.song.frames - self.frame);
        let end = self.frame + frames;
        let volume = f32::from_bits(self.params.volume.load(Ordering::Acquire))
            * f32::from_bits(self.master.load(Ordering::Acquire));
        let mut output = &mut output[..frames as usize * 2];
        output.fill(0.0);
        while self.frame < end {
            if let Some(&(frame, message)) = self.song.events.get(self.next_event) {
                if frame <= self.frame {
                    self.message(message);
                    self.next_event += 1;
                    continue;
                }
            }
            let next = self.song.events.get(self.next_event).map_or(end, |&(frame, _)| frame.min(end));
            let count = (next - self.frame) as usize * 2;
            let (head, tail) = output.split_at_mut(count);
            self.notes.retain_mut(|note| note.mix(head, self.channels[note.channel], volume));
            self.frame = next;
            output = tail;
        }
        frames as usize * 2
    }

    fn reset(&mut self) {
        self.channels.fill(Channel::default());
        self.notes.clear();
        self.frame = 0;
        self.next_event = 0;
    }
}
