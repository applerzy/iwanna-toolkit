"""Runner signatures and reversible GameMaker executable data transforms."""

from dataclasses import dataclass
import struct
import zlib

from ..models import Cursor, FormatError, pack, u32


GM80_LOAD = bytes.fromhex("8b45f4e82abdfdff")
GM81_LOAD = bytes.fromhex("e880f2ddffc745f0")
GM81_MAGIC = 0xF7140067
MASK = 0xFFFFFFFF
WORD = struct.Struct("<I")

try:
    from . import _crypto
except ImportError:
    # Source-only installs without a C compiler retain the reference transforms.
    _crypto = None


@dataclass(frozen=True)
class Antidec:
    header: int
    xor: int
    add: int
    sub: int


@dataclass
class CryptoContext:
    engine: str
    runner: bytes
    header_offset: int
    length_offset: int
    encryption_offset: int
    asset_length: int
    swap_table: bytes
    xor_offset: int = 0
    seeds: tuple[int, int] = (0, 0)
    multipliers: tuple[int, ...] = (0x9069, 0x4650)
    antidec: Antidec | None = None
    upx: bool = False
    lazy: bool = False

    @property
    def protection(self):
        if self.antidec:
            return "antidec2"
        if self.lazy:
            return "gm81_lazy"
        return "gm81_xor" if self.xor_offset else None


def pe_sections(data):
    if not data.startswith(b"MZ") or len(data) < 64:
        return {}
    offset = u32(data, 60)
    if offset + 24 > len(data) or data[offset:offset + 4] != b"PE\0\0":
        return {}
    count, = struct.unpack_from("<H", data, offset + 6)
    optional_size, = struct.unpack_from("<H", data, offset + 20)
    pos = offset + 24 + optional_size
    if pos + 40 * count > len(data):
        raise FormatError("PE 节表长度无效")
    return {
        bytes(data[p:p + 8]).rstrip(b"\0"): struct.unpack_from("<4I", data, p + 8)
        for p in range(pos, pos + 40 * count, 40)
    }


def unpack_upx(data, offset, max_size, packed_size):
    """Decode the NRV bitstream used by the reference GM8 UPX runners."""
    cur = Cursor(data, offset + 13, offset + packed_size)
    out = bytearray(0x400)
    bits = 0

    def bit():
        nonlocal bits
        new_bits = (bits << 1) & MASK
        if new_bits:
            value = bits >> 31
            bits = new_bits
        else:
            word = cur.u()
            value = word >> 31
            bits = ((word << 1) & MASK) + 1
        return value

    distance = 1
    while True:
        if bit():
            if len(out) >= max_size:
                raise FormatError("UPX 输出超出节大小")
            out.append(cur.take(1)[0])
            continue
        code = 1
        while True:
            code = (code << 1) | bit()
            if bit():
                break
            code = ((code - 1) << 1) | bit()
            if code > 0x1000002:
                raise FormatError("无效的 UPX 回溯码")
        if code < 3:
            count_bit = bit()
        else:
            pair = (((code - 3) << 8) & MASK) | cur.take(1)[0]
            if pair == MASK:
                return out
            count_bit = (pair ^ MASK) & 1
            distance = (pair >> 1) + 1

        if count_bit:
            count = bit()
        elif bit():
            count = 2 + bit()
        else:
            count = 1
            while True:
                count = (count << 1) | bit()
                if bit():
                    break
                if count > max_size:
                    raise FormatError("无效的 UPX 复制长度")
            count += 2
        count += 2 + (distance > 1280)
        start = len(out) - distance
        if start < 0 or len(out) + count > max_size:
            raise FormatError("UPX 回溯范围无效")
        for index in range(start, start + count):
            out.append(out[index])


