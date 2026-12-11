use image::{codecs::gif::GifDecoder, AnimationDecoder, ImageError, ImageFormat, Pixel, RgbaImage};
use std::{
    fs::{self, File, OpenOptions},
    io::{self, BufReader, BufWriter, Read, Seek, SeekFrom, Write},
    path::{Component, Path},
};

pub type Result<T> = std::result::Result<T, Error>;

#[derive(Debug)]
pub enum TextHandle {
    Read(BufReader<File>),
    Write(BufWriter<File>),
}
#[derive(Debug)]
pub enum BinaryHandle {
    Read(BufReader<File>),
    Write(BufWriter<File>),
    ReadWrite(File),
}

#[derive(Clone, Copy, Debug)]
pub enum AccessMode {
    Read,
    Write,
    Special, // 'append' for text files, 'read-write' for binary
}

#[derive(Debug)]
pub enum Error {
    LegacyFileUnopened,
    InvalidFile(i32),
    CantRead,
    CantWrite,
    IOError(io::Error),
    ImageError(ImageError),
}

impl From<io::Error> for Error {
    fn from(e: io::Error) -> Self {
        Self::IOError(e)
    }
}

impl From<ImageError> for Error {
    fn from(e: ImageError) -> Self {
        Self::ImageError(e)
    }
}

impl std::fmt::Display for Error {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::LegacyFileUnopened => write!(f, "file is not opened"),
            Self::InvalidFile(handle) => write!(f, "invalid file handle {}", handle),
            Self::CantRead => write!(f, "file is not open for reading"),
            Self::CantWrite => write!(f, "file is not open for writing"),
            Self::IOError(err) => write!(f, "io error: {}", err),
            Self::ImageError(err) => write!(f, "image error: {}", err),
        }
    }
}

// Helper functions

fn read_until<P>(file: impl Read, mut end_pred: P) -> io::Result<Vec<u8>>
where
    P: FnMut(u8) -> bool,
{
    let mut out = Vec::new();
    for byte_maybe in file.bytes() {
        let byte = byte_maybe?;
        out.push(byte);
        if end_pred(byte) {
            break
        }
    }
    Ok(out)
}

// Returns Ok(false) on EOF
fn skip_until<P>(file: impl Read, end_pred: P) -> io::Result<bool>
where
    P: Fn(u8) -> bool,
{
    for byte in file.bytes() {
        if end_pred(byte?) {
            return Ok(true)
        }
    }
    Ok(false)
}

/// Converts a GML string into a valid filepath by replacing backslashes with file separators
pub fn to_path(path: &str) -> std::borrow::Cow<str> {
    path.replace("\\", std::path::MAIN_SEPARATOR_STR).into()
}

fn open_for_write(path: &str, mut open: impl FnMut() -> io::Result<File>) -> io::Result<File> {
    let error = match open() {
        Err(error) if error.kind() == io::ErrorKind::NotFound => error,
        result => return result,
    };
    let Some(parent) = Path::new(path).parent().filter(|p| !p.as_os_str().is_empty()) else {
        return Err(error);
    };
    if parent.components().any(|part| part == Component::ParentDir) {
        return Err(error);
    }

    // Resolve the closest existing ancestor to keep automatic creation inside the working directory.
    let working_dir = std::env::current_dir()?.canonicalize()?;
    let parent = working_dir.join(parent);
    match parent.canonicalize() {
        Ok(_) => return Err(error),
        Err(err) if err.kind() == io::ErrorKind::NotFound => (),
        Err(err) => return Err(err),
    }
    for ancestor in parent.ancestors().skip(1) {
        match ancestor.canonicalize() {
            Ok(resolved) if resolved.starts_with(&working_dir) => {
                fs::create_dir_all(&parent)?;
                return open();
            },
            Ok(_) => return Err(error),
            Err(err) if err.kind() == io::ErrorKind::NotFound => (),
            Err(err) => return Err(err),
        }
    }
    Err(error)
}

