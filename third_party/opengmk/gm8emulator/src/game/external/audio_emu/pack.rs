use std::io;

pub(super) const TRAILER: &[u8; 12] = b"FMODSIMPLEPW";

pub(super) fn unpack(mut bytes: Vec<u8>, password: &[u8]) -> io::Result<Vec<u8>> {
    let trailer = TRAILER.len() + 40;
    let end = bytes.len().checked_sub(trailer + 1).ok_or_else(invalid_pack)?;
    let (digest, mask) = password_parts(password);
    if !bytes.ends_with(TRAILER) || bytes[end + 1..end + 41] != digest || bytes[end] ^ mask[end % 40] != 0xff {
        return Err(invalid_pack());
    }
    bytes.truncate(end);
    for (byte, key) in bytes.iter_mut().zip(mask.iter().cycle()) {
        *byte ^= key;
    }
    Ok(bytes)
}

pub(super) fn password_parts(password: &[u8]) -> ([u8; 40], [u8; 40]) {
    let digest = sha1_hex(password);
    let reverse: Vec<_> = password.iter().rev().copied().collect();
    let reversed_digest = sha1_hex(&reverse);
    (digest, std::array::from_fn(|i| digest[i] ^ reversed_digest[i]))
}

fn invalid_pack() -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, "invalid GMFMODSimple audio wrapper or password")
}

// The legacy file wrapper uses uppercase SHA-1 digests as byte masks.
fn sha1_hex(bytes: &[u8]) -> [u8; 40] {
    let mut padded = Vec::from(bytes);
    padded.push(0x80);
    padded.resize((padded.len() + 8).next_multiple_of(64) - 8, 0);
    padded.extend_from_slice(&(bytes.len() as u64 * 8).to_be_bytes());
    let mut digest = [0x67452301u32, 0xefcdab89, 0x98badcfe, 0x10325476, 0xc3d2e1f0];

    for block in padded.chunks_exact(64) {
        let mut words = [0u32; 80];
        for (word, input) in words.iter_mut().zip(block.chunks_exact(4)) {
            *word = u32::from_be_bytes(input.try_into().unwrap());
        }
        for i in 16..80 {
            words[i] = (words[i - 3] ^ words[i - 8] ^ words[i - 14] ^ words[i - 16]).rotate_left(1);
        }
        let [mut a, mut b, mut c, mut d, mut e] = digest;
        for (i, word) in words.into_iter().enumerate() {
            let (f, k) = match i {
                0..=19 => ((b & c) | (!b & d), 0x5a827999),
                20..=39 => (b ^ c ^ d, 0x6ed9eba1),
                40..=59 => ((b & c) | (b & d) | (c & d), 0x8f1bbcdc),
                _ => (b ^ c ^ d, 0xca62c1d6),
            };
            let next = a.rotate_left(5).wrapping_add(f).wrapping_add(e).wrapping_add(k).wrapping_add(word);
            [a, b, c, d, e] = [next, a, b.rotate_left(30), c, d];
        }
        for (sum, word) in digest.iter_mut().zip([a, b, c, d, e]) {
            *sum = sum.wrapping_add(word);
        }
    }

    let hex = b"0123456789ABCDEF";
    std::array::from_fn(|i| hex[(digest[i / 8] >> ((7 - i % 8) * 4) & 0xf) as usize])
}

#[cfg(test)]
mod tests {
    #[test]
    fn external_audio_password_digest() {
        assert_eq!(&super::sha1_hex(b"abc"), b"A9993E364706816ABA3E25717850C26C9CD0D89D");
        assert_eq!(
            &super::sha1_hex(b"abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq"),
            b"84983E441C3BD26EBAAE4AA1F95129E5E54670F1",
        );
    }
}
