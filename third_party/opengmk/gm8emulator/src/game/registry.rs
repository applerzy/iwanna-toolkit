use std::{collections::BTreeMap, fs, io, path::{Path, PathBuf}};

#[derive(Debug, PartialEq)]
pub enum Entry {
    Real(f64),
    String(String),
    Other,
}

pub struct Registry {
    root: u8,
    file: Option<PathBuf>,
}

impl Registry {
    pub fn new(file: Option<PathBuf>) -> Self {
        Self { root: 0, file }
    }

    pub fn set_root(&mut self, root: i32) -> bool {
        if (0..4).contains(&root) {
            self.root = root as u8;
            true
        } else {
            false
        }
    }

    pub fn is_isolated(&self) -> bool {
        self.file.is_some()
    }

    pub fn read(&self, key: &str, name: &str) -> Option<Entry> {
        let key = key.trim_start_matches('\\');
        match &self.file {
            Some(path) => Self::read_file(path).ok()?.remove(&self.file_key(key, name)),
            #[cfg(windows)]
            None => windows::read(self.root, key, name),
            #[cfg(not(windows))]
            None => None,
        }
    }

    pub fn write(&self, key: &str, name: &str, value: Entry) -> bool {
        let key = key.trim_start_matches('\\');
        match &self.file {
            Some(path) => self.write_file(path, key, name, value).is_ok(),
            #[cfg(windows)]
            None => windows::write(self.root, key, name, value),
            #[cfg(not(windows))]
            None => false,
        }
    }

    fn file_key(&self, key: &str, name: &str) -> (u8, String, String) {
        (self.root, key.to_lowercase(), name.to_lowercase())
    }

    // TSV: root, hex UTF-8 subkey, hex UTF-8 value name, r/s, decimal real or hex UTF-8 string.
    fn read_file(path: &Path) -> io::Result<BTreeMap<(u8, String, String), Entry>> {
        let contents = match fs::read_to_string(path) {
            Ok(contents) => contents,
            Err(error) if error.kind() == io::ErrorKind::NotFound => return Ok(BTreeMap::new()),
            Err(error) => return Err(error),
        };
        let decode = |value| String::from_utf8(hex::decode(value).ok()?).ok();
        contents.lines().filter(|line| !line.is_empty()).map(|line| {
            let row = || {
                let fields: Vec<_> = line.split('\t').collect();
                let [root, key, name, kind, value] = fields.as_slice() else { return None };
                let root: u8 = root.parse().ok().filter(|root| *root < 4)?;
                let value = match *kind {
                    "r" => Entry::Real(value.parse().ok()?),
                    "s" => Entry::String(decode(*value)?),
                    _ => return None,
                };
                Some(((root, decode(*key)?.to_lowercase(), decode(*name)?.to_lowercase()), value))
            };
            row().ok_or_else(|| io::Error::new(io::ErrorKind::InvalidData, "invalid registry file row"))
        }).collect()
    }

    fn write_file(&self, path: &Path, key: &str, name: &str, value: Entry) -> io::Result<()> {
        use std::io::Write;

        let mut entries = Self::read_file(path)?;
        entries.insert(self.file_key(key, name), value);
        let mut temp_name = path.as_os_str().to_owned();
        temp_name.push(format!(".{}.tmp", std::process::id()));
        let temp = PathBuf::from(temp_name);
        let mut file = fs::OpenOptions::new().write(true).create_new(true).open(&temp)?;
        let result = (|| {
            for ((root, key, name), value) in entries {
                let value = match value {
                    Entry::Real(number) => format!("r\t{number}"),
                    Entry::String(string) => format!("s\t{}", hex::encode(string)),
                    Entry::Other => continue,
                };
                writeln!(file, "{root}\t{}\t{}\t{value}", hex::encode(key), hex::encode(name))?;
            }
            drop(file);
            fs::rename(&temp, path)
        })();
        if result.is_err() {
            let _ = fs::remove_file(&temp);
        }
        result
    }
}

#[cfg(windows)]
mod windows {
    use super::Entry;
    use std::ptr::{null, null_mut};

    type HKey = *mut std::ffi::c_void;
    const ROOTS: [u32; 4] = [0x8000_0001, 0x8000_0002, 0x8000_0000, 0x8000_0003];
    // The original GM8 runner was a 32-bit application.
    const VIEW_32: u32 = 0x0200;
    const REG_SZ: u32 = 1;
    const REG_EXPAND_SZ: u32 = 2;
    const REG_BINARY: u32 = 3;
    const REG_DWORD: u32 = 4;
    const REG_QWORD: u32 = 11;

