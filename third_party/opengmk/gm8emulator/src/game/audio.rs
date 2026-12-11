pub(super) mod mixer;
mod midi;
mod mp3;
#[cfg(windows)]
mod wasapi;
pub(super) mod wma;

use crate::asset::sound::{FileType, Sound};
use super::external::audio_emu;
use serde::{Deserialize, Serialize};
use std::{
    collections::HashMap,
    io::Write,
    num::{NonZeroU16, NonZeroU32},
    panic::{catch_unwind, AssertUnwindSafe},
    process::{self, Child, Stdio},
    sync::{
        atomic::{AtomicU32, Ordering},
        mpsc::{self, Receiver, Sender},
        Arc,
    },
};
use udon::{
    rechanneler::Rechanneler,
    resampler::Resampler,
    source::{ChannelCount, Sample, SampleRate, Source},
    wav::WavPlayer,
};

#[cfg(not(windows))]
use udon::session::{Api, Device, Session};

use self::{
    mixer::{Cursor, Mixer, MixerHandle, Voice},
    mp3::Mp3Player,
};

#[derive(Clone, Serialize, Deserialize)]
pub struct Mp3Handle {
    player: Mp3Player,
    id: i32,
}

#[derive(Clone, Serialize, Deserialize)]
pub struct MidiHandle {
    song: Arc<midi::Song>,
    params: Arc<SoundParams>,
    id: i32,
}

#[derive(Clone, Serialize, Deserialize)]
pub struct WavHandle {
    player: WavPlayer,
    params: Arc<SoundParams>,
    _use_3d: bool,
    exclusive: bool,
    id: i32,
}

#[derive(Serialize, Deserialize)]
pub struct SoundParams {
    pub volume: AtomicU32,
}

pub struct AudioManager {
    mixer: Option<Mixer>,
    sample_sender: Option<Sender<Sample>>,
    mixer_handle: MixerHandle,
    mixer_channel_count: ChannelCount,
    mixer_sample_rate: SampleRate,
    do_output: bool,
    global_volume: Arc<AtomicU32>,
    end_times: HashMap<i32, Option<u128>>,
    multimedia_end: Option<(i32, Option<u128>)>,
    audio_recorder: Option<Child>,
    paused_at: Option<u128>,
    external: audio_emu::Emulator,
    #[cfg(windows)]
    _output_owner: Arc<()>,
}

pub struct InterprocessSource {
    receiver: Receiver<Sample>,
    channels: ChannelCount,
    sample_rate: SampleRate,
}

impl InterprocessSource {
    pub fn new(receiver: Receiver<Sample>, channels: ChannelCount, sample_rate: SampleRate) -> InterprocessSource {
        Self { receiver, channels, sample_rate }
    }
}

impl Source for InterprocessSource {
    fn channel_count(&self) -> ChannelCount {
        self.channels
    }

    fn sample_rate(&self) -> SampleRate {
        self.sample_rate
    }

    fn write_samples(&mut self, buffer: &mut [Sample]) -> usize {
        buffer.fill_with(|| self.receiver.try_recv().unwrap_or_default());

        buffer.len()
    }

    fn reset(&mut self) {}
}

// The cached SoundIo backend can panic as well as return an error when the
// endpoint disappears or rejects a format.
fn audio_device<T, E: std::fmt::Debug>(open: impl FnOnce() -> Result<T, E>) -> Option<T> {
    match catch_unwind(AssertUnwindSafe(open)) {
        Ok(Ok(device)) => Some(device),
        Ok(Err(error)) => {
            eprintln!("[AUDIO] Output unavailable, using silent playback: {error:?}");
            None
        },
        Err(_) => {
            eprintln!("[AUDIO] Output backend failed, using silent playback");
            None
        },
    }
}

#[cfg(not(windows))]
fn play_output((session, device): (Session, Device), source: impl Source + Send + 'static) {
    if let Some(stream) = audio_device(|| session.open_output_stream(device)) {
        // Catch cleanup separately: a start failure can poison the backend's stream lock.
        let playback = catch_unwind(AssertUnwindSafe(|| stream.play(source)));
        let cleanup = catch_unwind(AssertUnwindSafe(|| drop(stream)));
        match (playback, cleanup) {
            (Ok(Ok(())), Ok(())) => (),
            (Ok(Err(error)), _) => eprintln!("[AUDIO] Output stopped, using silent playback: {error:?}"),
            _ => eprintln!("[AUDIO] Output backend stopped, using silent playback"),
        }
    }
}

fn run_silent(mut mixer: Mixer) {
    use std::time::{Duration, Instant};
    let channels = usize::from(mixer.channel_count().get());
    let frames = (mixer.sample_rate().get() / 100).max(1) as usize;
    let mut discarded = vec![0.0; frames * channels];
    let period = Duration::from_secs_f64(frames as f64 / f64::from(mixer.sample_rate().get()));
    let mut last = Instant::now();
    while mixer.has_owner() {
        std::thread::sleep(period.saturating_sub(last.elapsed()));
        let now = Instant::now();
        while now.duration_since(last) >= period {
            mixer.write_samples(&mut discarded);
            last += period;
        }
    }
}

impl AudioManager {
    pub fn new(do_output: bool, capture_audio: bool, mute: bool) -> Self {
        let enable_output = !mute && (do_output || capture_audio);
        #[cfg(windows)]
        let output = enable_output.then(|| audio_device(wasapi::Output::new)).flatten();
        #[cfg(not(windows))]
        let output = enable_output.then(|| audio_device(|| {
            Session::new(Api::SoundIo).and_then(|session| {
                session.default_output_device().map(|device| (session, device))
            })
        })).flatten();
        #[cfg(windows)]
        let format = output.as_ref().map(wasapi::Output::format);
        #[cfg(not(windows))]
        let format = output.as_ref().map(|(_, device)| (device.sample_rate(), device.channel_count()));
        let (sample_rate, channel_count) = format
            .unwrap_or((NonZeroU32::new(48000).unwrap(), NonZeroU16::new(2).unwrap()));
        #[cfg(windows)]
        let output_owner = Arc::new(());
        #[cfg(windows)]
        let owner = Arc::downgrade(&output_owner);
        let global_volume = Arc::new(AtomicU32::from(1.0f32.to_bits()));
        let (mixer, mixer_handle) = Mixer::new(sample_rate, channel_count, global_volume.clone());
        let external = audio_emu::Emulator::new();
        mixer_handle.external(|playback| playback.trace = external.trace());

        let audio_recorder = capture_audio.then(|| {
            process::Command::new("ffmpeg")
                .arg("-y")
                .arg("-f")
                .arg("f32le")
                .arg("-ar")
                .arg(sample_rate.to_string())
                .arg("-ac")
                .arg(channel_count.to_string())
                .arg("-i")
                .arg("-")
                .arg("capture.flac")
                .stdin(Stdio::piped())
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .spawn()
                .expect("Failed to open FFmpeg stdin")
        });

        #[cfg(windows)]
        let trace = external.trace();
        let (mixer, sample_sender) = if capture_audio {
            let sample_sender = output.map(|output| {
                let (sender, receiver) = mpsc::channel();
                let source = InterprocessSource::new(receiver, channel_count, sample_rate);
                std::thread::spawn(move || {
                    #[cfg(windows)]
                    let _ = audio_device(|| output.play(source, owner, trace));
                    #[cfg(not(windows))]
                    play_output(output, source);
                });
                sender
            });
            (Some(mixer), sample_sender)
        } else {
            std::thread::spawn(move || {
                if let Some(output) = output {
                    // Both mixer copies share the playback cursor, including when a
                    // device disappears after playback has already started.
                    #[cfg(windows)]
                    {
                        let _ = audio_device(|| output.play(mixer.clone(), owner, trace));
                        if !mixer.has_owner() {
                            return;
                        }
                    }
                    #[cfg(not(windows))]
                    play_output(output, mixer.clone());
                }
                run_silent(mixer);
            });
            (None, None)
        };

        Self {
            mixer,
            sample_sender,
            mixer_handle,
            mixer_channel_count: channel_count,
            mixer_sample_rate: sample_rate,
            do_output,
            global_volume,
            end_times: HashMap::new(),
            multimedia_end: None,
            audio_recorder,
            paused_at: None,
            external,
            #[cfg(windows)]
            _output_owner: output_owner,
        }
    }

