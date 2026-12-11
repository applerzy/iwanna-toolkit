// ProTracker/FastTracker use signed 8-bit samples and an Amiga period per note.
pub(super) const RATE: u32 = 44_100;
const HEADER: usize = 1084;
const MAX_FRAMES: usize = RATE as usize * 600;

pub(super) fn channels(bytes: &[u8]) -> Option<usize> {
    match bytes.get(1080..HEADER)? {
        b"M.K." | b"M!K!" | b"FLT4" => Some(4),
        b"FLT8" => Some(8),
        [n @ b'1'..=b'9', b'C', b'H', b'N'] | [b'T', b'D', b'Z', n @ b'1'..=b'9'] => Some((n - b'0').into()),
        [tens @ b'1'..=b'3', units @ b'0'..=b'9', b'C', b'H'] =>
            Some(usize::from(tens - b'0') * 10 + usize::from(units - b'0')).filter(|&n| n <= 32),
        _ => None,
    }
}

struct Sample<'a> {
    data: &'a [u8],
    tuning: f64,
    volume: i16,
    loop_start: usize,
    loop_end: usize,
}

#[derive(Clone, Copy, Default)]
struct Note {
    sample: u8,
    period: u16,
    effect: u8,
    param: u8,
}

impl Note {
    fn read(bytes: &[u8]) -> Self {
        Self {
            sample: (bytes[0] & 0xf0) | (bytes[2] >> 4),
            period: u16::from_be_bytes([bytes[0] & 15, bytes[1]]),
            effect: bytes[2] & 15,
            param: bytes[3],
        }
    }
}

#[derive(Clone, Default)]
struct Voice {
    selected: Option<usize>,
    playing: Option<usize>,
    position: f64,
    looped: bool,
    volume: i16,
    period: u16,
    target: u16,
    porta_speed: u16,
    vibrato: u8,
    vibrato_phase: u8,
    offset: usize,
    loop_row: usize,
    loop_remaining: u8,
}

