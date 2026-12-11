use lewton::inside_ogg::OggStreamReader;
use rmp3::{ffi, MAX_SAMPLES_PER_FRAME};
use super::{pack, tracker};
use crate::game::audio::wma;
use std::{
    collections::{HashMap, VecDeque},
    fs::{self, File},
    io::{self, BufReader, Cursor, Read, Seek, SeekFrom},
    path::{Path, PathBuf},
    sync::{Arc, Weak},
};
use udon::{source::Source, wav::WavPlayer};

#[derive(Clone, Copy, Debug)]
pub(super) enum Format {
    Ogg,
    Wav,
    Wma,
    Mp3,
    Mod,
    S3m,
}

impl Format {
    fn detect(bytes: &[u8], extension: &[u8]) -> Self {
        if bytes.starts_with(b"OggS") {
            Self::Ogg
        } else if bytes.starts_with(b"RIFF") && bytes.get(8..12) == Some(b"WAVE") {
            Self::Wav
        } else if wma::has_magic(bytes) {
            Self::Wma
        } else if tracker::is_s3m(bytes) {
            Self::S3m
        } else if tracker::channels(bytes).is_some() {
            Self::Mod
        } else if wma::has_extension(extension) {
            Self::Wma
        } else {
            Self::Mp3
        }
    }

    fn extension(path: &Path) -> &[u8] {
        path.extension().and_then(|extension| extension.to_str()).unwrap_or_default().as_bytes()
    }

    fn read_magic(file: &mut (impl Read + Seek)) -> io::Result<Vec<u8>> {
        let mut magic = Vec::new();
        file.take(1084).read_to_end(&mut magic)?;
        file.rewind()?;
        Ok(magic)
    }

    pub(super) fn probe(path: &Path, password: &[u8]) -> io::Result<(Self, bool, bool)> {
        let extension = Self::extension(path);
        let mut file = BufReader::new(File::open(path)?);
        let mut magic = Self::read_magic(&mut file)?;
        if magic.len() < 12 {
            return Err(invalid_audio());
        }
        let mut trailer = [0; 12];
        file.seek(SeekFrom::End(-12))?;
        file.read_exact(&mut trailer)?;
        if &trailer == pack::TRAILER {
            let (_, mask) = pack::password_parts(password);
            magic.truncate((file.stream_position()? as usize).saturating_sub(53));
            for (byte, key) in magic.iter_mut().zip(mask.iter().cycle()) {
                *byte ^= key;
            }
            return Ok((Self::detect(&magic, extension), false, true));
        }
        file.rewind()?;
        let format = Self::detect(&magic, extension);
        let deferred = match format {
            Self::Ogg => {
                read_ogg(file, None)?;
                true
            },
            Self::Mp3 if file.get_ref().metadata()?.len() > 256 * 1024 => {
                let mut bytes = Vec::new();
                file.read_to_end(&mut bytes)?;
                decode_mp3(&bytes, None)?;
                true
            },
            _ => false,
        };
        Ok((format, deferred, false))
    }
}

pub(super) struct Pcm {
    pub rate: u32,
    samples: Vec<[i16; 2]>,
}

impl Pcm {
    pub fn frames(&self) -> u64 {
        self.samples.len() as u64
    }

    pub fn frame(&self, n: u64) -> [f32; 2] {
        self.samples[n as usize].map(|sample| f32::from(sample) / 32768.0)
    }

    fn decode(file: &FileKey) -> io::Result<Self> {
        let extension = Format::extension(&file.path);
        if let Some(password) = &file.password {
            Self::read(Cursor::new(pack::unpack(fs::read(&file.path)?, password)?), extension)
        } else {
            Self::read(BufReader::new(File::open(&file.path)?), extension)
        }
    }

