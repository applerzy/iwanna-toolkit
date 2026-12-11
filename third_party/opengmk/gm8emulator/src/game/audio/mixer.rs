use super::SoundParams;
use crate::game::external::audio_emu;
use serde::{Deserialize, Serialize};
use std::sync::{
    atomic::{AtomicU32, Ordering},
    Arc, Mutex,
};
use udon::source::{ChannelCount, Sample, SampleRate, Source};

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub(super) struct Cursor {
    pub(super) id: i32,
    pub(super) looping: bool,
    pub(super) samples: u64,
}

pub(super) struct Voice {
    source: Box<dyn Source + Send>,
    params: Option<Arc<SoundParams>>,
    cursor: Cursor,
}

impl Voice {
    pub(super) fn new(
        source: impl Source + Send + 'static,
        params: Option<Arc<SoundParams>>,
        id: i32,
        looping: bool,
    ) -> Self {
        Self { source: Box::new(source), params, cursor: Cursor { id, looping, samples: 0 } }
    }

    pub(super) fn seek(&mut self, samples: u64) -> bool {
        if samples == 0 {
            return true;
        }
        // Rebuild the decoder and resampler history by advancing through the current pass.
        let channels = usize::from(self.source.channel_count().get());
        let mut scratch = vec![0.0; 4096_usize.max(channels) / channels * channels];
        while self.cursor.samples < samples {
            let count = (samples - self.cursor.samples).min(scratch.len() as u64) as usize;
            let written = self.source.write_samples(&mut scratch[..count]);
            self.cursor.samples += written as u64;
            if written < count {
                return false;
            }
        }
        true
    }

    fn write_samples(&mut self, mut buffer: &mut [Sample]) -> usize {
        let mut total = 0;
        loop {
            let written = self.source.write_samples(buffer);
            self.cursor.samples += written as u64;
            total += written;
            if written == buffer.len() || !self.cursor.looping || self.cursor.samples == 0 {
                return total;
            }
            self.source.reset();
            self.cursor.samples = 0;
            buffer = &mut buffer[written..];
        }
    }
}

#[derive(Default)]
struct Playback {
    mixed: Vec<Voice>,
    exclusive: Option<Voice>,
    paused: bool,
    external: audio_emu::Playback,
}

impl Playback {
    fn add(&mut self, voice: Voice) {
        if voice.params.is_some() {
            self.mixed.push(voice);
        } else {
            self.exclusive = Some(voice);
        }
    }

    fn clear(&mut self) {
        self.mixed.clear();
        self.exclusive = None;
    }
}

#[derive(Clone)]
pub struct Mixer {
    channels: ChannelCount,
    sample_rate: SampleRate,
    playback: MixerHandle,
    global_volume: Arc<AtomicU32>,
    input_buffer: Vec<Sample>,
}

#[derive(Clone, Default)]
pub(in crate::game) struct MixerHandle(Arc<Mutex<Playback>>);

impl Mixer {
    pub(super) fn has_owner(&self) -> bool {
        Arc::strong_count(&self.playback.0) > 1
    }

    pub(super) fn new(sample_rate: SampleRate, channels: ChannelCount, global_volume: Arc<AtomicU32>) -> (Self, MixerHandle) {
        let playback = MixerHandle::default();
        (Self { channels, sample_rate, playback: playback.clone(), global_volume, input_buffer: Vec::new() }, playback)
    }
}

impl Source for Mixer {
    fn write_samples(&mut self, buffer: &mut [Sample]) -> usize {
        let mut playback = self.playback.0.lock().unwrap();
        buffer.fill(0.0);
        if playback.paused {
            return buffer.len();
        }

        if let Some(voice) = &mut playback.exclusive {
            if voice.write_samples(buffer) < buffer.len() {
                playback.exclusive = None;
            }
        }

        let input_buffer = &mut self.input_buffer;
        input_buffer.resize(buffer.len(), 0.0);
        let global_volume = f32::from_bits(self.global_volume.load(Ordering::Acquire));
        playback.mixed.retain_mut(|voice| {
            let volume = f32::from_bits(voice.params.as_ref().unwrap().volume.load(Ordering::Acquire));
            let count = voice.write_samples(input_buffer);
            for (&sample, out) in input_buffer[..count].iter().zip(buffer.iter_mut()) {
                *out += sample * volume * global_volume;
            }
            count == buffer.len()
        });
        playback.external.mix(buffer, self.sample_rate.get(), usize::from(self.channels.get()));
        buffer.len()
    }

    fn channel_count(&self) -> ChannelCount {
        self.channels
    }

    fn sample_rate(&self) -> SampleRate {
        self.sample_rate
    }

    fn reset(&mut self) {
        self.playback.stop_all();
    }
}

impl MixerHandle {
    pub(in crate::game) fn external<T>(&self, f: impl FnOnce(&mut audio_emu::Playback) -> T) -> T {
        f(&mut self.0.lock().unwrap().external)
    }

    pub(super) fn snapshot(&self, slot: u8) -> (Vec<Cursor>, audio_emu::Snapshot) {
        let playback = self.0.lock().unwrap();
        let external = &playback.external;
        if external.trace {
            external.state.log("save", slot, external.nonzero_frames);
        }
        (playback.exclusive.iter().chain(&playback.mixed).map(|voice| voice.cursor).collect(), external.state.clone())
    }

    pub(super) fn add(&self, voice: Voice) {
        self.0.lock().unwrap().add(voice);
    }

    pub(super) fn stop(&self, id: i32) {
        let mut playback = self.0.lock().unwrap();
        playback.mixed.retain(|voice| voice.cursor.id != id);
        if playback.exclusive.as_ref().is_some_and(|voice| voice.cursor.id == id) {
            playback.exclusive = None;
        }
    }

    pub(super) fn stop_all(&self) {
        self.0.lock().unwrap().clear();
    }

    pub(super) fn set_paused(&self, paused: bool) {
        self.0.lock().unwrap().paused = paused;
    }

    pub(super) fn cursors(&self) -> Vec<Cursor> {
        let playback = self.0.lock().unwrap();
        playback.exclusive.iter().chain(&playback.mixed).map(|voice| voice.cursor).collect()
    }

    pub(super) fn replace(&self, voices: Vec<Voice>) {
        let mut playback = self.0.lock().unwrap();
        playback.clear();
        for voice in voices {
            playback.add(voice);
        }
    }
}