def antidec_metadata(data):
    if (len(data) >= 0x144AC4
            and data[0x32337:0x3233F] == bytes.fromhex("e2f7c7052e2f4300")):
        engine, key = "gm80", data[0x32336] * 0x01010101
        load, header, xor, add, sub = 0x322A9, 0x144AC0, 0x322D3, 0x322D8, 0x322E4
    elif (len(data) >= 0x1F0C57 and data[0x462CC:0x462CF] == b"\x80\x34\x08"
          and data[0x462D0:0x462D3] == b"\xe2\xfa\xe9"):
        engine, key = "gm81", data[0x462CF] * 0x01010101
        load, header, xor, add, sub = 0x46255, 0x1F0C53, 0x46283, 0x46274, 0x46293
    else:
        return None
    return engine, Antidec(
        (u32(data, load) ^ key) + u32(data, header),
        u32(data, xor) ^ key, u32(data, add) ^ key, u32(data, sub) ^ key,
    )


def bswap(value):
    return int.from_bytes(value.to_bytes(4, "little"), "big")


def antidec_transform(data, meta, inverse=False):
    if not 4 <= meta.header <= len(data) - 16:
        raise FormatError("antidec2 数据头偏移无效")
    if _crypto is not None:
        return _crypto.antidec_transform(data, meta.header, meta.xor, meta.add, meta.sub, inverse)
    xor, add = meta.xor, meta.add
    for pos in range(len(data) - 4, meta.header - 5, -4):
        value = WORD.unpack_from(data, pos)[0]
        if inverse:
            value = ((bswap(value) - add) & MASK) ^ xor
        else:
            value = bswap(((value ^ xor) + add) & MASK)
        WORD.pack_into(data, pos, value)
        xor = (xor - meta.sub) & MASK
        add = (bswap(add) + 1) & MASK


def gm80_header(data):
    if len(data) < 0x144AC4 or data[0xA49BE:0xA49C6] != GM80_LOAD:
        return None
    pos = u32(data, 0x144AC0)
    opcode = data[0xA49C6]
    if opcode == 0x3D and data[0xA49CB:0xA49D1] == b"\x0f\x85\x18\x01\0\0":
        magic = u32(data, 0xA49C7)
        while pos + 16 <= len(data) and u32(data, pos) != magic:
            pos += 10000
    elif opcode not in (0x3D, 0x90):
        return None
    if pos + 16 > len(data):
        return None
    if data[0xA49E2:0xA49EA] == bytes.fromhex("8bc6e807bdfdff3d"):
        if (data[0xA49EE:0xA49F4] == b"\x0f\x85\xf5\0\0\0"
                and u32(data, pos + 4) != u32(data, 0xA49EA)):
            return None
    return pos + 16


def find_gm81_magic(data, start, magic):
    a, b, c, d = pack(magic)
    # The first dword supplies bytes 1 and 3, the second supplies 0 and 2.
    pos = data.find(bytes((b,)), start + 1)
    while 0 < pos < len(data) - 6:
        if data[pos + 2] == d and data[pos + 3] == a and data[pos + 5] == c:
            return pos + 7
        pos = data.find(bytes((b,)), pos + 1)
    return None


def gm81_header(data, start=None):
    if start is not None:
        pos = find_gm81_magic(data, start, GM81_MAGIC)
        return (pos, False, False) if pos else None
    if data[0x226CF3:0x226CFB] == GM81_LOAD and len(data) >= 0x226D84:
        start = u32(data, 0x226CFB)
        check = 0x226CFF + 125
        pos = start + 8
        if data[check:check + 3] == b"\x81\x7d\xec" and data[check + 7] == 0x74:
            pos = find_gm81_magic(data, start, u32(data, check + 3))
        if pos:
            sudalv = data[0x10BB83:0x10BB8B] == bytes.fromhex("8b02c1e0108b1181")
            return pos, False, sudalv
    pos = scan_gm81_settings(data, 3800004)
    if pos is None:
        sections = pe_sections(data)
        overlay = max((offset + size for _, _, size, offset in sections.values() if size), default=0)
        if 0 < overlay < 3800004 and overlay < len(data):
            pos = scan_gm81_settings(data, overlay)
    return (pos, True, False) if pos is not None else None