impl TextHandle {
    pub fn open(path: &str, mode: AccessMode) -> io::Result<Self> {
        #[rustfmt::skip]
        let (read, write, append) = match mode {
            AccessMode::Read    => (true,  false, false),
            AccessMode::Write   => (false, true,  false),
            AccessMode::Special => (false, true,  true ),
        };

        let mut options = OpenOptions::new();
        options.create(!read).read(read).write(write).append(append).truncate(write && !append);
        let open = || options.open(path);
        let file = if write { open_for_write(path, open)? } else { open()? };

        Ok(match mode {
            AccessMode::Read => TextHandle::Read(BufReader::new(file)),
            AccessMode::Write | AccessMode::Special => TextHandle::Write(BufWriter::new(file)),
        })
    }

    fn get_reader(&mut self) -> Result<&mut BufReader<File>> {
        match self {
            Self::Read(f) => Ok(f),
            _ => Err(Error::CantRead),
        }
    }

    fn get_writer(&mut self) -> Result<&mut BufWriter<File>> {
        match self {
            Self::Write(f) => Ok(f),
            _ => Err(Error::CantWrite),
        }
    }

    pub fn read_real(&mut self) -> Result<f64> {
        Ok(read_real(self.get_reader()?)?)
    }

    pub fn read_string(&mut self) -> Result<Vec<u8>> {
        let mut f = self.get_reader()?;
        let mut bytes = read_until(&mut f, |c| c == 0x0a)?;
        if bytes.last() == Some(&0x0a) {
            // LF
            bytes.pop();
            f.seek(SeekFrom::Current(-1))?;
            if bytes.last() == Some(&0x0d) {
                // CR
                bytes.pop();
                f.seek(SeekFrom::Current(-1))?;
            }
        }
        Ok(bytes)
    }

    pub fn write_real(&mut self, real: f64) -> Result<()> {
        let text = if real.fract() == 0.0 { format!(" {:.0}", real) } else { format!(" {:.6}", real) };
        self.get_writer()?.write_all(text.as_bytes())?;
        Ok(())
    }

    pub fn write_string(&mut self, text: &[u8]) -> Result<()> {
        self.get_writer()?.write_all(text)?;
        Ok(())
    }

    pub fn write_newline(&mut self) -> Result<()> {
        self.get_writer()?.write_all(b"\r\n")?;
        Ok(())
    }

    pub fn skip_line(&mut self) -> Result<()> {
        Ok(skip_line(&mut self.get_reader()?)?)
    }

    pub fn is_eof(&mut self) -> Result<bool> {
        let f = self.get_reader()?;
        let mut buf: [u8; 1] = [0];
        let last_pos = f.stream_position()?;
        let bytes_read = f.read(&mut buf)?;
        f.seek(SeekFrom::Start(last_pos))?;
        Ok(bytes_read == 0)
    }

    pub fn is_eoln(&mut self) -> Result<bool> {
        let f = self.get_reader()?;
        let mut buf: [u8; 2] = [0, 0];
        let last_pos = f.stream_position()?;
        let bytes_read = f.read(&mut buf)?;
        f.seek(SeekFrom::Start(last_pos))?;
        Ok(bytes_read == 0 || (buf[0] == 0x0d && buf[1] == 0x0a))
    }

    pub fn flush(&mut self) -> Result<()> {
        match self {
            Self::Read(_) => Ok(()),
            Self::Write(f) => f.flush().map_err(|e| e.into()),
        }
    }
}

impl BinaryHandle {
    pub fn open(path: &str, mode: AccessMode) -> io::Result<Self> {
        let open = || Self::_open(path, mode);
        let file = if matches!(mode, AccessMode::Read) { open()? } else { open_for_write(path, open)? };
        match mode {
            AccessMode::Read => Ok(Self::Read(BufReader::new(file))),
            AccessMode::Write => Ok(Self::Write(BufWriter::new(file))),
            AccessMode::Special => Ok(Self::ReadWrite(file)),
        }
    }

