use super::Args;
use crate::gml::Value;
use base64::{engine::general_purpose::STANDARD, Engine};
use byteorder::{ReadBytesExt, WriteBytesExt, LE};
use flate2::{
    write::{DeflateEncoder, ZlibEncoder},
    Compression, Decompress, FlushDecompress, Status,
};
use serde::{Deserialize, Serialize};
use std::{collections::BTreeMap, fs::{File, OpenOptions}, io::{self, Read, Seek, SeekFrom, Write}};

const MAX_SIZE: usize = 256 * 1024 * 1024;

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub(super) struct Bank {
    next_id: u32,
    buffers: BTreeMap<u32, Buffer>,
}

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
struct Buffer {
    data: Vec<u8>,
    pos: usize,
    size: usize,
    error: bool,
}

impl Bank {
    pub(super) fn call(&mut self, name: &str, args: Args<'_>) -> Option<Value> {
        let id = u32::try_from(args.index(0)).unwrap_or(0);
        let result = match name {
            "create" => self.create(args.index(0)).unwrap_or_else(|| (-1).into()),
            "exists" => self.buffers.contains_key(&id).into(),
            "destroy" => self.buffers.remove(&id).is_some().into(),
            "copy" | "copy_part" if args.len() <= if name == "copy" { 1 } else { 3 } => {
                self.duplicate(id, name, args).unwrap_or_else(|| (-1).into())
            },
            "write_buffer" | "write_buffer_part" | "copy" | "copy_part" | "rc4_crypt_buffer" => {
                let ok = self.transfer(id, name, args).is_some();
                if !ok {
                    if let Some(buffer) = self.buffers.get_mut(&id) {
                        buffer.error = true;
                    }
                }
                ok.into()
            },
            _ if Buffer::handles(name) => {
                if let Some(buffer) = self.buffers.get_mut(&id) {
                    match buffer.call(name, args) {
                        Some(result) => return Some(result),
                        None => buffer.error = true,
                    }
                } else if name == "get_error" || name == "at_end" {
                    return Some(true.into());
                }
                return Some(args.default());
            },
            _ => return None,
        };
        Some(result)
    }

    fn create(&mut self, size: usize) -> Option<Value> {
        if size > MAX_SIZE {
            return None;
        }
        self.insert(Buffer { size, ..Buffer::default() })
    }

    fn insert(&mut self, buffer: Buffer) -> Option<Value> {
        self.next_id = self.next_id.checked_add(1)?;
        self.buffers.insert(self.next_id, buffer);
        Some(self.next_id.into())
    }

    fn duplicate(&mut self, id: u32, name: &str, args: Args<'_>) -> Option<Value> {
        let buffer = self.buffers.get(&id)?;
        let (start, len) = if name == "copy" { (0, buffer.data.len()) } else { (args.index(1), args.index(2)) };
        let data = buffer.data.get(start..start.checked_add(len)?)?.to_vec();
        self.insert(Buffer { size: len, data, ..Buffer::default() })
    }

    fn transfer(&mut self, id: u32, name: &str, args: Args<'_>) -> Option<()> {
        let source = self.buffers.get(&u32::try_from(args.index(1)).ok()?)?;
        let (start, len) = if name.ends_with("_part") {
            (args.index(2), args.index(3))
        } else {
            (0, source.data.len())
        };
        let data = source.data.get(start..start.checked_add(len)?)?.to_vec();
        let dest = self.buffers.get_mut(&id)?;
        match name {
            "rc4_crypt_buffer" => rc4(&mut dest.data, &data),
            "copy" | "copy_part" => {
                dest.data = data;
                dest.size = dest.size.max(len);
                dest.pos = 0;
                Some(())
            },
            _ => dest.write(&data),
        }
    }
}

impl Buffer {
    fn handles(name: &str) -> bool {
        matches!(name, "clear" | "get_pos" | "set_pos" | "get_length" | "get_size" | "set_size" | "at_end"
            | "get_error" | "clear_error" | "peek" | "poke" | "read_string" | "write_string"
            | "read_hex" | "write_hex" | "read_data" | "write_data" | "to_string" | "read_from_file"
            | "read_from_file_part" | "write_to_file" | "append_to_file" | "write_to_temp_file" | "rc4_crypt"
            | "zlib_compress" | "zlib_uncompress" | "deflate" | "inflate" | "encode_base64" | "decode_base64"
            | "read_base64" | "write_base64" | "read_intv" | "read_uintv" | "write_intv" | "write_uintv")
            || number_type(name).is_some()
    }

