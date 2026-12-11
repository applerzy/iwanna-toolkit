"""Hand-pixelated 16x16 true pixel-art icons rendered with strict nearest-neighbor scaling."""

from functools import lru_cache
from pathlib import Path
from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPixmap

PALETTE = {
    ".": None,
    "K": (16, 17, 24, 255),      # crisp pixel ink outline
    "R": (230, 57, 86, 255),     # classic I Wanna cherry red
    "r": (163, 27, 53, 255),     # cherry deep shadow
    "H": (255, 128, 150, 255),   # cherry bright highlight
    "W": (245, 248, 255, 255),   # pure pixel specular white
    "G": (88, 209, 120, 255),    # pixel leaf / stem green
    "g": (46, 138, 76, 255),     # dark leaf green
    "C": (75, 227, 214, 255),    # save-block cyan
    "c": (31, 138, 134, 255),    # dark cyan
    "Y": (246, 193, 74, 255),    # gold / amber
    "y": (184, 124, 34, 255),    # dark gold
    "S": (196, 206, 224, 255),   # silver / steel
    "s": (118, 130, 156, 255),   # steel shadow
    "P": (182, 148, 255, 255),   # pixel violet
    "p": (112, 82, 186, 255),    # dark violet
    "B": (88, 166, 255, 255),    # pixel sky blue
    "b": (45, 98, 176, 255),     # dark blue
}