    // Binary files are always created by GM if they doesn't exist, but in such
    // cases it opens them in read-write mode rather than specified, so both the
    // file_bin_read_byte() and file_bin_write_byte() works. However, we can't
    // simply specify the .create(true) because it's explicitly disallowed in the
    // code of std::fs for read-only mode. We also don't use Path::is_file()
    // because it may theoretically fail if someone will create a file with the
    // same name between testing and opening, and also would require an additional
    // function call every time. Instead, when a read-only or write-only mode was
    // requested for a file, we try first to create it and fail if it's exists.
    fn _open(path: &str, mode: AccessMode) -> io::Result<File> {
        let mut opts = OpenOptions::new();

        #[rustfmt::skip]
        let (read, write) = match mode {
            AccessMode::Read    => (true,  false),
            AccessMode::Write   => (false, true ),
            AccessMode::Special => (true,  true ),
        };

        if !(read && write) {
            // We don't return on other errors (that is, not AlreadyExists) here
            // because the second call to .open() may give us a more exact one.
            if let r @ Ok(_) = opts.create_new(true).read(true).write(true).open(path) {
                return r
            };

            opts.create_new(false);
        };

        // Note that .create() is necessary here not only for read-write case but
        // also to behave correctly if file was erased between .open() calls. Same
        // is also the reason why this opening attempt is secondary, not primary.
        opts.create(write) // not .create(true), read the initial comment why!
            .read(read)
            .write(write)
            .open(path)
    }

    fn get_reader(&mut self) -> Result<&mut dyn Read> {
        match self {
            Self::Read(f) => Ok(f),
            Self::Write(_) => Err(Error::CantRead),
            Self::ReadWrite(f) => Ok(f),
        }
    }

    fn get_writer(&mut self) -> Result<&mut dyn Write> {
        match self {
            Self::Read(_) => Err(Error::CantWrite),
            Self::Write(f) => Ok(f),
            Self::ReadWrite(f) => Ok(f),
        }
    }

    fn get_seeker(&mut self) -> &mut dyn Seek {
        match self {
            Self::Read(f) => f,
            Self::Write(f) => f,
            Self::ReadWrite(f) => f,
        }
    }

    pub fn clear(&mut self) -> Result<()> {
        let f = match self {
            Self::Read(_) => return Err(Error::CantWrite),
            Self::Write(f) => f.get_mut(),
            Self::ReadWrite(f) => f,
        };
        f.seek(SeekFrom::Start(0))?;
        f.set_len(0)?;
        Ok(())
    }

    pub fn read_byte(&mut self) -> Result<u8> {
        let mut buf = [0];
        let reader = self.get_reader()?;
        loop {
            match reader.read(&mut buf) {
                Ok(0) => return Ok(0),
                Ok(_) => return Ok(buf[0]),
                Err(err) if err.kind() == io::ErrorKind::UnexpectedEof => return Ok(0),
                Err(err) if err.kind() == io::ErrorKind::Interrupted => continue,
                Err(err) => return Err(err.into()),
            }
        }
    }

    pub fn write_byte(&mut self, byte: u8) -> Result<()> {
        self.get_writer()?.write_all(&[byte])?;
        Ok(())
    }

    pub fn tell(&mut self) -> Result<u64> {
        Ok(self.get_seeker().stream_position()?)
    }

    pub fn seek(&mut self, pos: i32) -> Result<()> {
        self.get_seeker().seek(SeekFrom::Start(pos as u64))?;
        Ok(())
    }

    pub fn size(&mut self) -> Result<u64> {
        // TODO seek_stream_len feature
        let seeker = self.get_seeker();
        let pos = seeker.stream_position()?;
        seeker.seek(SeekFrom::End(0))?;
        let size = seeker.stream_position()?;
        seeker.seek(SeekFrom::Start(pos))?;
        Ok(size)
    }

    pub fn flush(&mut self) -> Result<()> {
        match self {
            Self::Read(_) => Ok(()),
            Self::Write(f) => f.flush(),
            Self::ReadWrite(f) => f.flush(),
        }
        .map_err(|e| e.into())
    }
}

