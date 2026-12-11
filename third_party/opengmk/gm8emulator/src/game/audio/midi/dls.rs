use std::{collections::HashMap, ops::Range};

pub(super) struct Bank {
    instruments: HashMap<(u32, u32), Vec<Region>>,
    waves: Vec<Wave>,
}

pub(super) struct Wave {
    pub(super) rate: u32,
    pub(super) samples: Box<[i16]>,
}

pub(super) struct Region {
    keys: (u16, u16),
    velocities: (u16, u16),
    wave: usize,
    pub(super) key_group: u16,
    pub(super) root: f64,
    pub(super) gain: f32,
    pub(super) sample_loop: Option<Range<usize>>,
    pub(super) envelope: Envelope,
}

#[derive(Clone, Copy)]
pub(super) struct Envelope {
    pub(super) attack: f32,
    pub(super) decay: f32,
    pub(super) sustain: f32,
    pub(super) release: f32,
}

impl Default for Envelope {
    fn default() -> Self {
        Self { attack: 0.002, decay: 0.0, sustain: 1.0, release: 0.06 }
    }
}

impl Envelope {
    fn with_articulation(mut self, chunks: &[u8]) -> Option<Self> {
        let Some(list) = chunk(chunks, b"lart") else { return Some(self) };
        let art = chunk(list, b"art1")?;
        let offset = u32_at(art, 0)? as usize;
        let count = u32_at(art, 4)? as usize;
        for connection in art.get(offset..)?.chunks_exact(12).take(count) {
            // Static EG1 articulation, in DLS timecents or tenths of a percent.
            if connection[..4] != [0; 4] || connection[6..8] != [0; 2] {
                continue;
            }
            let scale = u32_at(connection, 8)? as i32;
            let value = scale as f32 / 65536.0;
            let seconds = || if scale == i32::MIN { 0.0 } else { 2.0f32.powf(value / 1200.0) };
            match u16_at(connection, 4)? {
                0x206 => self.attack = seconds(),
                0x207 => self.decay = seconds(),
                0x209 => self.release = seconds(),
                0x20a => self.sustain = (value / 1000.0).clamp(0.0, 1.0),
                _ => (),
            }
        }
        Some(self)
    }
}

impl Bank {
    pub(super) fn read(file: &[u8]) -> Option<Self> {
        let dls = chunk(file, b"DLS ")?;
        let pool = chunk(dls, b"wvpl")?;
        let table = chunk(dls, b"ptbl")?;
        let count = u32_at(table, 4)? as usize;
        let cues = table.get(u32_at(table, 0)? as usize..)?;
        let mut waves = Vec::new();
        let mut wave_params = Vec::new();
        for cue in cues.get(..count.checked_mul(4)?)?.chunks_exact(4) {
            let wave = chunks(pool.get(u32_at(cue, 0)? as usize..)?).next()?;
            if wave.0 != *b"wave" {
                return None;
            }
            let fmt = chunk(wave.1, b"fmt ")?;
            // Windows GM.DLS stores mono, signed 16-bit PCM waves.
            let rate = u32_at(fmt, 4)?;
            if u16_at(fmt, 0)? != 1 || u16_at(fmt, 2)? != 1 || u16_at(fmt, 14)? != 16 || rate == 0 {
                return None;
            }
            let samples = chunk(wave.1, b"data")?
                .chunks_exact(2)
                .map(|s| i16::from_le_bytes([s[0], s[1]]))
                .collect();
            waves.push(Wave { rate, samples });
            wave_params.push(chunk(wave.1, b"wsmp"));
        }

        let mut instruments = HashMap::new();
        for (_, item) in chunks(chunk(dls, b"lins")?).filter(|(tag, _)| tag == b"ins ") {
            let hdr = chunk(item, b"insh")?;
            let bank = u32_at(hdr, 4)?;
            let program = u32_at(hdr, 8)?;
            let envelope = Envelope::default().with_articulation(item)?;
            let mut regions = Vec::new();
            for (_, reg) in chunks(chunk(item, b"lrgn")?).filter(|(tag, _)| matches!(tag, b"rgn " | b"rgn2")) {
                let header = chunk(reg, b"rgnh")?;
                let wave = u32_at(chunk(reg, b"wlnk")?, 8)? as usize;
                let region = Region::read(
                    header, wave, waves.get(wave)?.samples.len(),
                    chunk(reg, b"wsmp").or(wave_params[wave])?,
                    envelope.with_articulation(reg)?,
                )?;
                regions.push(region);
            }
            instruments.insert((bank, program), regions);
        }
        (instruments.contains_key(&(0, 0)) && instruments.contains_key(&(0x8000_0000, 0)))
            .then_some(Self { instruments, waves })
    }