    fn read(mut file: impl Read + Seek, extension: &[u8]) -> io::Result<Self> {
        let magic = Format::read_magic(&mut file)?;
        let mut samples = Vec::new();
        let format = Format::detect(&magic, extension);
        let rate = match format {
            Format::Ogg => read_ogg(file, Some(&mut samples))?,
            Format::Mod | Format::S3m => {
                let mut bytes = Vec::new();
                file.read_to_end(&mut bytes)?;
                samples = if matches!(format, Format::S3m) {
                    tracker::decode_s3m(&bytes)
                } else {
                    tracker::decode(&bytes)
                }.ok_or_else(invalid_audio)?;
                tracker::RATE
            },
            Format::Wav | Format::Wma => {
                let mut bytes = Vec::new();
                file.read_to_end(&mut bytes)?;
                if matches!(format, Format::Wav) {
                    read_wav(bytes, &mut samples)?
                } else if let Some(wav) = wma::decode(&bytes) {
                    read_wav(wav, &mut samples)?
                } else if !wma::has_magic(&magic) {
                    decode_mp3(&bytes, Some(&mut samples))?
                } else {
                    return Err(invalid_audio());
                }
            },
            Format::Mp3 => {
                let mut bytes = Vec::new();
                file.read_to_end(&mut bytes)?;
                decode_mp3(&bytes, Some(&mut samples))?
            },
        };
        if rate == 0 || samples.is_empty() || samples.len() > u32::MAX as usize {
            return Err(invalid_audio());
        }
        Ok(Self { rate, samples })
    }
}

fn read_wav(bytes: impl Into<Vec<u8>>, samples: &mut Vec<[i16; 2]>) -> io::Result<u32> {
    let mut wav = WavPlayer::new(bytes).map_err(|_| invalid_audio())?;
    let channels = usize::from(wav.channel_count().get());
    let mut buffer = vec![0.0; channels * 512];
    while let count @ 1.. = wav.write_samples(&mut buffer) {
        samples.extend(buffer[..count].chunks_exact(channels).map(float_stereo));
    }
    Ok(wav.sample_rate().get())
}

fn read_ogg(mut file: impl Read + Seek, output: Option<&mut Vec<[i16; 2]>>) -> io::Result<u32> {
    fn decode(file: impl Read + Seek, mut output: Option<&mut Vec<[i16; 2]>>) -> io::Result<u32> {
        let mut ogg = OggStreamReader::new(file).map_err(io::Error::other)?;
        let rate = ogg.ident_hdr.audio_sample_rate;
        let channels = usize::from(ogg.ident_hdr.audio_channels);
        if rate == 0 || channels == 0 {
            return Err(invalid_audio());
        }
        while let Some(packet) = ogg.read_dec_packet_itl().map_err(io::Error::other)? {
            if usize::from(ogg.ident_hdr.audio_channels) != channels || ogg.ident_hdr.audio_sample_rate != rate {
                return Err(invalid_audio());
            }
            if let Some(output) = &mut output {
                output.extend(packet.chunks_exact(channels).map(stereo));
            } else if !packet.is_empty() {
                return Ok(rate);
            }
        }
        if output.is_some() { Ok(rate) } else { Err(invalid_audio()) }
    }

    match extract_vorbis(&mut file)? {
        Some(track) => decode(Cursor::new(track), output),
        None => decode(file, output),
    }
}

struct OggPage {
    header: [u8; 27],
    segments: Vec<u8>,
    payload_len: usize,
}

impl OggPage {
    fn read(file: &mut impl Read) -> io::Result<Option<Self>> {
        let mut header = [0; 27];
        if file.read(&mut header[..1])? == 0 {
            return Ok(None);
        }
        file.read_exact(&mut header[1..])?;
        if &header[..5] != b"OggS\0" {
            return Err(invalid_audio());
        }
        let mut segments = vec![0; usize::from(header[26])];
        file.read_exact(&mut segments)?;
        let payload_len = segments.iter().map(|&n| usize::from(n)).sum();
        Ok(Some(Self { header, segments, payload_len }))
    }

    fn serial(&self) -> [u8; 4] {
        self.header[14..18].try_into().unwrap()
    }

    fn bos(&self) -> bool {
        self.header[5] & 2 != 0
    }

    fn is_vorbis(&self, file: &mut impl Read) -> io::Result<bool> {
        if self.bos() && self.segments.first().is_some_and(|&len| len >= 7) {
            let mut prefix = [0; 7];
            file.read_exact(&mut prefix)?;
            return Ok(&prefix == b"\x01vorbis");
        }
        Ok(false)
    }
}