pub fn read_real(mut f: impl Read + Seek) -> io::Result<f64> {
    // Read digits and at most one period or comma, plus one extra character
    let mut period_seen = false;
    let mut nonspace_seen = false;
    let mut bytes = read_until(&mut f, |b| {
        // If you read spaces or dashes at the start, skip them
        if b == 0x20 || b == 0x2d {
            return nonspace_seen
        }
        nonspace_seen = true;
        // Comma or period
        if b == 0x2e || b == 0x2c {
            if period_seen {
                true
            } else {
                period_seen = true;
                false
            }
        } else {
            b < 0x30 || b > 0x39
        }
    })?;
    // read_until leaves a trailing character, so remove that
    if let Some(&b) = bytes.last() {
        if b < 0x30 || b > 0x39 {
            // Remove the trailing character and step back if it's a CR
            if bytes.pop().unwrap() == 0x0d {
                f.seek(SeekFrom::Current(-1))?;
            }
        }
    }
    // Having done that, there may still be a trailing dot, so remove that
    if let Some(&b) = bytes.last() {
        if b == 0x2e || b == 0x2c {
            bytes.pop();
        }
    }
    // These bytes are guaranteed to be UTF-8 so no worries here
    let mut text = String::from_utf8_lossy(bytes.as_slice()).replace(",", ".");
    // Remove spaces and all dashes but one
    let mut minus_seen = false;
    text.retain(|c| {
        if c == '-' {
            if minus_seen {
                return false
            }
            minus_seen = true;
        }
        c != ' '
    });
    text.parse().or(Ok(0.0))
}

pub fn skip_line(f: impl Read) -> io::Result<()> {
    skip_until(f, |c| c == 0x0a)?;
    Ok(())
}

pub fn file_exists(path: &str) -> bool {
    Path::new(path).is_file()
}

pub fn rename(from: &str, to: &str) -> Result<()> {
    #[cfg(windows)]
    {
        #[link(name = "kernel32")]
        extern "system" {
            fn MoveFileW(from: *const u16, to: *const u16) -> i32;
        }
        if from.contains('\0') || to.contains('\0') {
            return Err(io::Error::new(io::ErrorKind::InvalidInput, "path contains NUL").into());
        }
        let from: Vec<_> = from.encode_utf16().chain([0]).collect();
        let to: Vec<_> = to.encode_utf16().chain([0]).collect();
        if unsafe { MoveFileW(from.as_ptr(), to.as_ptr()) } == 0 {
            return Err(io::Error::last_os_error().into());
        }
    }
    #[cfg(not(windows))]
    {
        match std::fs::symlink_metadata(to) {
            Ok(_) => return Err(io::Error::new(io::ErrorKind::AlreadyExists, to).into()),
            Err(error) if error.kind() == io::ErrorKind::NotFound => (),
            Err(error) => return Err(error.into()),
        }
        std::fs::rename(from, to)?;
    }
    Ok(())
}

#[cfg(windows)]
pub fn has_attributes(path: &str, attributes: u32) -> bool {
    use std::os::windows::fs::MetadataExt;
    std::fs::metadata(path).is_ok_and(|meta| meta.file_attributes() & attributes == attributes)
}

pub fn write_ini_if_dirty(ini: &ini::Ini, path: &str, dirty: bool) -> io::Result<()> {
    if dirty {
        ini.write_to_file(path)?;
    }
    Ok(())
}

pub fn copy(from: &str, to: &str) -> Result<()> {
    std::fs::copy(from, to)?;
    Ok(())
}

pub fn dir_exists(path: &str) -> bool {
    Path::new(path).is_dir()
}

pub fn dir_create(path: &str) -> Result<()> {
    std::fs::create_dir_all(path)?;
    Ok(())
}

pub fn delete(path: &str) -> Result<()> {
    if Path::new(path).exists() {
        std::fs::remove_file(path)?;
    }
    Ok(())
}

pub fn load_image(path: &str) -> Result<RgbaImage> {
    Ok(image::open(path)?.into_rgba8())
}