impl Voice {
    fn note(&mut self, note: Note, samples: &[Sample<'_>]) {
        if let Some(sample) = note.sample.checked_sub(1).map(usize::from).filter(|&i| i < samples.len()) {
            self.selected = Some(sample);
            self.volume = samples[sample].volume;
        }
        if note.effect == 9 && note.param != 0 {
            self.offset = usize::from(note.param) * 256;
        }
        if note.period == 0 {
            return;
        }
        if matches!(note.effect, 3 | 5) && self.period != 0 {
            self.target = note.period;
        } else {
            self.period = note.period;
            self.target = 0;
            self.position = if note.effect == 9 { self.offset as f64 } else { 0.0 };
            self.looped = false;
            self.playing = self.selected;
            self.vibrato_phase = 0;
        }
    }

    fn slide(&mut self, amount: i16) {
        if self.period != 0 {
            self.period = (self.period as i16 + amount).clamp(28, 4095) as u16;
        }
    }

    fn slide_volume(&mut self, param: u8) {
        let up = i16::from(param >> 4);
        let down = i16::from(param & 15);
        self.volume = (self.volume + if up != 0 { up } else { -down }).clamp(0, 64);
    }

    fn delta(&mut self, note: Note, tick: usize, samples: &[Sample<'_>]) -> f64 {
        let param = note.param;
        let sub = param >> 4;
        let value = param & 15;
        if note.effect == 0xe && sub == 0xd && tick == usize::from(value) && tick != 0 {
            self.note(note, samples);
        }
        if note.effect == 0xe && sub == 0xc && tick == usize::from(value) {
            self.volume = 0;
        }
        if tick != 0 {
            match note.effect {
                1 => self.slide(-i16::from(param)),
                2 => self.slide(i16::from(param)),
                3 | 5 if self.target != 0 && self.period != 0 => {
                    self.period = if self.period < self.target {
                        self.period.saturating_add(self.porta_speed).min(self.target)
                    } else {
                        self.period.saturating_sub(self.porta_speed).max(self.target)
                    };
                },
                _ => (),
            }
            if matches!(note.effect, 5 | 6 | 0xa) {
                self.slide_volume(param);
            }
        }

        let Some(sample) = self.playing.map(|i| &samples[i]) else { return 0.0 };
        if self.period == 0 {
            return 0.0;
        }
        let mut period = f64::from(self.period);
        if note.effect == 0 && param != 0 {
            let semitones = match tick % 3 { 1 => sub, 2 => value, _ => 0 };
            period /= 2.0f64.powf(f64::from(semitones) / 12.0);
        }
        if matches!(note.effect, 4 | 6) && tick != 0 {
            let phase = f64::from(self.vibrato_phase) * std::f64::consts::TAU / 64.0;
            period += phase.sin() * f64::from(self.vibrato & 15) * 2.0;
            self.vibrato_phase = self.vibrato_phase.wrapping_add(self.vibrato >> 4) & 63;
        }
        7_093_789.2 * sample.tuning / (2.0 * period.max(1.0) * f64::from(RATE))
    }

    fn mix(&mut self, step: f64, samples: &[Sample<'_>]) -> f64 {
        let Some(id) = self.playing else { return 0.0 };
        let sample = &samples[id];
        let end = if self.looped { sample.loop_end } else { sample.data.len() };
        if self.position >= end as f64 {
            if sample.loop_end <= sample.loop_start {
                self.playing = None;
                return 0.0;
            }
            let length = (sample.loop_end - sample.loop_start) as f64;
            self.position = sample.loop_start as f64 + (self.position - end as f64) % length;
            self.looped = true;
        }
        let value = i16::from(sample.data[self.position as usize] as i8) * self.volume;
        self.position += step;
        f64::from(value)
    }
}

pub(super) fn decode(bytes: &[u8]) -> Option<Vec<[i16; 2]>> {
    let channels = channels(bytes)?;
    let length = usize::from(bytes[950]);
    if !(1..=128).contains(&length) {
        return None;
    }
    // FLT8 stores each eight-channel pattern as two consecutive four-channel patterns.
    let split = &bytes[1080..HEADER] == b"FLT8";
    let orders: Vec<usize> = bytes[952..952 + length].iter().map(|&p| usize::from(p) >> usize::from(split)).collect();
    let pattern_size = 64 * channels * 4;
    let pattern_count = *orders.iter().max()? + 1;
    let mut sample_offset = HEADER + pattern_count * pattern_size;
    let patterns = bytes.get(HEADER..sample_offset)?;
    let mut samples = Vec::with_capacity(31);
    let words = |header: &[u8], pos| 2 * usize::from(u16::from_be_bytes([header[pos], header[pos + 1]]));
    for header in bytes[20..950].chunks_exact(30) {
        let len = words(header, 22);
        let data = bytes.get(sample_offset..sample_offset + len)?;
        sample_offset += len;
        let fine = ((header[24] << 4) as i8) >> 4;
        let loop_start = words(header, 26);
        let loop_len = words(header, 28);
        let loop_end = if loop_len > 2 { (loop_start + loop_len).min(len) } else { 0 };
        samples.push(Sample {
            data, tuning: 2.0f64.powf(f64::from(fine) / 96.0), volume: i16::from(header[25].min(64)),
            loop_start, loop_end,
        });
    }

    let mut voices = vec![Voice::default(); channels];
    let mut notes = vec![Note::default(); channels];
    let mut steps = vec![0.0; channels];
    let mut visits = vec![[0u8; 64]; length];
    let (mut order, mut row) = (0, 0);
    let (mut speed, mut bpm) = (6, 125);
    let mut frame_fraction = 0.0;
    let mut output = Vec::new();
    let gain = 4.0 / channels.div_ceil(4) as f64;

    while order < length && output.len() < MAX_FRAMES {
        let count = &mut visits[order][row];
        if *count == 16 {
            break;
        }
        *count += 1;
        let mut jump = None;
        let mut break_row = None;
        let mut loop_row = None;
        let mut delay = 0;
        for (channel, (voice, note)) in voices.iter_mut().zip(&mut notes).enumerate() {
            let slot = if split { channel / 4 * 256 + row * 4 + channel % 4 } else { row * channels + channel };
            let offset = orders[order] * pattern_size + slot * 4;
            *note = Note::read(&patterns[offset..offset + 4]);
            let param = note.param;
            if !(note.effect == 0xe && param >> 4 == 0xd && param & 15 != 0) {
                voice.note(*note, &samples);
            }
            match note.effect {
                3 if param != 0 => voice.porta_speed = u16::from(param),
                4 => {
                    if param >> 4 != 0 { voice.vibrato = (voice.vibrato & 15) | (param & 0xf0); }
                    if param & 15 != 0 { voice.vibrato = (voice.vibrato & 0xf0) | (param & 15); }
                },
                0xb => jump = Some(usize::from(param)),
                0xc => voice.volume = i16::from(param.min(64)),
                0xd => {
                    let target = usize::from(param >> 4) * 10 + usize::from(param & 15);
                    break_row = Some(if target < 64 { target } else { 0 });
                },
                0xe => {
                    let value = param & 15;
                    match param >> 4 {
                        1 => voice.slide(-i16::from(value)),
                        2 => voice.slide(i16::from(value)),
                        6 if value == 0 => voice.loop_row = row,
                        6 => {
                            if voice.loop_remaining == 0 {
                                voice.loop_remaining = value;
                                loop_row = Some(voice.loop_row);
                            } else {
                                voice.loop_remaining -= 1;
                                if voice.loop_remaining != 0 { loop_row = Some(voice.loop_row); }
                            }
                        },
                        0xa => voice.slide_volume(value << 4),
                        0xb => voice.slide_volume(value),
                        0xe => delay = usize::from(value),
                        _ => (),
                    }
                },
                0xf if (1..32).contains(&param) => speed = usize::from(param),
                0xf if param >= 32 => bpm = u32::from(param),
                _ => (),
            }
        }

        for tick in 0..speed * (delay + 1) {
            for ((voice, &note), step) in voices.iter_mut().zip(&notes).zip(&mut steps) {
                *step = voice.delta(note, tick, &samples);
            }
            frame_fraction += f64::from(RATE) * 2.5 / f64::from(bpm);
            let frames = frame_fraction as usize;
            frame_fraction -= frames as f64;
            for _ in 0..frames.min(MAX_FRAMES - output.len()) {
                let mut frame = [0.0; 2];
                for (channel, (voice, &step)) in voices.iter_mut().zip(&steps).enumerate() {
                    let side = usize::from(matches!(channel % 4, 1 | 2));
                    frame[side] += voice.mix(step, &samples);
                }
                output.push(frame.map(|value| (value * gain) as i16));
            }
            if output.len() == MAX_FRAMES { break; }
        }

        let previous_order = order;
        if jump.is_some() || break_row.is_some() {
            order = jump.unwrap_or(order + 1);
            row = break_row.unwrap_or(0);
            if order < length && visits[order][row] != 0 { break; }
        } else if let Some(target) = loop_row {
            row = target;
        } else if row == 63 {
            order += 1;
            row = 0;
        } else {
            row += 1;
        }
        if order != previous_order {
            for voice in &mut voices {
                voice.loop_row = 0;
                voice.loop_remaining = 0;
            }
        }
    }
    Some(output)
}

pub(super) fn is_s3m(bytes: &[u8]) -> bool {
    bytes.get(44..48) == Some(b"SCRM")
}

struct S3mSample<'a> {
    left: &'a [u8],
    right: &'a [u8],
    wide: bool,
    volume: i16,
    c4_speed: f64,
    loop_start: usize,
    end: usize,
}

impl<'a> S3mSample<'a> {
    fn read(bytes: &'a [u8], offset: usize) -> Option<Option<Self>> {
        if offset == 0 {
            return Some(None);
        }
        let header = bytes.get(offset..offset + 80)?;
        if header[0] != 1 {
            return Some(None);
        }
        let word = |pos| u32::from_le_bytes(header[pos..pos + 4].try_into().unwrap()) as usize;
        let length = word(16);
        if length == 0 {
            return Some(None);
        }
        if header[30] != 0 || &header[76..80] != b"SCRS" {
            return None;
        }
        let offset = usize::from(u16::from_le_bytes([header[14], header[15]])) | (usize::from(header[13]) << 16);
        let offset = offset * 16;
        let flags = header[31];
        let wide = flags & 4 != 0;
        let plane = length.checked_mul(if wide { 2 } else { 1 })?;
        let right_offset = offset.checked_add(plane)?;
        let left = bytes.get(offset..right_offset)?;
        let right = if flags & 2 != 0 {
            bytes.get(right_offset..right_offset.checked_add(plane)?)?
        } else {
            left
        };
        let loop_start = word(20);
        let loop_end = word(24).min(length);
        let looped = flags & 1 != 0 && loop_start < loop_end;
        Some(Some(Self {
            left, right, wide, volume: i16::from(header[28].min(64)), c4_speed: word(32) as f64,
            loop_start: if looped { loop_start } else { length },
            end: if looped { loop_end } else { length },
        }))
    }

    fn frame(&self, pos: usize, signed: bool) -> [i32; 2] {
        [self.left, self.right].map(|plane| {
            if self.wide {
                let bits = u16::from_le_bytes([plane[pos * 2], plane[pos * 2 + 1]]);
                i32::from(if signed { bits } else { bits ^ 0x8000 } as i16)
            } else {
                let bits = plane[pos];
                i32::from(if signed { bits } else { bits ^ 0x80 } as i8) * 256
            }
        })
    }
}

#[derive(Clone, Copy, Default)]
struct S3mCell {
    pitch: Option<u8>,
    instrument: u8,
    volume: Option<u8>,
    effect: u8,
    param: u8,
}

type S3mRow = [S3mCell; 32];

fn s3m_pattern(bytes: &[u8], offset: usize) -> Option<Vec<S3mRow>> {
    let mut rows = vec![[S3mCell::default(); 32]; 64];
    if offset == 0 {
        return Some(rows);
    }
    // The packed length includes its two-byte prefix.
    let length = usize::from(u16::from_le_bytes(bytes.get(offset..offset + 2)?.try_into().ok()?));
    let mut stream = bytes.get(offset + 2..offset + length)?.iter().copied();
    for row in &mut rows {
        loop {
            let control = stream.next()?;
            if control == 0 {
                break;
            }
            let cell = &mut row[usize::from(control & 31)];
            if control & 32 != 0 {
                cell.pitch = Some(stream.next()?);
                cell.instrument = stream.next()?;
            }
            if control & 64 != 0 {
                cell.volume = Some(stream.next()?);
            }
            if control & 128 != 0 {
                cell.effect = stream.next()?;
                cell.param = stream.next()?;
            }
        }
    }
    Some(rows)
}

#[derive(Default)]
struct S3mVoice {
    selected: Option<usize>,
    playing: Option<usize>,
    position: f64,
    step: f64,
    volume: i16,
    slide: u8,
}

impl S3mVoice {
    fn note(&mut self, cell: S3mCell, samples: &[Option<S3mSample<'_>>]) {
        if let Some(sample) = cell.instrument.checked_sub(1).map(usize::from).filter(|&i| i < samples.len()) {
            self.selected = Some(sample);
            self.volume = samples[sample].as_ref().map_or(0, |sample| sample.volume);
        }
        match cell.pitch {
            Some(254) => self.playing = None,
            Some(pitch) if pitch < 128 && pitch & 15 < 12 => {
                self.playing = self.selected.filter(|&i| samples[i].is_some());
                if let Some(sample) = self.playing.and_then(|i| samples[i].as_ref()) {
                    let semitones = i32::from(pitch >> 4) * 12 + i32::from(pitch & 15) - 48;
                    self.step = sample.c4_speed * 2.0f64.powf(f64::from(semitones) / 12.0) / f64::from(RATE);
                    self.position = 0.0;
                }
            },
            _ => (),
        }
        if let Some(volume @ 0..=64) = cell.volume {
            self.volume = i16::from(volume);
        }
        if cell.effect == 4 && cell.param != 0 {
            self.slide = cell.param;
        }
    }

    fn slide_volume(&mut self, tick: usize, fast: bool) {
        let up = i16::from(self.slide >> 4);
        let down = i16::from(self.slide & 15);
        let amount = match (up, down) {
            (up, 0) if tick != 0 || fast || up == 15 => up,
            (0, down) if tick != 0 || fast || down == 15 => -down,
            (up, 15) if tick == 0 => up,
            (15, down) if tick == 0 => -down,
            _ => 0,
        };
        self.volume = (self.volume + amount).clamp(0, 64);
    }

    fn mix(&mut self, samples: &[Option<S3mSample<'_>>], signed: bool) -> [i32; 2] {
        let Some(sample) = self.playing.and_then(|i| samples[i].as_ref()) else { return [0; 2] };
        if self.position >= sample.end as f64 {
            if sample.loop_start == sample.end {
                self.playing = None;
                return [0; 2];
            }
            self.position = sample.loop_start as f64
                + (self.position - sample.end as f64) % (sample.end - sample.loop_start) as f64;
        }
        let frame = sample.frame(self.position as usize, signed);
        self.position += self.step;
        frame.map(|value| value * i32::from(self.volume))
    }
}

pub(super) fn decode_s3m(bytes: &[u8]) -> Option<Vec<[i16; 2]>> {
    let header = bytes.get(..96)?;
    if !is_s3m(header) || header[29] != 16 {
        return None;
    }
    let word = |pos| usize::from(u16::from_le_bytes([header[pos], header[pos + 1]]));
    let order_end = 96 + word(32);
    let instrument_end = order_end + 2 * word(34);
    let pattern_end = instrument_end + 2 * word(36);
    let orders = bytes.get(96..order_end)?;
    let signed = match word(42) {
        1 => true,
        2 => false,
        _ => return None,
    };
    let paragraphs = |table: &'_ [u8]| {
        table.chunks_exact(2).map(|p| usize::from(u16::from_le_bytes([p[0], p[1]])) * 16).collect::<Vec<_>>()
    };
    let samples = paragraphs(bytes.get(order_end..instrument_end)?).into_iter().take(255)
        .map(|offset| S3mSample::read(bytes, offset)).collect::<Option<Vec<_>>>()?;
    let patterns = paragraphs(bytes.get(instrument_end..pattern_end)?).into_iter().take(254)
        .map(|offset| s3m_pattern(bytes, offset)).collect::<Option<Vec<_>>>()?;
    let panning = if header[53] == 252 { bytes.get(pattern_end..pattern_end + 32)? } else { &[] };
    let stereo = header[51] & 128 != 0;
    let mut channels: Vec<_> = header[64..96].iter().enumerate().filter_map(|(i, &channel)| {
        if channel >= 16 {
            return None;
        }
        let pan = if !stereo {
            0.5
        } else if let Some(&pan) = panning.get(i).filter(|&&pan| pan & 32 != 0) {
            f64::from(pan & 15) / 15.0
        } else if channel < 8 {
            0.2
        } else {
            0.8
        };
        Some((i, [1.0 - pan, pan], S3mVoice::default()))
    }).collect();
    let fast_slides = word(38) & 64 != 0 || word(40) == 0x1300;
    let gain = f64::from(header[48].min(64)) * f64::from((header[51] & 127).max(16)) / (64.0 * 64.0 * 48.0);
    let mut speed = if header[49] == 0 { 6 } else { usize::from(header[49]) };
    let mut bpm = if header[50] < 32 { 125 } else { header[50] };
    let (mut order, mut row) = (0, 0);
    let mut visited = vec![[false; 64]; orders.len()];
    let mut frame_fraction = 0.0;
    let mut output = Vec::new();
    while let Some(&pattern) = orders.get(order) {
        match pattern {
            255 => break,
            254 => {
                order += 1;
                continue;
            },
            _ => (),
        }
        if output.len() == MAX_FRAMES || std::mem::replace(&mut visited[order][row], true) {
            break;
        }
        let cells = &patterns.get(usize::from(pattern))?[row];
        let mut jump = None;
        let mut break_row = None;
        for (index, _, voice) in &mut channels {
            let cell = cells[*index];
            voice.note(cell, &samples);
            match cell.effect {
                1 if cell.param != 0 => speed = usize::from(cell.param),
                2 => jump = Some(usize::from(cell.param)),
                3 => {
                    let target = usize::from(cell.param >> 4) * 10 + usize::from(cell.param & 15);
                    break_row = Some(if target < 64 { target } else { 0 });
                },
                20 if cell.param >= 32 => bpm = cell.param,
                _ => (),
            }
        }
        for tick in 0..speed {
            for (index, _, voice) in &mut channels {
                if cells[*index].effect == 4 {
                    voice.slide_volume(tick, fast_slides);
                }
            }
            frame_fraction += f64::from(RATE) * 2.5 / f64::from(bpm);
            let frames = frame_fraction as usize;
            frame_fraction -= frames as f64;
            for _ in 0..frames.min(MAX_FRAMES - output.len()) {
                let mut frame = [0.0; 2];
                for (_, pan, voice) in &mut channels {
                    let sample = voice.mix(&samples, signed);
                    for side in 0..2 {
                        frame[side] += f64::from(sample[side]) * pan[side];
                    }
                }
                output.push(frame.map(|value| (value * gain) as i16));
            }
            if output.len() == MAX_FRAMES {
                break;
            }
        }
        if jump.is_some() || break_row.is_some() || row == 63 {
            order = jump.unwrap_or(order + 1);
            row = break_row.unwrap_or(0);
        } else {
            row += 1;
        }
    }
    Some(output)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn s3m_renders_pcm_and_stops_at_order_loops_or_end_markers() {
        let mut bytes = vec![0; 400];
        bytes[29] = 16;
        bytes[32..38].copy_from_slice(&[5, 0, 1, 0, 2, 0]);
        bytes[44..48].copy_from_slice(b"SCRM");
        bytes[48..52].copy_from_slice(&[64, 6, 125, 128 | 48]);
        bytes[64..96].fill(255);
        bytes[64..67].copy_from_slice(&[0, 8, 9]);
        bytes[96..107].copy_from_slice(&[0, 254, 1, 255, 0, 7, 0, 12, 0, 18, 0]);
        let sample = &mut bytes[112..192];
        sample[0] = 1;
        sample[14] = 24;
        sample[16] = 3;
        sample[24] = 2;
        sample[28] = 64;
        sample[31] = 1;
        sample[32..36].copy_from_slice(&RATE.to_le_bytes());
        sample[76..80].copy_from_slice(b"SCRS");
        // C-4, volume 32, D04; A02 and TFA on the two other channels; C12 on the next row.
        let first_rows = [0xe0, 0x40, 1, 32, 4, 4, 0x81, 1, 2, 0x82, 20, 250, 0, 0x80, 3, 0x12, 0];
        bytes[192..194].copy_from_slice(&((2 + first_rows.len() + 62) as u16).to_le_bytes());
        bytes[194..194 + first_rows.len()].copy_from_slice(&first_rows);
        // Row 12 remembers D04 on the playing channel and jumps back to order 0.
        bytes[288..290].copy_from_slice(&72u16.to_le_bytes());
        bytes[302..308].copy_from_slice(&[0x80, 4, 0, 0x81, 2, 0]);
        for (encoding, waveform) in [(1, [64, 192, 100]), (2, [192, 64, 228])] {
            bytes[42] = encoding;
            bytes[384..387].copy_from_slice(&waveform);
            for jump in [0, 3] {
                bytes[307] = jump;
                let pcm = decode_s3m(&bytes).unwrap();
                assert_eq!(pcm.len(), 6 * 441);
                assert_eq!(&pcm[..3], &[[6553, 1638], [-6553, -1638], [6553, 1638]]);
                assert_eq!(pcm[441][0].abs(), 5734);
                assert_eq!(pcm[5 * 441][0].abs(), 4915);
            }
        }
        assert!(decode_s3m(&bytes[..386]).is_none());
        bytes[288] = 2;
        assert!(decode_s3m(&bytes).is_none());
    }

    #[test]
    fn recognizes_common_channel_signatures() {
        for (signature, count) in [
            (b"M.K.", 4), (b"M!K!", 4), (b"FLT4", 4), (b"4CHN", 4), (b"6CHN", 6),
            (b"8CHN", 8), (b"12CH", 12), (b"TDZ3", 3), (b"FLT8", 8),
        ] {
            let mut bytes = [0; HEADER];
            bytes[1080..].copy_from_slice(signature);
            assert_eq!(channels(&bytes), Some(count));
        }
    }

    #[test]
    fn mixes_looped_samples_and_stops_at_a_backward_jump() {
        for signature in [b"M.K.", b"FLT8"] {
            let mut bytes = vec![0; HEADER];
            bytes[1080..].copy_from_slice(signature);
            bytes[950] = 1;
            bytes[42..50].copy_from_slice(&[0, 4, 1, 64, 0, 0, 0, 4]);
            let channels = channels(&bytes).unwrap();
            bytes.resize(HEADER + 64 * channels * 4, 0);
            // A note with sample 1, speed 3, then a jump to the first row.
            bytes[HEADER..HEADER + 4].copy_from_slice(&[1, 172, 0x1f, 3]);
            let next = HEADER + if channels == 8 { 16 } else { channels * 4 };
            bytes[next..next + 4].copy_from_slice(&[0, 0, 0xb, 0]);
            bytes.extend([64, 64, 64, 64, 192, 192, 192, 192]);
            let pcm = decode(&bytes).unwrap();
            assert_eq!(pcm.len(), 6 * 882);
            assert!(pcm.iter().any(|[left, _]| *left > 0));
            assert!(pcm[1000..].iter().any(|[left, right]| *left < 0 && *right == 0));
            assert!(decode(&bytes[..bytes.len() - 1]).is_none());
        }
    }
}