def scan_gm81_settings(data, start):
    while (key_pos := find_gm81_magic(data, start, GM81_MAGIC)) is not None:
        if valid_gm81_settings_header(data, key_pos):
            return key_pos
        start = key_pos - 7
    return None


def valid_gm81_settings_header(data, key_pos):
    header = key_pos + 28
    # Three length fields, two garbage counts, the swap table, and the asset length.
    max_settings = len(data) - header - (3 * 4 + 2 * 4 + 256 + 4)
    if max_settings < 8:
        return False
    offset, seeds, multipliers = xor_parameters(data, key_pos, False)
    if offset >= len(data) - 5:
        return False
    # Decode only enough words to read the settings size and zlib signature.
    prefix = bytearray(data[key_pos:header + 16])
    if offset < header + 6:
        xor_transform(prefix, offset - key_pos, seeds, multipliers)
    size, cmf, flags = struct.unpack_from("<IBB", prefix, 28)
    return (8 <= size <= max_settings and cmf & 0x0f == 8 and cmf >> 4 <= 7
            and (cmf * 256 + flags) % 31 == 0)


def xor_parameters(data, pos, sudalv):
    key, seed1 = struct.unpack_from("<II", data, pos)
    seed2 = zlib.crc32(f"_MJD{key}#RWK".encode("utf-16le")) ^ MASK
    multipliers = (0x9069, 0x4650)
    if sudalv:
        pos_word = pos - 12
        values = []
        while pos_word >= 2:
            value, following = struct.unpack_from("<HH", data, pos_word)
            values.append(value)
            if value == following == 0:
                break
            pos_word -= 2
        else:
            raise FormatError("GM8.1 Sudalv 掩码表缺少结束标记")
        multipliers = tuple(values)
        if len(multipliers) % 2:
            multipliers *= 2
    return pos + 18 + (seed2 & 255), (seed1, seed2), multipliers


def xor_transform(data, offset, seeds, multipliers):
    if offset >= len(data):
        raise FormatError("GM8.1 XOR 偏移超出范围")
    if _crypto is not None:
        return _crypto.xor_transform(data, *seeds, multipliers, offset)
    seed1, seed2 = seeds
    count = len(multipliers)
    j = 0
    for pos in range(offset, len(data) - 5, 4):
        seed1 = (seed1 & 65535) * multipliers[j] + (seed1 >> 16)
        seed2 = (seed2 & 65535) * multipliers[j + 1] + (seed2 >> 16)
        j += 2
        if j == count:
            j = 0
        mask = ((seed1 & 65535) << 16) | (seed2 & 65535)
        WORD.pack_into(data, pos, WORD.unpack_from(data, pos)[0] ^ mask)


def swap_transform(data, pos, size, table, inverse=False):
    if _crypto is not None:
        return _crypto.swap_transform(data, pos, size, table, inverse)
    if inverse:
        for i in range(size):
            j = pos + max(0, i - table[i & 255])
            a = pos + i
            data[a], data[j] = data[j], data[a]
        for i in range(1, size):
            a = pos + i
            data[a] = table[(data[a] + data[a - 1] + i) & 255]
        return
    reverse = bytearray(256)
    for i, value in enumerate(table):
        reverse[value] = i
    for i in range(size - 1, 0, -1):
        a = pos + i
        data[a] = (reverse[data[a]] - data[a - 1] - i) & 255
    for i in range(size - 1, -1, -1):
        j = pos + max(0, i - table[i & 255])
        a = pos + i
        data[a], data[j] = data[j], data[a]