pub fn load_animation(path: &str, imgnumb: usize) -> Result<Vec<RgbaImage>> {
    if ImageFormat::from_path(path)? == ImageFormat::Gif {
        let frames = GifDecoder::new(BufReader::new(File::open(path)?))?
            .into_frames()
            .map(|r| r.map(|f| f.into_buffer()).map_err(Error::from))
            .collect::<Result<Vec<_>>>()?;
        if frames.is_empty() {
            return Err(io::Error::new(io::ErrorKind::InvalidData, "animation has no frames").into());
        }
        Ok(frames)
    } else {
        let image = load_image(path)?;
        if imgnumb == 0 || imgnumb > image.width() as usize || image.height() == 0 {
            return Err(io::Error::new(io::ErrorKind::InvalidData, "invalid frame count for sprite strip").into());
        }
        let sprite_width = image.width() as usize / imgnumb;
        let sprite_height = image.height() as usize;
        // get pixel data for each frame
        if imgnumb > 1 {
            let mut images = Vec::with_capacity(imgnumb);
            for i in 0..imgnumb {
                let mut pixels = Vec::with_capacity(sprite_width * sprite_height * 4);
                for row in image.rows() {
                    for p in row.skip(i * sprite_width).take(sprite_width) {
                        pixels.extend_from_slice(p.channels());
                    }
                }
                images.push(RgbaImage::from_vec(sprite_width as _, sprite_height as _, pixels).unwrap());
            }
            Ok(images)
        } else {
            Ok(vec![image])
        }
    }
}