fn extract_vorbis(file: &mut (impl Read + Seek)) -> io::Result<Option<Vec<u8>>> {
    let first = OggPage::read(file)?.ok_or_else(invalid_audio)?;
    let payload = file.stream_position()?;
    let first_is_vorbis = first.is_vorbis(file)?;
    if first_is_vorbis {
        file.seek(SeekFrom::Start(payload + first.payload_len as u64))?;
        // All BOS pages in a multiplexed group precede any of its data pages.
        if OggPage::read(file)?.is_none_or(|page| !page.bos() && page.serial() == first.serial()) {
            file.rewind()?;
            return Ok(None);
        }
    }

    file.rewind()?;
    let mut track = Vec::new();
    let mut serial = None;
    while let Some(page) = OggPage::read(file)? {
        let payload = file.stream_position()?;
        if serial.is_none() && page.is_vorbis(file)? {
            serial = Some(page.serial());
            file.seek(SeekFrom::Start(payload))?;
        }
        if serial == Some(page.serial()) {
            track.extend_from_slice(&page.header);
            track.extend_from_slice(&page.segments);
            let start = track.len();
            track.resize(start + page.payload_len, 0);
            file.read_exact(&mut track[start..])?;
            if page.header[5] & 4 != 0 {
                break;
            }
        } else {
            file.seek(SeekFrom::Start(payload + page.payload_len as u64))?;
        }
    }
    serial.map(|_| Some(track)).ok_or_else(invalid_audio)
}

fn decode_mp3(mut bytes: &[u8], mut output: Option<&mut Vec<[i16; 2]>>) -> io::Result<u32> {
    // rmp3 0.3.1's high-level wrapper slices using frame_offset even when
    // minimp3 found no frame and only initialized frame_bytes. Use its FFI
    // directly and consume only the validated byte count.
    let mut decoder: ffi::mp3dec_t = unsafe { std::mem::zeroed() };
    let mut pcm = [0.0; MAX_SAMPLES_PER_FRAME];
    let mut rate = None;
    while bytes.len() >= 4 {
        let mut info: ffi::mp3dec_frame_info_t = unsafe { std::mem::zeroed() };
        // The input length fits c_int and the PCM array has the capacity
        // required by minimp3 for all supported MPEG layer III frames.
        let count = unsafe {
            ffi::mp3dec_decode_frame(&mut decoder, bytes.as_ptr(), bytes.len().min(i32::MAX as usize) as i32,
                pcm.as_mut_ptr(), &mut info)
        };
        let consumed = info.frame_bytes as usize;
        if !(1..=bytes.len()).contains(&consumed) {
            break;
        }
        bytes = &bytes[consumed..];
        if count > 0 && info.hz > 0 && matches!(info.channels, 1 | 2) && info.layer == 3 {
            let sample_rate = info.hz as u32;
            let channels = info.channels as usize;
            let frame = pcm.get(..count as usize * channels).ok_or_else(invalid_audio)?;
            if let Some(output) = &mut output {
                if *rate.get_or_insert(sample_rate) == sample_rate {
                    output.extend(frame.chunks_exact(channels).map(float_stereo));
                }
            } else {
                return Ok(sample_rate);
            }
        }
    }
    rate.ok_or_else(invalid_audio)
}

fn invalid_audio() -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, "invalid or unsupported audio data")
}

fn stereo(frame: &[i16]) -> [i16; 2] {
    match frame {
        &[mono] => [mono; 2],
        &[left, right] => [left, right],
        surround => [((surround.iter().map(|&sample| i32::from(sample)).sum::<i32>()) / surround.len() as i32) as i16; 2],
    }
}