    fn call(&mut self, name: &str, args: Args<'_>) -> Option<Value> {
        if let Some((write, kind)) = number_type(name) {
            return if write {
                self.write_number(kind, args.real(1))?;
                Some(true.into())
            } else {
                let mut bytes = self.read(kind.width())?;
                Some(kind.read(&mut bytes).ok()?.into())
            };
        }
        let index = args.index(1);
        match name {
            "clear" => {
                self.data.clear();
                self.pos = 0;
                self.error = false;
            },
            "get_pos" => return Some(self.pos.into()),
            "set_pos" => {
                if index > MAX_SIZE { return None; }
                self.pos = index;
            },
            "get_length" => return Some(self.data.len().into()),
            "get_size" => return Some(self.size.into()),
            "set_size" => {
                if index > MAX_SIZE { return None; }
                self.size = index;
                self.data.truncate(index);
                self.pos = self.pos.min(index);
            },
            "at_end" => return Some((self.pos >= self.data.len()).into()),
            "get_error" => return Some(self.error.into()),
            "clear_error" => self.error = false,
            "peek" => return Some((*self.data.get(index)?).into()),
            "poke" => self.write_at(index, &[args.real(2) as i64 as u8])?,
            "read_string" => {
                let count = self.remaining().iter().position(|&byte| byte == 0)?;
                let bytes = self.read(count + 1)?;
                return Some(bytes[..count].into());
            },
            "write_string" => {
                let data = args.bytes(1);
                let data = &data[..data.iter().position(|&byte| byte == 0).unwrap_or(data.len())];
                self.extend_to(self.pos.checked_add(data.len())?.checked_add(1)?)?;
                self.write(data)?;
                self.write(&[0])?;
            },
            "read_data" => {
                let bytes = self.read(index)?;
                return Some(if args.returns_string() { bytes.into() } else { bytes.len().into() });
            },
            "write_data" => {
                let bytes = args.bytes(1);
                self.write(if args.len() > 2 { bytes.get(..args.index(2))? } else { bytes })?;
            },
            "read_hex" => return Some(hex::encode(self.read(index)?).into()),
            "write_hex" => self.write(&hex::decode(args.bytes(1)).ok()?)?,
            "to_string" => {
                let bytes = &self.data;
                return Some(bytes[..bytes.iter().position(|&byte| byte == 0).unwrap_or(bytes.len())].into());
            },
            "read_from_file" | "read_from_file_part" => {
                let mut file = File::open(args.path()).ok()?;
                let data = if name.ends_with("_part") {
                    let len = args.index(3);
                    if len > MAX_SIZE { return None; }
                    file.seek(SeekFrom::Start(args.index(2) as u64)).ok()?;
                    read_bounded(file.take(len as u64)).ok()?
                } else {
                    read_bounded(file).ok()?
                };
                if name == "read_from_file" {
                    self.replace(data);
                } else {
                    self.write(&data)?;
                }
            },
            "write_to_file" | "append_to_file" => {
                let mut file = OpenOptions::new().create(true).write(true)
                    .append(name == "append_to_file").truncate(name == "write_to_file").open(args.path()).ok()?;
                file.write_all(&self.data).ok()?;
            },
            "write_to_temp_file" => {
                let dir = std::env::temp_dir();
                let mut nonce = [0; 8];
                getrandom::getrandom(&mut nonce).ok()?;
                let path = dir.join(format!("gm82-{}-{}.tmp", std::process::id(), hex::encode(nonce)));
                let mut file = OpenOptions::new().write(true).create_new(true).open(&path).ok()?;
                if file.write_all(&self.data).is_err() {
                    drop(file);
                    let _ = std::fs::remove_file(&path);
                    return None;
                }
                return Some(path.to_string_lossy().as_ref().into());
            },
            "rc4_crypt" => rc4(&mut self.data, args.bytes(1))?,
            "zlib_compress" | "deflate" => {
                let level = if args.len() > 1 { Compression::new((args.real(1) as u32).min(9)) } else { Compression::default() };
                let data = if name == "deflate" {
                    let mut writer = DeflateEncoder::new(Vec::new(), level);
                    writer.write_all(&self.data).ok()?;
                    writer.finish().ok()?
                } else {
                    let mut writer = ZlibEncoder::new(Vec::new(), level);
                    writer.write_all(&self.data).ok()?;
                    writer.finish().ok()?
                };
                if data.len() > MAX_SIZE { return None; }
                self.replace(data);
            },
            "zlib_uncompress" | "inflate" => {
                let data = decompress(&self.data, name == "zlib_uncompress")?;
                self.replace(data);
            },
            "encode_base64" => return Some(STANDARD.encode(&self.data).into()),
            "decode_base64" | "write_base64" => {
                if args.bytes(1).len() > MAX_SIZE.div_ceil(3) * 4 { return None; }
                let data = STANDARD.decode(args.bytes(1)).ok()?;
                if name == "decode_base64" {
                    if data.len() > MAX_SIZE { return None; }
                    self.replace(data);
                } else {
                    self.write(&data)?;
                }
            },
            "read_base64" => {
                let len = if args.len() > 1 { index } else { self.remaining().len() };
                return Some(STANDARD.encode(self.read(len)?).into());
            },
            "read_uintv" | "read_intv" => {
                let (value, length) = read_varint(self.remaining())?;
                self.pos += length;
                return Some(if name == "read_intv" {
                    (((value >> 1) as i64 ^ -((value & 1) as i64)) as f64).into()
                } else {
                    value.into()
                });
            },
            "write_uintv" | "write_intv" => {
                let signed = args.real(1) as i64;
                let mut value = if name == "write_intv" { ((signed << 1) ^ (signed >> 63)) as u64 } else { args.real(1) as u64 };
                let mut bytes = [0; 10];
                let mut length = 0;
                while value >= 0x80 {
                    bytes[length] = value as u8 | 0x80;
                    value >>= 7;
                    length += 1;
                }
                bytes[length] = value as u8;
                self.write(&bytes[..=length])?;
            },
            _ => return None,
        }
        Some(true.into())
    }