pub fn save_image<P: AsRef<Path>>(path: P, image: RgbaImage) -> Result<()> {
    // save to png if the filename is .png otherwise bmp regardless of filename
    if path.as_ref().extension().and_then(|s| s.to_str()).map(|s| s.eq_ignore_ascii_case("png")).unwrap_or(false) {
        image.save_with_format(path, ImageFormat::Png)?;
    } else {
        image.save_with_format(path, ImageFormat::Bmp)?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn binary_read_byte_returns_zero_at_eof() {
        let path = format!("iw-bin-read-test-{}", std::process::id());
        let mut file = BinaryHandle::open(&path, AccessMode::Special).unwrap();
        assert_eq!(file.read_byte().unwrap(), 0);
        file.write_byte(42).unwrap();
        file.seek(0).unwrap();
        assert_eq!(file.read_byte().unwrap(), 42);
        assert_eq!(file.read_byte().unwrap(), 0);
        assert_eq!(file.tell().unwrap(), 1);
        drop(file);

        let mut file = BinaryHandle::open(&path, AccessMode::Write).unwrap();
        assert!(matches!(file.read_byte(), Err(Error::CantRead)));
        drop(file);
        fs::remove_file(&path).unwrap();
    }

    #[test]
    fn binary_writes_create_missing_parents_and_new_files() {
        let base = format!("iw-bin-open-test-{}", std::process::id());
        let relative = format!(r"{}\nested\write\slot", base);
        let relative = to_path(&relative);
        let mut write = BinaryHandle::open(&relative, AccessMode::Write).unwrap();
        write.write_byte(41).unwrap();
        drop(write);
        assert_eq!(fs::read(relative.as_ref()).unwrap(), [41]);

        let absolute = std::env::current_dir().unwrap().join(&base).join("nested").join("read-write").join("slot");
        let mut read_write = BinaryHandle::open(absolute.to_str().unwrap(), AccessMode::Special).unwrap();
        read_write.write_byte(42).unwrap();
        read_write.seek(0).unwrap();
        assert_eq!(read_write.read_byte().unwrap(), 42);
        drop(read_write);
        fs::remove_file(&*relative).unwrap();
        fs::remove_file(&absolute).unwrap();
        fs::remove_dir(absolute.parent().unwrap()).unwrap();
        fs::remove_dir(Path::new(relative.as_ref()).parent().unwrap()).unwrap();
        fs::remove_dir(Path::new(&base).join("nested")).unwrap();
        fs::remove_dir(base).unwrap();
    }

    #[test]
    fn text_write_and_append_create_missing_parents() {
        let base = format!("iw-text-open-test-{}", std::process::id());
        let write_path = format!("{}/write/slot", base);
        let append_path = format!("{}/append/slot", base);
        let mut write = TextHandle::open(&write_path, AccessMode::Write).unwrap();
        write.write_string(b"write").unwrap();
        write.flush().unwrap();
        drop(write);
        let mut append = TextHandle::open(&append_path, AccessMode::Special).unwrap();
        append.write_string(b"append").unwrap();
        append.flush().unwrap();
        drop(append);
        let mut append = TextHandle::open(&append_path, AccessMode::Special).unwrap();
        append.write_string(b"!").unwrap();
        append.flush().unwrap();
        drop(append);
        assert_eq!(fs::read(&write_path).unwrap(), b"write");
        assert_eq!(fs::read(&append_path).unwrap(), b"append!");
        for path in [&write_path, &append_path] {
            fs::remove_file(path).unwrap();
            fs::remove_dir(Path::new(path).parent().unwrap()).unwrap();
        }
        fs::remove_dir(base).unwrap();
    }

    #[test]
    fn reads_and_paths_outside_working_directory_leave_missing_parents_absent() {
        let name = format!("iw-missing-parent-test-{}", std::process::id());
        let relative = format!("{}/nested/slot", name);
        assert_eq!(BinaryHandle::open(&relative, AccessMode::Read).unwrap_err().kind(), io::ErrorKind::NotFound);
        assert_eq!(TextHandle::open(&relative, AccessMode::Read).unwrap_err().kind(), io::ErrorKind::NotFound);
        assert!(!Path::new(&name).exists());

        let working_dir = std::env::current_dir().unwrap();
        let outside = working_dir.parent().unwrap().join(&name);
        let slot = outside.join("nested").join("slot");
        assert_eq!(BinaryHandle::open(slot.to_str().unwrap(), AccessMode::Write).unwrap_err().kind(),
                   io::ErrorKind::NotFound);
        assert_eq!(TextHandle::open(&format!("../{}/nested/slot", name), AccessMode::Special).unwrap_err().kind(),
                   io::ErrorKind::NotFound);
        assert!(!outside.exists());
    }

    #[test]
    fn ini_reads_leave_the_original_file_intact_and_writes_flush() {
        let path = std::env::temp_dir().join(format!("iw-ini-{}.ini", std::process::id()));
        let original = b"; keep the original comment\n[game]\nscore=1\n";
        std::fs::write(&path, original).unwrap();
        let modified = std::fs::metadata(&path).unwrap().modified().unwrap();
        let mut ini = ini::Ini::load_from_file(&path).unwrap();
        let name = path.to_str().unwrap();
        write_ini_if_dirty(&ini, name, false).unwrap();
        assert_eq!(std::fs::read(&path).unwrap(), original);
        assert_eq!(std::fs::metadata(&path).unwrap().modified().unwrap(), modified);
        ini.with_section(Some("game")).set("score", "2");
        write_ini_if_dirty(&ini, name, true).unwrap();
        let saved = ini::Ini::load_from_file(&path).unwrap();
        std::fs::remove_file(path).unwrap();
        assert_eq!(saved.get_from(Some("game"), "score"), Some("2"));
    }

    #[test]
    fn rename_reports_an_existing_destination_without_overwriting() {
        let base = std::env::temp_dir().join(format!("iw-rename-{}", std::process::id()));
        std::fs::create_dir(&base).unwrap();
        let from = base.join("from");
        let to = base.join("to");
        std::fs::write(&from, b"first").unwrap();
        std::fs::write(&to, b"second").unwrap();
        let error = rename(from.to_str().unwrap(), to.to_str().unwrap()).unwrap_err();
        assert!(matches!(error, Error::IOError(error) if error.kind() == io::ErrorKind::AlreadyExists));
        assert_eq!(std::fs::read(&from).unwrap(), b"first");
        assert_eq!(std::fs::read(&to).unwrap(), b"second");
        std::fs::remove_file(&to).unwrap();
        rename(from.to_str().unwrap(), to.to_str().unwrap()).unwrap();
        assert_eq!(std::fs::read(&to).unwrap(), b"first");
        std::fs::remove_file(to).unwrap();
        std::fs::remove_dir(base).unwrap();
    }

    #[cfg(windows)]
    #[test]
    fn windows_attributes_require_every_requested_bit() {
        let path = std::env::temp_dir().join(format!("iw-attrs-{}", std::process::id()));
        std::fs::create_dir(&path).unwrap();
        let name = path.to_str().unwrap();
        assert!(has_attributes(name, 0x10));
        assert!(!has_attributes(name, 0x10 | 0x04));
        std::fs::remove_dir(path).unwrap();
    }
}