fn float_stereo(frame: &[f32]) -> [i16; 2] {
    let quantize = |sample: f32| (sample * 32768.0).round() as i16;
    match frame {
        &[mono] => [quantize(mono); 2],
        &[left, right] => [quantize(left), quantize(right)],
        surround => [quantize(surround.iter().sum::<f32>() / surround.len() as f32); 2],
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn s3m_magic_selects_the_tracker_decoder() {
        let mut bytes = [0; 99];
        bytes[29] = 16;
        bytes[32] = 1;
        bytes[36] = 1;
        bytes[42] = 2;
        bytes[44..48].copy_from_slice(b"SCRM");
        bytes[49] = 1;
        bytes[50] = 125;
        assert!(matches!(Format::detect(&bytes, b""), Format::S3m));
        let pcm = Pcm::read(Cursor::new(bytes), b"").unwrap();
        assert_eq!(pcm.rate, 44_100);
        assert_eq!(pcm.frames(), 64 * 882);
        assert_eq!(pcm.frame(0), [0.0; 2]);
    }

    fn other_page(flags: u8, serial: [u8; 4], packet: &[u8]) -> Vec<u8> {
        let mut page = vec![0; 28];
        page[..4].copy_from_slice(b"OggS");
        page[5] = flags;
        page[14..18].copy_from_slice(&serial);
        page[26] = 1;
        page[27] = packet.len() as u8;
        page.extend_from_slice(packet);
        page
    }

    #[test]
    fn multiplexed_ogg_probes_and_decodes_only_the_vorbis_track() {
        let vorbis = include_bytes!("test-tone.ogg");
        let mut stream = Cursor::new(vorbis);
        let head = OggPage::read(&mut stream).unwrap().unwrap();
        let boundary = stream.position() as usize + head.payload_len;
        let expected = Pcm::read(Cursor::new(vorbis), b"").unwrap();
        assert!(extract_vorbis(&mut Cursor::new(vorbis)).unwrap().is_none());
        let mut serial = head.serial();
        serial[0] ^= 1;
        let video_head = other_page(2, serial, b"\x80theora");
        let video_data = other_page(4, serial, b"OggS inside a packet");
        for vorbis_first in [false, true] {
            let mut muxed = Vec::new();
            if vorbis_first {
                muxed.extend_from_slice(&vorbis[..boundary]);
                muxed.extend_from_slice(&video_head);
            } else {
                muxed.extend_from_slice(&video_head);
                muxed.extend_from_slice(&vorbis[..boundary]);
            }
            muxed.extend_from_slice(&video_data);
            muxed.extend_from_slice(&vorbis[boundary..]);
            assert_eq!(read_ogg(Cursor::new(&muxed), None).unwrap(), expected.rate);
            let pcm = Pcm::read(Cursor::new(&muxed), b"").unwrap();
            assert_eq!(pcm.rate, expected.rate);
            assert_eq!(pcm.samples, expected.samples);
        }
        assert!(extract_vorbis(&mut Cursor::new(video_head)).is_err());
    }
}

#[derive(Default)]
pub(super) struct Cache {
    active: HashMap<FileKey, Weak<Pcm>>,
    recent: VecDeque<(FileKey, Arc<Pcm>)>,
    bytes: usize,
}

#[derive(Clone, PartialEq, Eq, Hash)]
struct FileKey {
    path: PathBuf,
    password: Option<Arc<[u8]>>,
}

impl Cache {
    pub fn get(&mut self, path: PathBuf, password: Option<Arc<[u8]>>) -> io::Result<Arc<Pcm>> {
        const BUDGET: usize = 64 * 1024 * 1024;
        let file = FileKey { path, password };
        if let Some(index) = self.recent.iter().position(|(cached, _)| cached == &file) {
            let entry = self.recent.remove(index).unwrap();
            let pcm = entry.1.clone();
            self.recent.push_back(entry);
            return Ok(pcm);
        }
        let pcm = match self.active.get(&file).and_then(Weak::upgrade) {
            Some(pcm) => pcm,
            None => {
                self.active.retain(|_, pcm| pcm.strong_count() > 0);
                let pcm = Arc::new(Pcm::decode(&file)?);
                self.active.insert(file.clone(), Arc::downgrade(&pcm));
                pcm
            },
        };
        let size = pcm.samples.capacity() * std::mem::size_of::<[i16; 2]>();
        if size <= BUDGET {
            while self.bytes > BUDGET - size {
                let (_, old) = self.recent.pop_front().unwrap();
                self.bytes -= old.samples.capacity() * std::mem::size_of::<[i16; 2]>();
            }
            self.bytes += size;
            self.recent.push_back((file, pcm.clone()));
        }
        Ok(pcm)
    }
}