    pub(super) fn regions(
        &self, bank: u32, program: u8, drum: bool, key: u8, velocity: u8,
    ) -> impl Iterator<Item = (&Region, &Wave)> {
        let bank_flags = if drum { 0x8000_0000 } else { 0 };
        self.instruments.get(&(bank | bank_flags, program.into()))
            .or_else(|| self.instruments.get(&(bank_flags, if drum { 0 } else { program.into() })))
            .into_iter().flatten().filter_map(move |region| {
                let (lo, hi) = region.keys;
                let (quiet, loud) = region.velocities;
                ((lo..=hi).contains(&key.into()) && (quiet..=loud).contains(&velocity.into()))
                    .then(|| (region, &self.waves[region.wave]))
            })
    }
}

impl Region {
    fn read(header: &[u8], wave: usize, length: usize, wsmp: &[u8], envelope: Envelope) -> Option<Self> {
        let sample_loop = if u32_at(wsmp, 16)? != 0 {
            let info = wsmp.get(u32_at(wsmp, 0)? as usize..)?;
            let start = u32_at(info, 8)? as usize;
            let end = start.checked_add(u32_at(info, 12)? as usize)?;
            (start < end && end <= length).then_some(start..end)
        } else {
            None
        };
        let cents = u16_at(wsmp, 6)? as i16;
        let attenuation = u32_at(wsmp, 8)? as i32 as f32 / 65536.0;
        Some(Self {
            keys: (u16_at(header, 0)?, u16_at(header, 2)?),
            velocities: (u16_at(header, 4)?, u16_at(header, 6)?),
            wave,
            key_group: u16_at(header, 10)?,
            root: f64::from(u16_at(wsmp, 4)?) + f64::from(cents) / 100.0,
            gain: 10.0f32.powf(attenuation.min(0.0) / 200.0),
            sample_loop,
            envelope,
        })
    }
}

fn chunks(mut data: &[u8]) -> impl Iterator<Item = ([u8; 4], &[u8])> {
    std::iter::from_fn(move || {
        let tag = data.get(..4)?.try_into().ok()?;
        let size = u32_at(data, 4)? as usize;
        let end = 8usize.checked_add(size)?;
        let body = data.get(8..end)?;
        data = data.get(end.checked_add(size & 1)?..).unwrap_or_default();
        if matches!(&tag, b"RIFF" | b"LIST") {
            Some((body.get(..4)?.try_into().ok()?, &body[4..]))
        } else {
            Some((tag, body))
        }
    })
}

fn chunk<'a>(data: &'a [u8], wanted: &[u8; 4]) -> Option<&'a [u8]> {
    chunks(data).find_map(|(tag, body)| (&tag == wanted).then_some(body))
}

fn u16_at(data: &[u8], offset: usize) -> Option<u16> {
    Some(u16::from_le_bytes(data.get(offset..)?.get(..2)?.try_into().ok()?))
}

fn u32_at(data: &[u8], offset: usize) -> Option<u32> {
    Some(u32::from_le_bytes(data.get(offset..)?.get(..4)?.try_into().ok()?))
}