    pub fn capture_audio(&mut self) {
        if let Some(mixer) = &mut self.mixer {
            let samples_per_frame = mixer.sample_rate().get() as usize / 50 * usize::from(mixer.channel_count().get());
            let mut audio_output = vec![0.0; samples_per_frame];

            let stdin = self.audio_recorder.as_mut().unwrap().stdin.as_mut().expect("Failed to open stdin");
            mixer.write_samples(&mut audio_output);

            unsafe {
                let samples = std::slice::from_raw_parts(audio_output.as_ptr() as *const u8, audio_output.len() * 4);
                stdin.write_all(samples).unwrap();
            }

            if let Some(sample_sender) = &self.sample_sender {
                if audio_output.iter().any(|sample| sample_sender.send(*sample).is_err()) {
                    self.sample_sender = None;
                }
            }
        }
    }

    pub fn stop_audio_capture(&mut self) {
        if let Some(recorder) = self.audio_recorder.take() {
            recorder.wait_with_output().expect("audio recorder should close");
        }
    }

    pub fn load_sound(
        &mut self,
        data: Box<[u8]>,
        extension: &[u8],
        sound_id: i32,
        volume: f64,
        use_3d: bool,
        exclusive: bool,
    ) -> FileType {
        if data.starts_with(b"MThd") {
            return match midi::Song::read(&data) {
                Some(song) if midi::available() => FileType::Midi(MidiHandle {
                    song: Arc::new(song),
                    params: Arc::new(SoundParams { volume: AtomicU32::new(make_volume(volume).to_bits()) }),
                    id: sound_id,
                }),
                _ => FileType::None,
            };
        }
        let is_wave = data.starts_with(b"RIFF") && data.get(8..12) == Some(b"WAVE");
        let wav = |audio: &mut Self, bytes| audio.add_wav(bytes, sound_id, volume, use_3d, exclusive).map(FileType::Wav);
        let mp3 = |audio: &mut Self, bytes| audio.add_mp3(bytes, sound_id).map(FileType::Mp3);

        let asf = wma::has_magic(&data);
        if asf || wma::has_extension(extension) {
            let decoded = wma::decode(&data).and_then(|pcm| wav(self, pcm));
            if asf || decoded.is_some() {
                return decoded.unwrap_or(FileType::None);
            }
        }

        match (extension.strip_prefix(b".").unwrap_or(extension), is_wave) {
            (b"mp3", true) => mp3(self, data.clone()).or_else(|| wav(self, data)),
            (b"wav", false) => wav(self, data.clone()).or_else(|| mp3(self, data)),
            (_, true) => wav(self, data),
            (_, false) => mp3(self, data),
        }
        .unwrap_or(FileType::None)
    }

    pub fn add_mp3(&mut self, file: Box<[u8]>, sound_id: i32) -> Option<Mp3Handle> {
        Mp3Player::new(file).map(|player| Mp3Handle { player, id: sound_id }).ok()
    }

    pub fn add_wav(
        &mut self,
        file: Box<[u8]>,
        sound_id: i32,
        volume: f64,
        use_3d: bool,
        exclusive: bool,
    ) -> Option<WavHandle> {
        let player = WavPlayer::new(file.clone())
            .ok()
            .or_else(|| decode_compressed_wav(&file).and_then(|pcm| WavPlayer::new(pcm).ok()))?;
        Some(WavHandle {
            player,
            params: Arc::new(SoundParams { volume: AtomicU32::new(make_volume(volume).to_bits()) }),
            _use_3d: use_3d,
            exclusive,
            id: sound_id,
        })
    }

    pub fn play_mp3(&mut self, handle: &Mp3Handle, start_time: u128) {
        let start_time = self.paused_at.unwrap_or(start_time);
        let end_time = length_to_ns(
            handle.player.length(),
            handle.player.sample_rate().into(),
            1, // mp3 length() already takes channels into account
        ) + start_time;
        self.multimedia_end = Some((handle.id, Some(end_time)));
        if self.do_output {
            self.mixer_handle.add(self.mp3_voice(handle, false));
        }
    }

    pub fn play_midi(&mut self, handle: &MidiHandle, start_time: u128) {
        let start_time = self.paused_at.unwrap_or(start_time);
        self.multimedia_end = Some((handle.id, Some(start_time + handle.song.duration_ns())));
        if let Some(voice) = self.do_output.then(|| self.midi_voice(handle, false)).flatten() {
            self.mixer_handle.add(voice);
        }
    }

    pub fn play_wav(&mut self, handle: &WavHandle, start_time: u128) {
        let start_time = self.paused_at.unwrap_or(start_time);
        let end_time = length_to_ns(
            handle.player.length(),
            handle.player.sample_rate().into(),
            handle.player.channel_count().into(),
        ) + start_time;
        if handle.exclusive {
            self.multimedia_end = Some((handle.id, Some(end_time)));
        } else if self.end_times.get(&handle.id) != Some(&None) {
            self.end_times.insert(handle.id, Some(end_time));
        }

        if self.do_output {
            self.mixer_handle.add(self.wav_voice(handle, false));
        }
    }

    pub fn loop_mp3(&mut self, handle: &Mp3Handle) {
        self.multimedia_end = Some((handle.id, None));
        if self.do_output {
            self.mixer_handle.add(self.mp3_voice(handle, true));
        }
    }

    pub fn loop_midi(&mut self, handle: &MidiHandle) {
        self.multimedia_end = Some((handle.id, None));
        if let Some(voice) = self.do_output.then(|| self.midi_voice(handle, true)).flatten() {
            self.mixer_handle.add(voice);
        }
    }