SPRITES: dict[str, list[str]] = {
    "cherry": [
        "........KK......",
        ".......KGGK.....",
        "......KGggK.....",
        ".....Kgg..KgK...",
        "....KgK....KgK..",
        "....KgK.....KgK.",
        "..KKKgKK...KKgKK",
        ".KRRRRRRK.KRRRRK",
        "KRWHRRRRRKRWHRRK",
        "KRWRRRRRRKRWRRRK",
        "KRRRRRRRRKRRRRRK",
        "KRRRRRRrRKRRRRrK",
        "KRrRRRRrRKRRRrRK",
        ".KrrRRrrK.KrrrK.",
        "..KKKKKK...KKK..",
        "................",
    ],
    "shield": [
        "....KKKKKKKK....",
        "..KKCCCCCCCCKK..",
        ".KCCWWCCCCCCCcK.",
        ".KCWCCRRRRCCccK.",
        ".KCCCCRRRRCCccK.",
        ".KCCRRRRRRRRccK.",
        ".KCCRRRRRRRRccK.",
        ".KCCCCRRRRCCccK.",
        "..KCCCRRRRCccK..",
        "..KCCCCCCCcccK..",
        "...KCCCCCCccK...",
        "....KCCCCccK....",
        ".....KCCccK.....",
        "......KccK......",
        ".......KK.......",
        "................",
    ],
    "bolt": [
        "........KKKK....",
        ".......KYYYK....",
        "......KYWWYK....",
        ".....KYWYYK.....",
        "....KYYYYK......",
        "...KYYYYKKKKKK..",
        "..KYYYYYYYYYYK..",
        "..KKKKKKKYYYYK..",
        "........KYYyK...",
        ".......KYYyK....",
        "......KYYyK.....",
        ".....KYYyK......",
        "....KYYyK.......",
        "...KYyKK........",
        "...KKK..........",
        "................",
    ],
    "boot": [
        ".....KKKKKK.....",
        "....KCCCCCCK....",
        "....KCWCCCCK....",
        ".KK.KCCCCCCK....",
        "KWWKKCCCCCcK....",
        ".KWWKCCCCCcK....",
        "..KKKCCCCCcK....",
        "....KCCCCCcKK...",
        "....KCCCCCCWWK..",
        "....KCCCCCCCCCk.".replace("k", "K"),
        "....KRRRRRRRRRK.",
        "....KrrrrrrrrrK.",
        "....KKKKKKKKKKK.",
        "................",
        "................",
        "................",
    ],
    "eye": [
        "................",
        "................",
        "....KKKKKKKK....",
        "..KKPPPPPPPPKK..",
        ".KPPWWWWWWWWPPK.",
        "KPWWWWCCCCWWWWPK",
        "KWWWWCCWWCCWWWWK",
        "KWWWWCCKKCCWWWWK",
        "KWWWWCCCCCCWWWWK",
        "KPWWWWCCCCWWWWPK",
        ".KPPWWWWWWWWPPK.",
        "..KKppppppppKK..",
        "....KKKKKKKK....",
        "................",
        "................",
        "................",
    ],
    "floppy": [
        ".KKKKKKKKKKKKK..",
        "KBBBBBBBBBBBBBKK",
        "KBKKWWWWWWWWKKBK",
        "KBKWWWWWWBBWKBK.",
        "KBKWWWWWWBBWKBK.",
        "KBKWWWWWWWWWKBK.",
        "KBKKKKKKKKKKKBBK",
        "KBBBBBBBBBBBBBBK",
        "KBBKKKKKKKKKKBBK",
        "KBBKCCCCCCCCKBBK",
        "KBBKCCWWWWCCKBBK",
        "KBBKCCCCCCCCKBBK",
        "KBBKccccccccKBBK",
        "KbbKKKKKKKKKKbbK",
        ".KKKKKKKKKKKKKK.",
        "................",
    ],
    "hud": [
        "................",
        ".KKKKKKKKKKKKKK.",
        "KSSSSSSSSSSSSSSK",
        "KSKKKKKKKKKKKKSk".replace("k", "K"),
        "KSKCCCCCCCCCCKSK",
        "KSKCWWCCCCRRcKSK",
        "KSKCCCCCCCCCCKSK",
        "KSKCCYYYYYYccKSK",
        "KSKccccccccKKKSK",
        "KSKKKKKKKKKKKKSk".replace("k", "K"),
        "KssssssssssssssK",
        ".KKKKKKSSKKKKKK.",
        ".....KKSSKK.....",
        "....KSSSSSSK....",
        "....KKKKKKKK....",
        "................",
    ],
    "folder": [
        "................",
        ".KKKKKK.........",
        "KYYYYYYK........",
        "KYYYYYYYKKKKKKK.",
        "KYYYYYYYYYYYYYYK",
        "KWWWWWWWWWWWWWWK",
        "KYYYYYYYYYYYYYYK",
        "KYYYYYYYYYYYYYYK",
        "KYYYYYYYYYYYYyYK",
        "KYYYYYYYYYYYYyYK",
        "KYYYYYYYYYYYYyYK",
        "KyyyyyyyyyyyyyyK",
        ".KKKKKKKKKKKKKK.",
        "................",
        "................",
        "................",
    ],
    "library": [
        "................",
        ".KKKK.KKKK.KKKK.",
        "KRRRRKCCCCKYYYYK",
        "KRHHRKCWWCKYWWYK",
        "KRRRRKCCCCKYYYYK",
        "KRRRRKCCCCKYYYYK",
        "KRWWK.KCCK.KYYYK",
        "KRRRRKCCCCKYYYYK",
        "KRRRRKCCCCKYYYYK",
        "KRRRRKCCCCKYYYYK",
        "KrrrRKcccCKyyyYK",
        "KrrrrKccccKyyyyK",
        ".KKKK.KKKK.KKKK.",
        "................",
        "................",
        "................",
    ],
    "room": [
        "................",
        ".KKKKKKKKKKKKKK.",
        "KCCCCCCCCCCCCCCK",
        "KCWWWWWWWWWWWWCK",
        "KCWKKKWWWWKKKWCK",
        "KCWKRKWWWWKCKWCK",
        "KCWKKKWWWWKKKWCK",
        "KCWWWWWWWWWWWWCK",
        "KCWWWWWKKWWWWWCK",
        "KCWWWWKYYKWWWWCK",
        "KCWWKKKKKKKKWWCK",
        "KCWWWWWWWWWWWWCK",
        "KccccccccccccccK",
        ".KKKKKKKKKKKKKK.",
        "................",
        "................",
    ],
    "object": [
        "................",
        "......KKKK......",
        "....KKCCCCKK....",
        "..KKCCWWWWCCKK..",
        ".KCCCCWWWWCCCCK.",
        ".KccCCCCCCCCccK.",
        ".KcccCCCCCCcccK.",
        ".KccccCCCCccccK.",
        ".KccccKccKccccK.",
        ".KccccKccKccccK.",
        "..KcccKccKcccK..",
        "....KKKccKKK....",
        "......KKKK......",
        "................",
        "................",
        "................",
    ],
    "script": [
        "..KKKKKKKKKK....",
        ".KSSSSSSSSSSKK..",
        ".KSWWWWWWWWSSWK.",
        ".KSWRRRRWWWKKKK.",
        ".KSWWWWWWWWWWWK.",
        ".KSWCCCCCCWWWWK.",
        ".KSWWWWWWWWWWWK.",
        ".KSWYYYYWWWWWWK.",
        ".KSWWWWWWWWWWWK.",
        ".KSWPPPPPPWWWWK.",
        ".KSWWWWWWWWWWWK.",
        ".KSsssssssssssK.",
        "..KKKKKKKKKKKK..",
        "................",
        "................",
        "................",
    ],
    "spike": [
        ".......KK.......",
        "......KWWK......",
        "......KWSK......",
        ".....KWWSSK.....",
        ".....KWSSsK.....",
        "....KWWSSsSK....",
        "....KWSSssSK....",
        "...KWWSSsssSK...",
        "...KWSSssssSK...",
        "..KWWSSsssssSK..",
        "..KWSSssssssSK..",
        ".KWWSSsssssssSK.",
        ".KRRRRRRRRRRRRK.",
        ".KKKKKKKKKKKKKK.",
        "................",
        "................",
    ],
    "export": [
        "......KKKK......",
        ".....KCCCCK.....",
        ".....KCWWCK.....",
        ".....KCCCCK.....",
        "..KKKKCCCCKKKK..",
        "..KCCCWWWWCCCK..",
        "...KCCCCCCCCK...",
        "....KCCCCCCK....",
        ".....KCCCCK.....",
        ".KK...KKKK...KK.",
        "KYYK........KYYK",
        "KYYKKKKKKKKKKYYK",
        "KYYYYYYYYYYYYYYK",
        "KyyyyyyyyyyyyyyK",
        ".KKKKKKKKKKKKKK.",
        "................",
    ],
    "play": [
        "................",
        "...KK...........",
        "...KWWK.........",
        "...KWWWK........",
        "...KWWWWWK......",
        "...KWWWWWWWK....",
        "...KWWWWWWWWK...",
        "...KWWWWWWWWWk..".replace("k", "K"),
        "...KWWWWWWWWK...",
        "...KWWWWWWWK....",
        "...KWWWWWK......",
        "...KWWWK........",
        "...KWWK.........",
        "...KK...........",
        "................",
        "................",
    ],
    "gear": [
        "......KKKK......",
        ".....KSSSSK.....",
        "..KKKKSSSSKKKK..",
        ".KSSSWWWWWSSSK..",
        ".KSSWKKKKKWSSK..",
        "KKSSK.....KSSKK.",
        "KSSSK.....KSSSK.",
        "KSSSK.....KSSSK.",
        "KKssK.....KssKK.",
        ".KssWKKKKKWssK..",
        ".KsssWWWWWsssK..",
        "..KKKKssssKKKK..",
        ".....KssssK.....",
        "......KKKK......",
        "................",
        "................",
    ],
    "search": [
        "....KKKKKK......",
        "..KKCCCCCCKK....",
        ".KCCWWWWWWCCK...",
        ".KCWW....WWCK...",
        "KCW........WCK..",
        "KCW........WCK..",
        ".KCWW....WWCK...",
        ".KCCWWWWWWCCK...",
        "..KKCCCCCCCKK...",
        "....KKKKKKYSSK..",
        "..........KSSSK.",
        "...........KSSsK",
        "............KssK",
        ".............KK.",
        "................",
        "................",
    ],
    "fruit": [
        "......KKKK......",
        ".....KGGGGK.....",
        "...KKGggggGKK...",
        "..KGGKGGGGKGGK..",
        "..KKKRRRRRRKKK..",
        ".KRRWHRRRRRRRRK.",
        ".KRRWRRYRRRRRYK.",
        ".KRRRRRRRRRRRRK.",
        ".KRRYRRRRRYRRRK.",
        "..KRRRRRRRRrRK..",
        "..KRRRRRYRRrRK..",
        "...KRRRRRRrrK...",
        "....KRRRRrrK....",
        ".....KrrrkK.....".replace("k", "r"),
        "......KKKK......",
        "................",
    ],
    "download": [
        ".....KKKKKK.....",
        ".....KCCCCK.....",
        ".....KCWWCK.....",
        ".....KCCCCK.....",
        ".....KCCCCK.....",
        "..KKKKCCCCKKKK..",
        "..KCCCWWWWCCCK..",
        "...KCCCCCCCCK...",
        "....KCCCCCCK....",
        ".....KCCCCK.....",
        ".KK...KKKK...KK.",
        "KSSK........KSSK",
        "KSSKKKKKKKKKKSSK",
        "KSSSSSSSSSSSSSSK",
        ".KKKKKKKKKKKKKK.",
        "................",
    ],
    "update": [
        "....KKKKKKKK....",
        "..KKCCCCCCCCKK..",
        ".KCCWWWWWWWWCCK.",
        ".KCWWKK..KKCCCK.",
        "KCCCK......KCCKK",
        "KCCK..KKKK..KCK.",
        "KCCK.KCCCCK..KK.",
        "KCCK.KCWWCK.....",
        "KKK..KCCCCK.KKKK",
        ".....KCCCCK.KCCK",
        ".KK..KCCCCK.KCCK",
        ".KCK.KCCCCK.KCCK",
        "KKCCK......KCCCK",
        ".KCCCKK..KKCCCK.",
        ".KccccccccccccK.",
        "..KKKKKKKKKKKK..",
    ],
    "globe": [
        "....KKKKKKKK....",
        "..KKBBBBBBBBKK..",
        ".KBBWWBBBBGGGBK.",
        ".KBWBBBBBBGGGGBK",
        "KBBBBGGBBBBBGGBK",
        "KBBGGGGGBBBBBBBK",
        "KBBGGGGBBBBGGBBK",
        "KBBBBBBBBGGGGGBK",
        "KBBBBBBBBGGGGBBK",
        "KBBBGGGBBBBBBBBK",
        ".KBGGGGBBBBBBBK.",
        ".KBBGGBBBBBBBbK.",
        "..KKbbbbbbbbKK..",
        "....KKKKKKKK....",
        "................",
        "................",
    ],
}