def antidec80_settings(data, start):
    # Some antidec2 runners place padding before the compressed settings.
    # Validate the size, stream and following Pascal DLL field together.
    name = data.find(b"\x09\0\0\0D3DX8.dll", start)
    if name != -1:
        for pos in range(start, name - 5):
            if data[pos + 4] != 0x78 or u32(data, pos) != name - pos - 4:
                continue
            stream = zlib.decompressobj()
            try:
                stream.decompress(data[pos + 4:name])
            except zlib.error:
                continue
            if stream.eof and not stream.unused_data:
                return pos
    raise FormatError("antidec2 解密后找不到 GM8.0 Settings 块")


def locate(data):
    sections = pe_sections(data)
    upx = b"UPX0" in sections and b"UPX1" in sections
    if upx:
        size, _, packed, pos = sections[b"UPX1"]
        if pos + packed > len(data):
            raise FormatError("UPX 节超出文件范围")
        runner = unpack_upx(data, pos, 0x1000 + sections[b"UPX0"][0] + size, packed)
        meta = antidec_metadata(runner)
        return (meta[0], meta[1], True) if meta else None
    meta = antidec_metadata(data)
    if meta:
        return meta[0], meta[1], False
    offset = gm80_header(data)
    if offset is not None:
        return "gm80", offset, False
    meta81 = gm81_header(data)
    if meta81:
        return "gm81", meta81, False
    return None


def decrypt(data, location=None):
    location = locate(data) if location is None else location
    if location is None:
        raise FormatError("未找到受支持的 GM8 数据")
    engine, header, upx = location
    raw = data
    buf = bytearray(data)
    antidec = None
    xor_offset = 0
    seeds = (0, 0)
    multipliers = (0x9069, 0x4650)
    lazy = False
    if isinstance(header, Antidec):
        antidec = header
        antidec_transform(buf, antidec)
        header = (antidec80_settings(buf, antidec.header + 16) if engine == "gm80"
                  else gm81_header(buf, antidec.header))
        if header is None:
            raise FormatError("解密后找不到 GM8.1 数据头")
    if engine == "gm81":
        key_pos, lazy, sudalv = header
        xor_offset, seeds, multipliers = xor_parameters(buf, key_pos, sudalv)
        xor_transform(buf, xor_offset, seeds, multipliers)
        header = key_pos + 28

    cur = Cursor(buf, header)
    cur.skip(cur.u())  # compressed settings
    cur.skip(cur.u())  # DirectX helper filename
    cur.skip(cur.u())  # compressed DirectX helper
    garbage1, garbage2 = cur.read("II")
    cur.skip(garbage1 * 4)
    table = cur.take(256)
    if len(set(table)) != 256:
        raise FormatError("GM8 字节交换表无效")
    cur.skip(garbage2 * 4)
    length_offset = cur.pos
    size = cur.u()
    pos = cur.skip(size)
    swap_transform(buf, pos, size, table)
    if antidec:
        # The first transformed word depends on the file length modulo four.
        prefix_end = antidec.header - 4 + (len(raw) - antidec.header) % 4
    else:
        prefix_end = header - 24 if xor_offset else header
    return buf, CryptoContext(engine, bytes(raw[:prefix_end]), header, length_offset,
                              pos, size, table, xor_offset, seeds, multipliers, antidec, upx, lazy)


def reencrypt(data, context, asset_length=None):
    buf = bytearray(data)
    size = context.asset_length if asset_length is None else asset_length
    WORD.pack_into(buf, context.length_offset, size)
    swap_transform(buf, context.encryption_offset, size, context.swap_table, inverse=True)
    if context.xor_offset:
        key_pos = context.header_offset - 28
        new_seed1 = zlib.crc32(memoryview(buf)[key_pos + 12:]) ^ MASK
        WORD.pack_into(buf, key_pos + 4, new_seed1)
        xor_transform(buf, context.xor_offset, (new_seed1, context.seeds[1]), context.multipliers)
    if context.antidec:
        antidec_transform(buf, context.antidec, inverse=True)
    if buf[:len(context.runner)] != context.runner:
        raise FormatError("GM8 runner 前缀已被修改")
    return bytes(buf)