    pub fn loop_wav(&mut self, handle: &WavHandle) {
        if handle.exclusive {
            self.multimedia_end = Some((handle.id, None));
        } else {
            self.end_times.insert(handle.id, None);
        }
        if self.do_output {
            self.mixer_handle.add(self.wav_voice(handle, true));
        }
    }

    fn mp3_voice(&self, handle: &Mp3Handle, looping: bool) -> Voice {
        Voice::new(self.output_source(handle.player.clone()), None, handle.id, looping)
    }

    fn midi_voice(&self, handle: &MidiHandle, looping: bool) -> Option<Voice> {
        let player = midi::Player::new(
            handle.song.clone(), handle.params.clone(), self.global_volume.clone(),
        )?;
        Some(Voice::new(self.output_source(player), None, handle.id, looping))
    }

    fn wav_voice(&self, handle: &WavHandle, looping: bool) -> Voice {
        let params = (!handle.exclusive).then(|| handle.params.clone());
        Voice::new(self.output_source(handle.player.clone()), params, handle.id, looping)
    }

    fn output_source(&self, player: impl Source) -> impl Source {
        Rechanneler::new(Resampler::new(player, self.mixer_sample_rate), self.mixer_channel_count)
    }

    pub fn stop_sound(&mut self, id: i32) {
        self.end_times.remove(&id);
        if self.multimedia_end.map(|(x, _)| x) == Some(id) {
            self.multimedia_end = None;
        }
        if self.do_output {
            self.mixer_handle.stop(id);
        }
    }

    pub fn stop_all(&mut self) {
        self.end_times.clear();
        self.multimedia_end = None;
        if self.do_output {
            self.mixer_handle.stop_all();
        }
    }

    pub fn set_global_volume(&self, vol: f64) {
        self.global_volume.store(make_volume(vol).to_bits(), Ordering::Release)
    }

    pub fn sound_playing(&self, sound_id: i32, current_time: u128) -> bool {
        let current_time = self.paused_at.unwrap_or(current_time);
        self.multimedia_playing(sound_id, current_time) || self.wav_playing(sound_id, current_time)
    }

    fn multimedia_playing(&self, sound_id: i32, current_time: u128) -> bool {
        self.multimedia_end
            .map(|(id, end_time)| id == sound_id && end_time.map(|x| x > current_time).unwrap_or(true))
            .unwrap_or(false)
    }

    fn wav_playing(&self, sound_id: i32, current_time: u128) -> bool {
        match self.end_times.get(&sound_id) {
            Some(&Some(x)) => x > current_time,
            Some(None) => true,
            None => false,
        }
    }

    pub fn set_paused(&mut self, paused: bool, now: u128) {
        if paused {
            self.paused_at.get_or_insert(now);
        } else if let Some(from) = self.paused_at.take() {
            self.rebase_end_times(from, now);
        }
        self.mixer_handle.set_paused(paused);
    }

    fn rebase_end_times(&mut self, from: u128, to: u128) {
        let rebase = |end: &mut Option<u128>| {
            *end = end.map(|end| to.saturating_add(end.saturating_sub(from)));
        };
        self.end_times.values_mut().for_each(rebase);
        if let Some((_, end)) = &mut self.multimedia_end {
            rebase(end);
        }
    }

    pub fn playback(&self, now: u128) -> AudioPlayback {
        AudioPlayback {
            sample_rate: NonZeroU32::new(self.mixer_sample_rate.get()).unwrap(),
            channels: NonZeroU16::new(self.mixer_channel_count.get()).unwrap(),
            captured_at: self.paused_at.unwrap_or(now),
            voices: self.mixer_handle.cursors(),
        }
    }

    pub(super) fn call_emulated(
        &mut self, library: audio_emu::Library, symbol: &str, args: &[crate::gml::Value],
        filename: Option<String>, program: &std::path::Path,
    ) -> crate::gml::Value {
        self.external.call(&self.mixer_handle, library, symbol, args, filename, program)
    }

    pub(super) fn practice_playback(&self, now: u128, slot: u8) -> (AudioPlayback, audio_emu::Snapshot) {
        let (voices, snapshot) = self.mixer_handle.snapshot(slot);
        (AudioPlayback {
            sample_rate: self.mixer_sample_rate,
            channels: self.mixer_channel_count,
            captured_at: self.paused_at.unwrap_or(now),
            voices,
        }, snapshot)
    }

    pub(super) fn restore_external(&mut self, snapshot: Option<audio_emu::Snapshot>, program: &std::path::Path) {
        let mut state = snapshot.unwrap_or_default();
        self.external.restore(&mut state, program);
        self.mixer_handle.external(|playback| playback.state = state);
    }

    pub(super) fn trace_external(&self, event: &str, slot: u8) {
        if self.external.trace() {
            self.mixer_handle.external(|playback| playback.state.log(event, slot, playback.nonzero_frames));
        }
    }

    pub fn restore_playback(&mut self, state: AudioPlayback, assets: &[Option<Box<Sound>>], now: u128) {
        if self.do_output {
            let voices = state.voices.iter().filter_map(|&cursor| {
                let mut voice = match &assets.get(cursor.id as usize)?.as_ref()?.handle {
                    FileType::Mp3(handle) => self.mp3_voice(handle, cursor.looping),
                    FileType::Midi(handle) => self.midi_voice(handle, cursor.looping)?,
                    FileType::Wav(handle) => self.wav_voice(handle, cursor.looping),
                    FileType::None => return None,
                };
                let samples = state.output_cursor(cursor, self.mixer_sample_rate.get(), self.mixer_channel_count.get());
                (voice.seek(samples) || cursor.looping).then_some(voice)
            }).collect();
            self.mixer_handle.replace(voices);
        }
        self.rebase_end_times(state.captured_at, now);
        self.paused_at = Some(now);
    }

    pub fn state(&self) -> AudioState {
        AudioState {
            global_volume: Arc::new(AtomicU32::new(self.global_volume.load(Ordering::Acquire))),
            end_times: self.end_times.clone(),
            multimedia_end: self.multimedia_end,
        }
    }

    pub fn set_state(&mut self, state: AudioState) {
        self.global_volume.store(state.global_volume.load(Ordering::Acquire), Ordering::Release);
        self.end_times = state.end_times;
        self.multimedia_end = state.multimedia_end;
    }
}

impl WavHandle {
    pub fn set_volume(&self, vol: f64) {
        self.params.volume.store(make_volume(vol).to_bits(), Ordering::Release);
    }
}

impl MidiHandle {
    pub fn set_volume(&self, vol: f64) {
        self.params.volume.store(make_volume(vol).to_bits(), Ordering::Release);
    }
}