    fn remaining(&self) -> &[u8] {
        self.data.get(self.pos..).unwrap_or_default()
    }

    fn read(&mut self, len: usize) -> Option<&[u8]> {
        let end = self.pos.checked_add(len)?;
        let data = self.data.get(self.pos..end)?;
        self.pos = end;
        Some(data)
    }

    fn extend_to(&mut self, end: usize) -> Option<()> {
        if end > MAX_SIZE {
            return None;
        }
        if end > self.data.len() {
            self.data.try_reserve(end - self.data.len()).ok()?;
            self.data.resize(end, 0);
            self.size = self.size.max(end);
        }
        Some(())
    }

    fn write_at(&mut self, start: usize, data: &[u8]) -> Option<()> {
        let end = start.checked_add(data.len())?;
        self.extend_to(end)?;
        self.data[start..end].copy_from_slice(data);
        Some(())
    }

    fn write(&mut self, data: &[u8]) -> Option<()> {
        self.write_at(self.pos, data)?;
        self.pos += data.len();
        Some(())
    }

    fn replace(&mut self, data: Vec<u8>) {
        self.size = data.len();
        self.data = data;
        self.pos = 0;
    }

    fn write_number(&mut self, kind: Number, value: f64) -> Option<()> {
        let mut bytes = [0; 8];
        let width = kind.width();
        kind.write(&mut &mut bytes[..width], value).ok()?;
        self.write(&bytes[..width])
    }
}

fn read_bounded(reader: impl Read) -> io::Result<Vec<u8>> {
    let mut data = Vec::new();
    reader.take(MAX_SIZE as u64 + 1).read_to_end(&mut data)?;
    if data.len() > MAX_SIZE {
        return Err(io::Error::new(io::ErrorKind::InvalidData, "buffer exceeds maximum size"));
    }
    Ok(data)
}