@lru_cache(maxsize=64)
def pixel_pixmap(name: str, scale: int = 2) -> QPixmap:
    rows = SPRITES.get(name, SPRITES["cherry"])
    h = len(rows)
    w = len(rows[0])
    img = QImage(w, h, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            rgba = PALETTE.get(ch)
            if rgba is not None:
                img.setPixelColor(x, y, QColor(*rgba))
    pm = QPixmap.fromImage(img)
    if scale != 1:
        pm = pm.scaled(w * scale, h * scale, Qt.AspectRatioMode.KeepAspectRatio,
                       Qt.TransformationMode.FastTransformation)
    return pm


@lru_cache(maxsize=64)
def pixel_icon(name: str, scale: int = 2) -> QIcon:
    return QIcon(pixel_pixmap(name, scale))


def export_cherry_ico(path: Path) -> Path:
    """Render our hand-pixelated 16x16 twin cherry sprite into a crisp multi-size Windows .ico."""
    rows = SPRITES["cherry"]
    h, w = len(rows), len(rows[0])
    base = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    px = base.load()
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            rgba = PALETTE.get(ch)
            if rgba is not None:
                px[x, y] = rgba
    # Upscale with pure NEAREST so every pixel stays razor-sharp in Windows Explorer!
    hi = base.resize((256, 256), Image.Resampling.NEAREST)
    path.parent.mkdir(parents=True, exist_ok=True)
    hi.save(path, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    return path