#[derive(Clone, Serialize, Deserialize)]
pub struct AudioState {
    global_volume: Arc<AtomicU32>,
    end_times: HashMap<i32, Option<u128>>,
    multimedia_end: Option<(i32, Option<u128>)>,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct AudioPlayback {
    sample_rate: NonZeroU32,
    channels: NonZeroU16,
    captured_at: u128,
    voices: Vec<Cursor>,
}

impl AudioPlayback {
    fn output_cursor(&self, cursor: Cursor, sample_rate: u32, channels: u16) -> u64 {
        if (self.sample_rate.get(), self.channels.get()) == (sample_rate, channels) {
            return cursor.samples;
        }
        let frames = u128::from(cursor.samples) / u128::from(self.channels.get());
        let samples = frames * u128::from(sample_rate) / u128::from(self.sample_rate.get()) * u128::from(channels);
        u64::try_from(samples).unwrap_or(u64::MAX)
    }
}

fn length_to_ns(sample_count: usize, sample_rate: u32, channels: u16) -> u128 {
    (sample_count as u128 * 1_000_000_000) / (u128::from(sample_rate) * u128::from(channels))
}

// This function takes a volume between 0.0 and 1.0 and converts it to the logarithmic scale used by DirectMusic.
// This is, roughly, the same function used by GM8/DirectMusic.
// Note that the minimum possible output from this function is 0.001. I think that's accurate to GM8.
fn make_volume(vol: f64) -> f32 {
    1000.0f64.powf(vol.clamp(0.0, 1.0) - 1.0) as f32
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn audio_endpoint_failure_is_recoverable() {
        assert_eq!(audio_device(|| Ok::<_, &str>(42)), Some(42));
        assert_eq!(audio_device(|| Err::<i32, _>("endpoint gone")), None);
        assert_eq!(audio_device::<i32, &str>(|| panic!("backend open failed")), None);
    }

    #[test]
    fn practice_audio_muted_output_keeps_playback_and_pause() {
        use std::time::{Duration, Instant};

        let mut muted = AudioManager::new(true, false, true);
        let music = muted.add_wav(wav(), 1, 1.0, false, true).unwrap();
        muted.loop_wav(&music);
        let deadline = Instant::now() + Duration::from_secs(2);
        while muted.playback(0).voices[0].samples == 0 && Instant::now() < deadline {
            std::thread::sleep(Duration::from_millis(5));
        }
        muted.set_paused(true, 0);
        let snapshot = muted.playback(0);
        assert!(snapshot.voices[0].samples > 0);
        std::thread::sleep(Duration::from_millis(30));
        assert_eq!(muted.playback(0).voices, snapshot.voices);
    }

    fn audio() -> AudioManager {
        let rate = SampleRate::new(48_000).unwrap();
        let channels = ChannelCount::new(3).unwrap();
        let volume = Arc::new(AtomicU32::new(1.0f32.to_bits()));
        let (mixer, mixer_handle) = Mixer::new(rate, channels, volume.clone());
        AudioManager {
            mixer: Some(mixer),
            sample_sender: None,
            mixer_handle,
            mixer_channel_count: channels,
            mixer_sample_rate: rate,
            do_output: true,
            global_volume: volume,
            end_times: HashMap::new(),
            multimedia_end: None,
            audio_recorder: None,
            paused_at: None,
            external: audio_emu::Emulator::default(),
            #[cfg(windows)]
            _output_owner: Arc::new(()),
        }
    }

    fn wav() -> Box<[u8]> {
        let samples: Vec<_> = (0..6000).flat_map(|i| (((i * 773) % 32_749) as i16).to_le_bytes()).collect();
        let len = samples.len() as u32;
        let mut wav = b"RIFF".to_vec();
        wav.extend((36 + len).to_le_bytes());
        wav.extend(b"WAVEfmt \x10\0\0\0\x01\0\x01\0");
        wav.extend(44_100_u32.to_le_bytes());
        wav.extend(88_200_u32.to_le_bytes());
        wav.extend(b"\x02\0\x10\0data");
        wav.extend(len.to_le_bytes());
        wav.extend(samples);
        wav.into_boxed_slice()
    }

    fn render(audio: &mut AudioManager, frames: usize) -> Vec<Sample> {
        let mut samples = vec![0.0; frames * 3];
        audio.mixer.as_mut().unwrap().write_samples(&mut samples);
        samples
    }

    #[cfg(windows)]
    #[test]
    fn midi_loads_plays_loops_and_restores_through_the_mixer() {
        // Format 0, patch 80, middle C for half a second.
        const MIDI: &[u8] = b"MThd\0\0\0\x06\0\0\0\x01\0\x60\
            MTrk\0\0\0\x0f\0\xc0\x50\0\x90\x3c\x70\x60\x80\x3c\0\0\xff\x2f\0";
        let mut live = audio();
        let handle = live.load_sound(MIDI.into(), b".MID", 0, 0.8, false, false);
        let FileType::Midi(music) = &handle else { panic!("Standard MIDI or Windows GM.DLS failed to load") };
        live.play_midi(music, 0);
        assert!(live.sound_playing(0, 499_999_999));
        assert!(!live.sound_playing(0, 500_000_000));
        assert!(render(&mut live, 25_000).iter().any(|s| s.abs() > 0.001));
        assert!(render(&mut live, 1000).iter().all(|&s| s == 0.0));

        live.loop_midi(music);
        let samples = render(&mut live, 27_000);
        assert!(samples[25_000 * 3..].iter().any(|s| s.abs() > 0.001));
        let playback = live.playback(0);
        assert!(playback.voices[0].looping);
        assert!(playback.voices[0].samples < 27_000 * 3);
        let assets = vec![Some(Box::new(Sound {
            name: "music".into(), handle, gml_kind: Default::default(), gml_preload: Default::default(),
        }))];
        let bytes = bincode::serialize(&(playback, live.state(), assets)).unwrap();
        let (playback, state, assets): (AudioPlayback, AudioState, Vec<Option<Box<Sound>>>) =
            bincode::deserialize(&bytes).unwrap();
        let mut restored = audio();
        restored.set_state(state);
        restored.restore_playback(playback, &assets, 0);
        restored.set_paused(false, 0);
        assert_eq!(render(&mut restored, 4000), render(&mut live, 4000));
        restored.stop_sound(0);
        assert!(!restored.sound_playing(0, 0));
        assert!(render(&mut restored, 1000).iter().all(|&s| s == 0.0));

        // Existing bincode discriminant used by snapshots with unloaded sounds.
        assert!(matches!(bincode::deserialize::<FileType>(&[2, 0, 0, 0]), Ok(FileType::None)));
    }

    struct AudioFiles(std::path::PathBuf);

    impl AudioFiles {
        fn new() -> Self {
            static NEXT: AtomicU32 = AtomicU32::new(0);
            let path = std::env::temp_dir().join(format!(
                "opengmk-external-audio-{}-{}", std::process::id(), NEXT.fetch_add(1, Ordering::Relaxed),
            ));
            std::fs::create_dir(&path).unwrap();
            std::fs::write(path.join("wave.OGG"), wav()).unwrap();
            std::fs::write(path.join("vorbis.MP3"), include_bytes!("external/audio_emu/test-tone.ogg")).unwrap();
            std::fs::write(path.join("mp3.wmv"), include_bytes!("audio/practice-test.mp3")).unwrap();
            std::fs::write(path.join("bad.wav"), b"Invalid audio data").unwrap();
            Self(path)
        }

        fn call(
            &self, audio: &mut AudioManager, library: audio_emu::Library, symbol: &str, args: &[crate::gml::Value],
        ) -> crate::gml::Value {
            let filename = matches!(symbol, "FMODSoundAdd" | "SS_LoadSound")
                .then(|| std::str::from_utf8(<&[u8]>::from(&args[0])).unwrap().to_owned());
            audio.call_emulated(library, symbol, args, filename, &self.0)
        }
    }

    impl Drop for AudioFiles {
        fn drop(&mut self) {
            std::fs::remove_dir_all(&self.0).unwrap();
        }
    }

    #[test]
    fn external_audio_decodes_by_content() {
        use audio_emu::Library::Fmod;
        let files = AudioFiles::new();
        let mut live = audio();
        assert_eq!(files.call(&mut live, Fmod, "FMODSoundAdd", &["bad.wav".into(), 0.into(), 0.into()]), 0.into());
        for file in ["wave.OGG", "vorbis.MP3", "mp3.wmv"] {
            let sound = files.call(&mut live, Fmod, "FMODSoundAdd", &[file.into(), 0.into(), 0.into()]);
            assert!(f64::from(sound.clone()) > 0.0, "{file}");
            let voice = files.call(&mut live, Fmod, "FMODSoundPlay", &[sound, 0.into()]);
            assert!(f64::from(voice) > 0.0, "{file}");
            assert!(render(&mut live, 3000).iter().any(|&sample| sample.abs() > 0.001), "{file}");
            files.call(&mut live, Fmod, "FMODAllStop", &[]);
        }
    }

    // Synthetic 1 kHz tone, 22050 Hz mono, encoded as WMA v2.
    #[cfg(windows)]
    const WMA_TONE: &[u8] = include_bytes!("audio/test-tone.wma");

    #[cfg(windows)]
    #[test]
    fn external_audio_fmod_decodes_wma_by_content() {
        use audio_emu::Library::Fmod;
        let files = AudioFiles::new();
        std::fs::write(files.0.join("tone.bin"), WMA_TONE).unwrap();
        let mut live = audio();
        let sound = files.call(&mut live, Fmod, "FMODSoundAdd", &["tone.bin".into(), 0.into(), 0.into()]);
        assert!(f64::from(sound.clone()) > 0.0);
        let voice = files.call(&mut live, Fmod, "FMODSoundPlay", &[sound, 0.into()]);
        assert!(f64::from(voice) > 0.0);
        assert!(render(&mut live, 9600).iter().any(|&sample| sample.abs() > 0.001));
    }

    #[test]
    fn external_audio_fmod_loads_wrapped_wave_and_restores_after_password_changes() {
        use audio_emu::Library::Fmod;
        const DIGEST: &[u8; 40] = b"A9993E364706816ABA3E25717850C26C9CD0D89D";
        const REVERSED: &[u8; 40] = b"D9F0509FB7E8BD7D4C4B627DFEC70C0C0E01FB34";
        let files = AudioFiles::new();
        let mask: Vec<_> = DIGEST.iter().zip(REVERSED).map(|(a, b)| a ^ b).collect();
        let mut wrapped: Vec<_> = wav().iter().copied().chain([0xff])
            .zip(mask.iter().cycle()).map(|(byte, key)| byte ^ key).collect();
        wrapped.extend(DIGEST);
        wrapped.extend(b"FMODSIMPLEPW");
        std::fs::write(files.0.join("wrapped.wav"), wrapped).unwrap();
        let mut live = audio();
        let load = |audio: &mut AudioManager| {
            files.call(audio, Fmod, "FMODSoundAdd", &["wrapped.wav".into(), 0.into(), 0.into()])
        };
        assert_eq!(load(&mut live), 0.into());
        files.call(&mut live, Fmod, "FMODSetPassword", &["abc".into()]);
        let sound = load(&mut live);
        assert_eq!(sound, 1.into());
        files.call(&mut live, Fmod, "FMODSetPassword", &["".into()]);
        files.call(&mut live, Fmod, "FMODSoundLoop", &[sound, 0.into()]);
        render(&mut live, 713);
        let (_, snapshot) = live.practice_playback(100, 1);
        let bytes = bincode::serialize(&snapshot).unwrap();
        let expected = render(&mut live, 700);
        assert!(expected.iter().any(|&sample| sample != 0.0));
        let mut restored = audio();
        restored.restore_external(Some(bincode::deserialize(&bytes).unwrap()), &files.0);
        assert_eq!(render(&mut restored, 700), expected);
    }

    #[test]
    fn external_audio_fmod_preserves_fractional_cursor_and_overlapping_voices() {
        use audio_emu::Library::Fmod;
        let files = AudioFiles::new();
        let mut live = audio();
        let sound = files.call(&mut live, Fmod, "FMODSoundAdd", &["wave.OGG".into(), 0.into(), 0.into()]);
        assert_eq!(files.call(&mut live, Fmod, "FMODSoundGetLength", &[sound.clone()]), 136.into());
        files.call(&mut live, Fmod, "FMODMasterSetVolume", &[0.7.into()]);
        files.call(&mut live, Fmod, "FMODSoundSetGroup", &[sound.clone(), 2.into()]);
        files.call(&mut live, Fmod, "FMODGroupSetVolume", &[2.into(), 0.4.into()]);
        files.call(&mut live, Fmod, "FMODSoundSetLoopPoints", &[sound.clone(), 0.2.into(), 0.8.into()]);
        let music = files.call(&mut live, Fmod, "FMODSoundLoop", &[sound.clone(), 0.into()]);
        let position = |audio: &mut AudioManager| files.call(audio, Fmod, "FMODInstanceGetPosition", &[music.clone()]);
        files.call(&mut live, Fmod, "FMODInstanceSetPosition", &[music.clone(), 0.75.into()]);
        assert_eq!(position(&mut live), 0.75.into());
        assert!(render(&mut live, 1000).iter().any(|&sample| sample != 0.0));
        assert!(f64::from(position(&mut live)) < 0.75, "custom loop point was crossed");

        let se = files.call(&mut live, Fmod, "FMODSoundPlay", &[sound, 1.into()]);
        let playing = |audio: &mut AudioManager, id: crate::gml::Value| {
            files.call(audio, Fmod, "FMODInstanceIsPlaying", &[id])
        };
        assert_eq!(playing(&mut live, se.clone()), 1.into());
        files.call(&mut live, Fmod, "FMODInstanceSetPaused", &[se.clone(), 0.into()]);
        render(&mut live, 127);
        live.set_paused(true, 100);
        let saved_position = position(&mut live);
        let (_, snapshot) = live.practice_playback(100, 1);
        let bytes = bincode::serialize(&snapshot).unwrap();
        assert_eq!(render(&mut live, 400), vec![0.0; 1200]);
        assert_eq!(position(&mut live), saved_position);
        live.set_paused(false, 200);
        let expected = render(&mut live, 1300);
        assert!(expected.iter().any(|&sample| sample != 0.0));

        let mut restored = audio();
        restored.restore_external(Some(bincode::deserialize(&bytes).unwrap()), &files.0);
        assert_eq!(position(&mut restored), saved_position);
        assert_eq!(playing(&mut restored, music), 1.into());
        assert_eq!(playing(&mut restored, se), 1.into());
        assert_eq!(render(&mut restored, 1300), expected);
        files.call(&mut restored, Fmod, "FMODGroupStop", &[2.into()]);
        assert_eq!(render(&mut restored, 100), vec![0.0; 300]);
    }

    #[test]
    fn external_audio_supersound_keeps_byte_position_and_volume_after_restore() {
        use audio_emu::Library::SuperSound;
        let files = AudioFiles::new();
        let mut live = audio();
        let call = |audio: &mut AudioManager, symbol, args: &[crate::gml::Value]| {
            files.call(audio, SuperSound, symbol, args)
        };
        assert_eq!(call(&mut live, "SS_Init", &[]), "Yes".into());
        let sound = call(&mut live, "SS_LoadSound", &["wave.OGG".into(), "1".into()]);
        assert_eq!(sound, "1".into());
        assert_eq!(call(&mut live, "SS_Init", &[]), "Yes".into());
        let handle = [sound.clone()];
        assert_eq!(call(&mut live, "SS_LoopSound", &handle), "1".into());
        assert_eq!(call(&mut live, "SS_GetSoundBytesPerSecond", &handle), "176400".into());
        assert_eq!(call(&mut live, "SS_GetSoundLength", &handle), "24000".into());
        assert_eq!(call(&mut live, "SS_SetSoundPosition", &[sound.clone(), "400".into()]), "1".into());
        assert_eq!(call(&mut live, "SS_SetSoundVol", &[sound.clone(), "-5000".into()]), "1".into());
        assert_eq!(call(&mut live, "SS_GetSoundVol", &handle), "-5000".into());
        let samples = render(&mut live, 160);
        assert!(samples.iter().any(|&sample| sample != 0.0));
        assert!(samples.iter().all(|&sample| sample.abs() < 0.004));
        let position = call(&mut live, "SS_GetSoundPosition", &handle);
        // 100 starting frames + floor(160 * 44100 / 48000) source frames.
        assert_eq!(position, "988".into());
        let (_, snapshot) = live.practice_playback(100, 1);
        let bytes = bincode::serialize(&snapshot).unwrap();
        let expected = render(&mut live, 600);

        let mut restored = audio();
        restored.restore_external(Some(bincode::deserialize(&bytes).unwrap()), &files.0);
        assert_eq!(call(&mut restored, "SS_IsSoundPlaying", &handle), "1".into());
        assert_eq!(call(&mut restored, "SS_IsSoundLooping", &handle), "1".into());
        assert_eq!(call(&mut restored, "SS_GetSoundPosition", &handle), position);
        call(&mut restored, "SS_PauseSound", &handle);
        assert_eq!(call(&mut restored, "SS_IsSoundPaused", &handle), "1".into());
        assert_eq!(render(&mut restored, 200), vec![0.0; 600]);
        assert_eq!(call(&mut restored, "SS_GetSoundPosition", &handle), position);
        call(&mut restored, "SS_ResumeSound", &handle);
        assert_eq!(render(&mut restored, 600), expected);
        assert_eq!(call(&mut restored, "SS_GetSoundPosition", &handle), call(&mut live, "SS_GetSoundPosition", &handle));
        call(&mut restored, "SS_SetSoundVol", &[sound, "-10000".into()]);
        assert_eq!(render(&mut restored, 20), vec![0.0; 60]);
        assert_eq!(call(&mut restored, "SS_Unload", &[]), "1".into());
        assert_eq!(call(&mut restored, "SS_IsSoundPlaying", &handle), "-1".into());
    }

    #[test]
    fn practice_audio_restores_resampled_voices_and_gain() {
        let mut live = audio();
        let music = live.add_wav(wav(), 0, 1.0, false, true).unwrap();
        let effect = live.add_wav(wav(), 1, 0.8, false, false).unwrap();
        live.loop_wav(&music);
        render(&mut live, 8000); // Cross at least one loop boundary.
        live.play_wav(&effect, 100);
        render(&mut live, 1800);
        live.play_wav(&effect, 300); // Two instances of the same sound at distinct positions.
        live.set_global_volume(0.75);
        let snapshot = live.playback(400);
        let mut assets = Vec::new();
        for handle in [music, effect] {
            assets.push(Some(Box::new(Sound {
                name: "test".into(),
                handle: FileType::Wav(handle),
                gml_kind: Default::default(),
                gml_preload: Default::default(),
            })));
        }
        let bytes = bincode::serialize(&(snapshot.clone(), live.state(), assets)).unwrap();
        let (decoded, state, assets): (AudioPlayback, AudioState, Vec<Option<Box<Sound>>>) =
            bincode::deserialize(&bytes).unwrap();
        assert_eq!(decoded, snapshot);
        assert_eq!(snapshot.voices.iter().map(|voice| voice.id).collect::<Vec<_>>(), [0, 1, 1]);
        assert!(snapshot.voices[0].looping);
        assert!(snapshot.voices[0].samples > 4096);
        assert_eq!(snapshot.voices[1].samples, 5400);
        assert_eq!(snapshot.voices[2].samples, 0);

        let mut restored = audio();
        restored.set_paused(true, 10_000);
        restored.set_state(state);
        restored.restore_playback(decoded, &assets, 10_000);
        assert_eq!(restored.playback(10_000).voices, snapshot.voices);
        restored.set_paused(false, 12_000);
        assert_eq!(restored.end_times[&1].unwrap(), live.end_times[&1].unwrap() + 12_000 - 400);
        assert_eq!(render(&mut restored, 7500), render(&mut live, 7500));
    }

    #[test]
    fn practice_audio_restores_looping_mp3_with_mislabeled_extension() {
        const MP3: &[u8] = include_bytes!("audio/practice-test.mp3");
        let mut live = audio();
        let handle = live.load_sound(MP3.into(), b".wmv", 0, 1.0, false, true);
        let FileType::Mp3(music) = &handle else { panic!("MP3 data was not loaded") };
        for extension in [b".MP3".as_slice(), b".wav", b""] {
            assert!(matches!(live.load_sound(MP3.into(), extension, 0, 1.0, false, true), FileType::Mp3(_)));
        }
        for extension in [b".WAV".as_slice(), b".mp3"] {
            assert!(matches!(live.load_sound(wav(), extension, 0, 1.0, false, true), FileType::Wav(_)));
        }
        assert!(matches!(
            live.load_sound(b"invalid".as_slice().into(), b".wmv", 0, 1.0, false, true),
            FileType::None
        ));

        live.loop_mp3(music);
        render(&mut live, 12_500);
        let snapshot = live.playback(400);
        assert_eq!(snapshot.voices.len(), 1);
        assert!(snapshot.voices[0].looping);
        assert!((4096..37_500).contains(&snapshot.voices[0].samples));
        let assets = vec![Some(Box::new(Sound {
            name: "music".into(),
            handle,
            gml_kind: Default::default(),
            gml_preload: Default::default(),
        }))];
        let bytes = bincode::serialize(&(snapshot.clone(), live.state(), assets)).unwrap();
        let (playback, state, assets): (AudioPlayback, AudioState, Vec<Option<Box<Sound>>>) =
            bincode::deserialize(&bytes).unwrap();
        assert_eq!(state.multimedia_end, Some((0, None)));

        let mut restored = audio();
        restored.set_paused(true, 10_000);
        restored.set_state(state);
        restored.restore_playback(playback, &assets, 10_000);
        assert_eq!(restored.playback(10_000).voices, snapshot.voices);
        assert!(restored.sound_playing(0, 10_000));
        restored.set_paused(false, 12_000);

        let expected = render(&mut live, 11_000);
        assert!(expected.iter().any(|&sample| sample.abs() > 0.001));
        assert_eq!(render(&mut restored, 11_000), expected);
        assert!(restored.sound_playing(0, 12_000));
    }

    #[cfg(windows)]
    #[test]
    fn practice_audio_restores_looping_wma_as_wav() {
        let mut live = audio();
        let handle = live.load_sound(WMA_TONE.into(), b"", 0, 1.0, false, true);
        let FileType::Wav(music) = &handle else { panic!("WMA data was not loaded as WAV") };
        assert_eq!(music.player.sample_rate().get(), 22_050);
        assert_eq!(music.player.channel_count().get(), 1);
        assert!(matches!(live.load_sound((&WMA_TONE[..24]).into(), b".WMA", 1, 1.0, false, true), FileType::None));
        assert!(matches!(live.load_sound(wav(), b".wma", 1, 1.0, false, true), FileType::Wav(_)));

        live.loop_wav(music);
        render(&mut live, 13_000);
        let playback = live.playback(400);
        let assets = vec![Some(Box::new(Sound {
            name: "tone".into(),
            handle,
            gml_kind: Default::default(),
            gml_preload: Default::default(),
        }))];
        let bytes = bincode::serialize(&(playback, live.state(), assets)).unwrap();
        let (playback, state, assets): (AudioPlayback, AudioState, Vec<Option<Box<Sound>>>) =
            bincode::deserialize(&bytes).unwrap();

        let mut restored = audio();
        restored.set_state(state);
        restored.restore_playback(playback, &assets, 400);
        restored.set_paused(true, 400);
        assert!(render(&mut restored, 1024).iter().all(|&sample| sample == 0.0));
        restored.set_paused(false, 800);
        assert!(restored.sound_playing(0, 800));
        let expected = render(&mut live, 11_000);
        assert!(expected.iter().any(|&sample| sample.abs() > 0.001));
        assert_eq!(render(&mut restored, 11_000), expected);
    }

    #[test]
    fn practice_audio_pause_freezes_and_resumes_next_sample() {
        let mut paused = audio();
        let mut continuous = audio();
        let music = paused.add_wav(wav(), 0, 1.0, false, true).unwrap();
        paused.loop_wav(&music);
        continuous.loop_wav(&music);
        assert_eq!(render(&mut paused, 2000), render(&mut continuous, 2000));
        paused.set_paused(true, 100);
        let snapshot = paused.playback(100);
        assert_eq!(render(&mut paused, 8000), vec![0.0; 24_000]);
        assert_eq!(paused.playback(9_000), snapshot);
        paused.set_paused(false, 10_000);
        assert_eq!(render(&mut paused, 2000), render(&mut continuous, 2000));
    }

    #[test]
    fn compressed_mp3_in_wav_decodes_to_playable_wav() {
        const MP3: &[u8] = include_bytes!("audio/practice-test.mp3");
        let mut container = Vec::with_capacity(64 + MP3.len());
        let fmt_chunk = [
            85u16.to_le_bytes().as_slice(),   // WAVE_FORMAT_MPEGLAYER3
            1u16.to_le_bytes().as_slice(),    // channels
            44100u32.to_le_bytes().as_slice(),
            16000u32.to_le_bytes().as_slice(),
            1u16.to_le_bytes().as_slice(),
            0u16.to_le_bytes().as_slice(),
        ]
        .concat();
        let data_pad = MP3.len() & 1;
        let riff_size = (4 + 8 + fmt_chunk.len() + 8 + MP3.len() + data_pad) as u32;
        container.extend_from_slice(b"RIFF");
        container.extend_from_slice(&riff_size.to_le_bytes());
        container.extend_from_slice(b"WAVEfmt ");
        container.extend_from_slice(&(fmt_chunk.len() as u32).to_le_bytes());
        container.extend_from_slice(&fmt_chunk);
        container.extend_from_slice(b"data");
        container.extend_from_slice(&(MP3.len() as u32).to_le_bytes());
        container.extend_from_slice(MP3);
        if data_pad != 0 {
            container.push(0);
        }

        let mut mgr = audio();
        let handle = mgr.load_sound(container.into_boxed_slice(), b".wav", 90, 0.88, false, false);
        let FileType::Wav(wav_handle) = handle else { panic!("MP3-in-WAV should load as WavHandle") };
        mgr.play_wav(&wav_handle, 0);
        let samples = render(&mut mgr, 4000);
        assert!(samples.iter().any(|&s| s.abs() > 0.001));
    }
}

fn build_pcm16_wav(channels: u16, sample_rate: u32, samples: &[i16]) -> Option<Box<[u8]>> {
    let data_len = samples.len().checked_mul(2)?;
    let header = pcm16_wav_header(channels, sample_rate, data_len)?;
    let mut out = Vec::with_capacity(header.len().checked_add(data_len)?);
    out.extend_from_slice(&header);
    for &s in samples {
        out.extend_from_slice(&s.to_le_bytes());
    }
    Some(out.into_boxed_slice())
}

fn pcm16_wav_header(channels: u16, sample_rate: u32, data_len: usize) -> Option<[u8; 44]> {
    if channels == 0 || sample_rate == 0 || data_len == 0 {
        return None;
    }
    let data_len = u32::try_from(data_len).ok()?;
    let riff_len = data_len.checked_add(36)?;
    let block_align = channels.checked_mul(2)?;
    let byte_rate = sample_rate.checked_mul(u32::from(block_align))?;
    let mut header = *b"RIFF\0\0\0\0WAVEfmt \x10\0\0\0\x01\0\0\0\0\0\0\0\0\0\0\0\0\0\x10\0data\0\0\0\0";
    header[4..8].copy_from_slice(&riff_len.to_le_bytes());
    header[22..24].copy_from_slice(&channels.to_le_bytes());
    header[24..28].copy_from_slice(&sample_rate.to_le_bytes());
    header[28..32].copy_from_slice(&byte_rate.to_le_bytes());
    header[32..34].copy_from_slice(&block_align.to_le_bytes());
    header[40..44].copy_from_slice(&data_len.to_le_bytes());
    Some(header)
}

fn decode_ima_adpcm(data: &[u8], channels: u16, block_align: usize) -> Option<Vec<i16>> {
    const INDEX_TABLE: [i32; 16] = [-1, -1, -1, -1, 2, 4, 6, 8, -1, -1, -1, -1, 2, 4, 6, 8];
    const STEP_TABLE: [i32; 89] = [
        7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45, 50, 55, 60, 66,
        73, 80, 88, 97, 107, 118, 130, 143, 157, 173, 190, 209, 230, 253, 279, 307, 337, 371, 408,
        449, 494, 544, 598, 658, 724, 796, 876, 963, 1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066,
        2272, 2499, 2749, 3024, 3327, 3660, 4026, 4428, 4871, 5358, 5894, 6484, 7132, 7845, 8630,
        9493, 10442, 11487, 12635, 13899, 15289, 16818, 18500, 20350, 22385, 24623, 27086, 29794, 32767,
    ];
    let ch = usize::from(channels);
    if ch != 1 && ch != 2 {
        return None;
    }
    let header_len = ch * 4;
    let block_size = if block_align >= header_len { block_align } else { return None };
    let decode_nibble = |nibble: u8, pred: &mut i32, idx: &mut i32| -> i16 {
        let step = STEP_TABLE[*idx as usize];
        let mut diff = step >> 3;
        if nibble & 1 != 0 { diff += step >> 2; }
        if nibble & 2 != 0 { diff += step >> 1; }
        if nibble & 4 != 0 { diff += step; }
        if nibble & 8 != 0 { *pred -= diff; } else { *pred += diff; }
        *pred = (*pred).clamp(-32768, 32767);
        *idx = (*idx + INDEX_TABLE[usize::from(nibble & 0xF)]).clamp(0, 88);
        *pred as i16
    };
    let mut out = Vec::new();
    for block in data.chunks(block_size) {
        if block.len() < header_len {
            break;
        }
        let mut pred = [0i32; 2];
        let mut idx = [0i32; 2];
        for c in 0..ch {
            pred[c] = i16::from_le_bytes([block[c * 4], block[c * 4 + 1]]) as i32;
            idx[c] = i32::from(block[c * 4 + 2]).clamp(0, 88);
            out.push(pred[c] as i16);
        }
        let body = &block[header_len..];
        if ch == 1 {
            for &byte in body {
                out.push(decode_nibble(byte & 0x0F, &mut pred[0], &mut idx[0]));
                out.push(decode_nibble(byte >> 4, &mut pred[0], &mut idx[0]));
            }
        } else {
            for chunk in body.chunks(8) {
                if chunk.len() < 8 {
                    break;
                }
                let mut left = [0i16; 8];
                let mut right = [0i16; 8];
                for i in 0..4 {
                    left[i * 2] = decode_nibble(chunk[i] & 0x0F, &mut pred[0], &mut idx[0]);
                    left[i * 2 + 1] = decode_nibble(chunk[i] >> 4, &mut pred[0], &mut idx[0]);
                    right[i * 2] = decode_nibble(chunk[i + 4] & 0x0F, &mut pred[1], &mut idx[1]);
                    right[i * 2 + 1] = decode_nibble(chunk[i + 4] >> 4, &mut pred[1], &mut idx[1]);
                }
                for i in 0..8 {
                    out.push(left[i]);
                    out.push(right[i]);
                }
            }
        }
    }
    (!out.is_empty()).then_some(out)
}

fn decode_compressed_wav(file: &[u8]) -> Option<Box<[u8]>> {
    if file.len() < 12 || &file[0..4] != b"RIFF" || &file[8..12] != b"WAVE" {
        return None;
    }
    let mut fmt_tag = 0u16;
    let mut channels = 0u16;
    let mut sample_rate = 0u32;
    let mut block_align = 0u16;
    let mut bits_per_sample = 0u16;
    let mut payload: Option<&[u8]> = None;
    let mut pos = 12usize;
    while pos + 8 <= file.len() {
        let id = &file[pos..pos + 4];
        let size = u32::from_le_bytes(file[pos + 4..pos + 8].try_into().ok()?) as usize;
        let body_start = pos + 8;
        let body_end = body_start.saturating_add(size).min(file.len());
        let body = &file[body_start..body_end];
        if id == b"fmt " && body.len() >= 16 {
            fmt_tag = u16::from_le_bytes([body[0], body[1]]);
            channels = u16::from_le_bytes([body[2], body[3]]);
            sample_rate = u32::from_le_bytes([body[4], body[5], body[6], body[7]]);
            block_align = u16::from_le_bytes([body[12], body[13]]);
            bits_per_sample = u16::from_le_bytes([body[14], body[15]]);
            if fmt_tag == 0xFFFE && body.len() >= 26 {
                fmt_tag = u16::from_le_bytes([body[24], body[25]]);
            }
        } else if id == b"data" {
            payload = Some(body);
        }
        let next = body_start.saturating_add(size).saturating_add(size & 1);
        if next <= pos {
            break;
        }
        pos = next;
    }
    let data = payload?;
    match fmt_tag {
        0x0055 | 0x0050 => {
            let mut decoder = rmp3::Decoder::new(data);
            let mut out_ch = 0u16;
            let mut out_sr = 0u32;
            let mut pcm = Vec::new();
            while let Some(frame) = decoder.next() {
                if let rmp3::Frame::Audio(audio) = frame {
                    if out_ch == 0 {
                        out_ch = audio.channels();
                        out_sr = audio.sample_rate();
                    }
                    if audio.channels() == out_ch {
                        pcm.extend(
                            audio
                                .samples()
                                .iter()
                                .map(|&s| (s.clamp(-1.0, 1.0) * 32767.0).round() as i16),
                        );
                    }
                }
            }
            if out_ch == 0 {
                out_ch = channels;
                out_sr = sample_rate;
            }
            build_pcm16_wav(out_ch, out_sr, &pcm)
        },
        0x0011 => {
            let pcm = decode_ima_adpcm(data, channels, usize::from(block_align))?;
            build_pcm16_wav(channels, sample_rate, &pcm)
        },
        0x0003 if bits_per_sample == 32 => {
            let pcm: Vec<i16> = data
                .chunks_exact(4)
                .map(|b| {
                    let s = f32::from_le_bytes([b[0], b[1], b[2], b[3]]);
                    (s.clamp(-1.0, 1.0) * 32767.0).round() as i16
                })
                .collect();
            build_pcm16_wav(channels, sample_rate, &pcm)
        },
        _ => None,
    }
}