fn decompress(input: &[u8], zlib: bool) -> Option<Vec<u8>> {
    let mut decoder = Decompress::new(zlib);
    let mut data = Vec::new();
    let mut chunk = [0; 8192];
    loop {
        let in_pos = decoder.total_in() as usize;
        let out_pos = data.len();
        let status = decoder.decompress(&input[in_pos..], &mut chunk, FlushDecompress::None).ok()?;
        let end = decoder.total_out() as usize;
        if end > MAX_SIZE {
            return None;
        }
        data.try_reserve(end - out_pos).ok()?;
        data.extend_from_slice(&chunk[..end - out_pos]);
        if status == Status::StreamEnd {
            return Some(data);
        }
        if decoder.total_in() as usize == in_pos && end == out_pos {
            return None;
        }
    }
}

fn read_varint(bytes: &[u8]) -> Option<(u64, usize)> {
    let mut value = 0;
    for (index, &byte) in bytes.iter().take(10).enumerate() {
        if index == 9 && byte > 1 {
            break;
        }
        value |= u64::from(byte & 0x7f) << (index * 7);
        if byte < 0x80 {
            return Some((value, index + 1));
        }
    }
    None
}

fn rc4(data: &mut [u8], key: &[u8]) -> Option<()> {
    if key.is_empty() {
        return None;
    }
    let mut state: [u8; 256] = std::array::from_fn(|i| i as u8);
    let mut j = 0u8;
    for i in 0..256 {
        j = j.wrapping_add(state[i]).wrapping_add(key[i % key.len()]);
        state.swap(i, j as usize);
    }
    let (mut i, mut j) = (0u8, 0u8);
    for byte in data {
        i = i.wrapping_add(1);
        j = j.wrapping_add(state[i as usize]);
        state.swap(i as usize, j as usize);
        *byte ^= state[state[i as usize].wrapping_add(state[j as usize]) as usize];
    }
    Some(())
}

#[derive(Clone, Copy)]
enum Number { I8, U8, I16, U16, I32, U32, I64, U64, F32, F64 }

fn number_type(name: &str) -> Option<(bool, Number)> {
    let (verb, suffix) = name.split_once('_')?;
    let write = match verb { "read" => false, "write" => true, _ => return None };
    let kind = match suffix {
        "int8" => Number::I8, "uint8" => Number::U8,
        "int16" => Number::I16, "uint16" => Number::U16,
        "int32" => Number::I32, "uint32" => Number::U32,
        "int64" => Number::I64, "uint64" => Number::U64,
        "float32" => Number::F32, "float64" => Number::F64,
        _ => return None,
    };
    Some((write, kind))
}

impl Number {
    fn width(self) -> usize {
        match self {
            Self::I8 | Self::U8 => 1,
            Self::I16 | Self::U16 => 2,
            Self::I32 | Self::U32 | Self::F32 => 4,
            Self::I64 | Self::U64 | Self::F64 => 8,
        }
    }

    fn read(self, bytes: &mut impl Read) -> io::Result<f64> {
        Ok(match self {
            Self::I8 => f64::from(bytes.read_i8()?),
            Self::U8 => f64::from(bytes.read_u8()?),
            Self::I16 => f64::from(bytes.read_i16::<LE>()?),
            Self::U16 => f64::from(bytes.read_u16::<LE>()?),
            Self::I32 => f64::from(bytes.read_i32::<LE>()?),
            Self::U32 => f64::from(bytes.read_u32::<LE>()?),
            Self::I64 => bytes.read_i64::<LE>()? as f64,
            Self::U64 => bytes.read_u64::<LE>()? as f64,
            Self::F32 => f64::from(bytes.read_f32::<LE>()?),
            Self::F64 => bytes.read_f64::<LE>()?,
        })
    }