    #[link(name = "advapi32")]
    extern "system" {
        fn RegOpenKeyExW(key: HKey, subkey: *const u16, options: u32, access: u32, output: *mut HKey) -> i32;
        fn RegCreateKeyExW(key: HKey, subkey: *const u16, reserved: u32, class: *const u16, options: u32,
                          access: u32, security: *const std::ffi::c_void, output: *mut HKey, disposition: *mut u32) -> i32;
        fn RegQueryValueExW(key: HKey, name: *const u16, reserved: *mut u32, kind: *mut u32,
                           data: *mut u8, size: *mut u32) -> i32;
        fn RegSetValueExW(key: HKey, name: *const u16, reserved: u32, kind: u32, data: *const u8, size: u32) -> i32;
        fn RegCloseKey(key: HKey) -> i32;
    }

    struct Key(HKey);

    impl Drop for Key {
        fn drop(&mut self) {
            unsafe { RegCloseKey(self.0) };
        }
    }

    fn open(root: u8, key: &str, write: bool) -> Option<Key> {
        let root = ROOTS[usize::from(root)] as i32 as isize as HKey;
        let key = wide(key)?;
        let mut handle = null_mut();
        let status = unsafe {
            if write {
                RegCreateKeyExW(root, key.as_ptr(), 0, null(), 0, VIEW_32 | 2, null(), &mut handle, null_mut())
            } else {
                RegOpenKeyExW(root, key.as_ptr(), 0, VIEW_32 | 1, &mut handle)
            }
        };
        (status == 0).then(|| Key(handle))
    }

    fn wide(value: &str) -> Option<Vec<u16>> {
        (!value.contains('\0')).then(|| value.encode_utf16().chain([0]).collect())
    }

    pub fn read(root: u8, key: &str, name: &str) -> Option<Entry> {
        let name = wide(name)?;
        let key = open(root, key, false)?;
        let mut kind = 0;
        let mut size = 0;
        let query = |kind, data, size| unsafe {
            RegQueryValueExW(key.0, name.as_ptr(), null_mut(), kind, data, size)
        };
        if query(&mut kind, null_mut(), &mut size) != 0 {
            return None;
        }
        if !matches!(kind, REG_SZ | REG_EXPAND_SZ | REG_BINARY | REG_DWORD | REG_QWORD) {
            return Some(Entry::Other);
        }
        let mut data = vec![0; size as usize];
        if query(&mut kind, data.as_mut_ptr(), &mut size) != 0 {
            return None;
        }
        data.truncate(size as usize);
        Some(match kind {
            REG_SZ | REG_EXPAND_SZ => {
                let chars: Vec<_> = data.chunks_exact(2).map(|pair| u16::from_le_bytes([pair[0], pair[1]]))
                    .take_while(|ch| *ch != 0).collect();
                Entry::String(String::from_utf16_lossy(&chars))
            },
            REG_BINARY if data.len() == 8 => Entry::Real(f64::from_le_bytes(data.try_into().ok()?)),
            REG_DWORD if data.len() == 4 => Entry::Real(u32::from_le_bytes(data.try_into().ok()?) as f64),
            REG_QWORD if data.len() == 8 => Entry::Real(u64::from_le_bytes(data.try_into().ok()?) as f64),
            _ => Entry::Other,
        })
    }

    pub fn write(root: u8, key: &str, name: &str, value: Entry) -> bool {
        let Some(name) = wide(name) else { return false };
        let (kind, data) = match value {
            Entry::Real(number) => {
                // Match original GM8 registry_write_real(_ext), which stores 32-bit REG_DWORD values.
                let dword = if number.is_finite() { number.round() as i64 as u32 } else { 0 };
                (REG_DWORD, dword.to_le_bytes().to_vec())
            },
            Entry::String(string) => {
                let Some(chars) = wide(&string) else { return false };
                (REG_SZ, chars.into_iter().flat_map(u16::to_le_bytes).collect())
            },
            Entry::Other => return false,
        };
        let Some(key) = open(root, key, true) else { return false };
        unsafe { RegSetValueExW(key.0, name.as_ptr(), 0, kind, data.as_ptr(), data.len() as u32) == 0 }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn isolated_registry_round_trip() {
        let path = std::env::temp_dir().join(format!("opengmk-registry-{}.tsv", std::process::id()));
        let mut registry = Registry::new(Some(path.clone()));
        assert!(registry.read("key", "value").is_none());
        assert!(registry.write("\\Key", "Value", Entry::Real(-17.125)));
        assert!(registry.set_root(1));
        assert!(!registry.set_root(4));
        assert!(registry.read("key", "value").is_none());
        assert!(registry.write("key", "value", Entry::String("存档\t\n".into())));
        assert_eq!(registry.read("KEY", "VALUE"), Some(Entry::String("存档\t\n".into())));
        assert_eq!(Registry::new(Some(path.clone())).read("key", "value"), Some(Entry::Real(-17.125)));
        fs::remove_file(path).unwrap();
    }
}