    fn write(self, bytes: &mut impl Write, value: f64) -> io::Result<()> {
        match self {
            Self::I8 => bytes.write_i8(value as i64 as i8),
            Self::U8 => bytes.write_u8(value as i64 as u8),
            Self::I16 => bytes.write_i16::<LE>(value as i64 as i16),
            Self::U16 => bytes.write_u16::<LE>(value as i64 as u16),
            Self::I32 => bytes.write_i32::<LE>(value as i64 as i32),
            Self::U32 => bytes.write_u32::<LE>(value as i64 as u32),
            Self::I64 => bytes.write_i64::<LE>(value as i64),
            Self::U64 => bytes.write_u64::<LE>(value as u64),
            Self::F32 => bytes.write_f32::<LE>(value as f32),
            Self::F64 => bytes.write_f64::<LE>(value),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::game::external::dll::ValueType;

    fn call(bank: &mut Bank, name: &str, values: &[Value], return_type: ValueType) -> Value {
        bank.call(name, Args { values, return_type, path: "" }).unwrap()
    }

    #[test]
    fn buffer_handles_data_positions_and_error_serialize() {
        let mut bank = Bank::default();
        let real = ValueType::Real;
        let id = call(&mut bank, "create", &[128.into()], real);
        let transient = call(&mut bank, "create", &[], real);
        assert_eq!(call(&mut bank, "destroy", &[transient.clone()], real), true.into());
        assert_eq!(call(&mut bank, "write_int16", &[id.clone(), (-1234).into()], real), true.into());
        assert_eq!(call(&mut bank, "write_float64", &[id.clone(), 1.25.into()], real), true.into());
        assert_eq!(call(&mut bank, "write_data", &[id.clone(), [1, 0, 255].as_slice().into()], real), true.into());
        assert_eq!(call(&mut bank, "read_uint32", &[id.clone()], real), 0.into());

        let bytes = bincode::serialize(&bank).unwrap();
        let mut loaded: Bank = bincode::deserialize(&bytes).unwrap();
        assert_eq!(loaded, bank);
        assert_eq!(call(&mut loaded, "get_error", &[id.clone()], real), true.into());
        assert_eq!(call(&mut loaded, "get_pos", &[id.clone()], real), 13.into());
        assert_eq!(call(&mut loaded, "get_size", &[id.clone()], real), 128.into());
        assert_eq!(call(&mut loaded, "exists", &[transient], real), false.into());
        call(&mut loaded, "set_pos", &[id.clone(), 0.into()], real);
        assert_eq!(call(&mut loaded, "read_int16", &[id.clone()], real), (-1234).into());
        assert_eq!(call(&mut loaded, "read_float64", &[id.clone()], real), 1.25.into());
        assert_eq!(call(&mut loaded, "read_data", &[id, 3.into()], ValueType::Str), [1, 0, 255].as_slice().into());
        assert_eq!(call(&mut loaded, "create", &[], real), 3.into());
    }

    #[test]
    fn buffer_codecs_keep_the_bytes_and_reject_invalid_input() {
        let mut bank = Bank::default();
        let (real, string) = (ValueType::Real, ValueType::Str);
        let id = call(&mut bank, "create", &[], real);
        call(&mut bank, "write_data", &[id.clone(), "Plaintext".into()], real);
        assert_eq!(call(&mut bank, "encode_base64", &[id.clone()], string), "UGxhaW50ZXh0".into());
        call(&mut bank, "rc4_crypt", &[id.clone(), "Key".into()], real);
        call(&mut bank, "set_pos", &[id.clone(), 0.into()], real);
        assert_eq!(call(&mut bank, "read_hex", &[id.clone(), 9.into()], string), "bbf316e8d940af0ad3".into());
        call(&mut bank, "rc4_crypt", &[id.clone(), "Key".into()], real);
        for (compress, decompress) in [("zlib_compress", "zlib_uncompress"), ("deflate", "inflate")] {
            assert_eq!(call(&mut bank, compress, &[id.clone()], real), true.into());
            assert_eq!(call(&mut bank, decompress, &[id.clone()], real), true.into());
            assert_eq!(call(&mut bank, "read_data", &[id.clone(), 9.into()], string), "Plaintext".into());
        }
        assert_eq!(call(&mut bank, "zlib_uncompress", &[id.clone()], real), false.into());
        assert_eq!(call(&mut bank, "decode_base64", &[id.clone(), "$".into()], real), false.into());
        assert_eq!(call(&mut bank, "get_error", &[id.clone()], real), true.into());
        assert_eq!(call(&mut bank, "get_length", &[id], real), 9.into());
    }
}
