"""Hand-pixelated 16x16 true pixel-art icons rendered with strict nearest-neighbor scaling."""

from functools import lru_cache
from pathlib import Path
from PIL import Image, ImageDraw
from PySide6.QtCore import Qt, QPointF, QRectF
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap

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
def apple_pixmap(size: int = 24, wink: bool = True) -> QPixmap:
    """Crisp vector-rendered smiling dancing apple matching the in-game practice watermark."""
    s = max(12, int(size))
    img = QImage(s, s, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    sc = s / 32.0

    # Ground shadow
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(35, 25, 20, 42))
    p.drawEllipse(QRectF(8.8 * sc, 26.8 * sc, 14.4 * sc, 3.6 * sc))

    # Stem
    stem = QPainterPath()
    stem.moveTo(16.0 * sc, 8.6 * sc)
    stem.cubicTo(16.0 * sc, 5.6 * sc, 17.0 * sc, 4.3 * sc, 18.4 * sc, 3.5 * sc)
    p.setPen(QPen(QColor("#6e472b"), max(1.2, 2.1 * sc), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(stem)

    # Green leaf
    p.save()
    p.translate(20.5 * sc, 6.2 * sc)
    p.rotate(-18.0)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#47b356"))
    p.drawEllipse(QRectF(-4.0 * sc, -2.0 * sc, 8.0 * sc, 4.0 * sc))
    p.restore()

    # Maroon outline & red body
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#8f182a"))
    p.drawEllipse(QRectF(6.3 * sc, 7.9 * sc, 19.4 * sc, 19.4 * sc))
    p.setBrush(QColor("#de3148"))
    p.drawEllipse(QRectF(7.3 * sc, 8.7 * sc, 17.4 * sc, 17.4 * sc))

    # Specular highlight dot
    p.setBrush(QColor(255, 255, 255, 230))
    p.drawEllipse(QRectF(10.5 * sc, 12.0 * sc, 3.6 * sc, 3.6 * sc))

    # Cute left eye
    p.setBrush(QColor("#2a0c11"))
    p.drawEllipse(QRectF(11.6 * sc, 15.6 * sc, 2.7 * sc, 2.7 * sc))

    # Right eye (wink curve or dot)
    if wink:
        wpath = QPainterPath()
        wpath.moveTo(17.7 * sc, 17.1 * sc)
        wpath.quadTo(19.2 * sc, 15.5 * sc, 20.7 * sc, 17.1 * sc)
        p.setPen(QPen(QColor("#2a0c11"), max(1.1, 1.55 * sc), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(wpath)
    else:
        p.drawEllipse(QRectF(17.8 * sc, 15.6 * sc, 2.7 * sc, 2.7 * sc))

    # Happy smile
    smile = QPainterPath()
    smile.moveTo(13.5 * sc, 20.1 * sc)
    smile.quadTo(16.0 * sc, 22.5 * sc, 18.5 * sc, 20.1 * sc)
    p.setPen(QPen(QColor("#2a0c11"), max(1.0, 1.45 * sc), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(smile)

    p.end()
    return QPixmap.fromImage(img)


@lru_cache(maxsize=32)
def apple_icon(size: int = 32, wink: bool = True) -> QIcon:
    ico = QIcon()
    for sz in (16, 24, 32, 48):
        ico.addPixmap(apple_pixmap(sz, wink=wink))
    if size not in (16, 24, 32, 48):
        ico.addPixmap(apple_pixmap(size, wink=wink))
    return ico


@lru_cache(maxsize=64)
def nav_icon(name: str, color: str = "#6d655d", size: int = 16) -> QIcon:
    """Minimalist 1.6px stroke line icon for sidebar & clean buttons."""
    s = max(12, int(size))
    img = QImage(s, s, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    sc = s / 24.0
    pen = QPen(QColor(color), max(1.25, 1.65 * sc), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    if name == "practice":
        p.drawRoundedRect(QRectF(3 * sc, 6 * sc, 18 * sc, 12 * sc), 3 * sc, 3 * sc)
        p.drawLine(QPointF(7 * sc, 12 * sc), QPointF(11 * sc, 12 * sc))
        p.drawLine(QPointF(9 * sc, 10 * sc), QPointF(9 * sc, 14 * sc))
        p.setBrush(QColor(color))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(14.7 * sc, 10.2 * sc, 1.8 * sc, 1.8 * sc))
        p.drawEllipse(QRectF(16.7 * sc, 12.2 * sc, 1.8 * sc, 1.8 * sc))
    elif name == "saves":
        path = QPainterPath()
        path.moveTo(5 * sc, 4 * sc)
        path.lineTo(16 * sc, 4 * sc)
        path.lineTo(19.5 * sc, 7.5 * sc)
        path.lineTo(19.5 * sc, 19.5 * sc)
        path.lineTo(4.5 * sc, 19.5 * sc)
        path.lineTo(4.5 * sc, 4.5 * sc)
        path.closeSubpath()
        p.drawPath(path)
        p.drawRect(QRectF(8 * sc, 4 * sc, 7 * sc, 5 * sc))
        p.drawRect(QRectF(7.5 * sc, 13.5 * sc, 9 * sc, 6 * sc))
    elif name == "rooms":
        p.drawRoundedRect(QRectF(3.5 * sc, 4.5 * sc, 17 * sc, 15 * sc), 2 * sc, 2 * sc)
        p.drawLine(QPointF(9.2 * sc, 4.5 * sc), QPointF(9.2 * sc, 19.5 * sc))
        p.drawLine(QPointF(14.8 * sc, 4.5 * sc), QPointF(14.8 * sc, 19.5 * sc))
        p.drawLine(QPointF(3.5 * sc, 10 * sc), QPointF(20.5 * sc, 10 * sc))
        p.drawLine(QPointF(3.5 * sc, 14.8 * sc), QPointF(20.5 * sc, 14.8 * sc))
    elif name == "library":
        p.drawRoundedRect(QRectF(5 * sc, 3.5 * sc, 14 * sc, 17 * sc), 2 * sc, 2 * sc)
        p.drawLine(QPointF(8.5 * sc, 3.5 * sc), QPointF(8.5 * sc, 20.5 * sc))
        p.drawLine(QPointF(11.5 * sc, 8.5 * sc), QPointF(16 * sc, 8.5 * sc))
        p.drawLine(QPointF(11.5 * sc, 12 * sc), QPointF(15 * sc, 12 * sc))
    elif name == "settings":
        p.drawEllipse(QRectF(8.5 * sc, 8.5 * sc, 7 * sc, 7 * sc))
        for dx, dy in ((0, -8.5), (0, 8.5), (-8.5, 0), (8.5, 0), (-6, -6), (6, 6), (-6, 6), (6, -6)):
            p.drawLine(QPointF((12 + dx * 0.62) * sc, (12 + dy * 0.62) * sc),
                       QPointF((12 + dx * 0.95) * sc, (12 + dy * 0.95) * sc))
    elif name == "play":
        tri = QPainterPath()
        tri.moveTo(7 * sc, 4.5 * sc)
        tri.lineTo(19 * sc, 12 * sc)
        tri.lineTo(7 * sc, 19.5 * sc)
        tri.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        p.drawPath(tri)
    elif name == "folder":
        path = QPainterPath()
        path.moveTo(3.5 * sc, 7 * sc)
        path.lineTo(3.5 * sc, 18.5 * sc)
        path.lineTo(20.5 * sc, 18.5 * sc)
        path.lineTo(20.5 * sc, 8.5 * sc)
        path.lineTo(11.5 * sc, 8.5 * sc)
        path.lineTo(9.5 * sc, 6 * sc)
        path.lineTo(4.5 * sc, 6 * sc)
        path.closeSubpath()
        p.drawPath(path)

    p.end()
    return QIcon(QPixmap.fromImage(img))


@lru_cache(maxsize=64)
def pixel_pixmap(name: str, scale: int = 2) -> QPixmap:
    if name in ("cherry", "apple"):
        return apple_pixmap(max(16, 16 * scale))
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
    if name in ("cherry", "apple"):
        return apple_icon(max(16, 16 * scale))
    return QIcon(pixel_pixmap(name, scale))


def export_cherry_ico(path: Path) -> Path:
    """Render our smiling dancing apple mascot into a crisp multi-size Windows .ico."""
    s = 256
    base = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(base)
    sc = s / 32.0
    # Ground shadow
    d.ellipse((8.8 * sc, 26.8 * sc, 23.2 * sc, 30.4 * sc), fill=(35, 25, 20, 44))
    # Stem
    d.line([(16.0 * sc, 8.8 * sc), (16.4 * sc, 5.4 * sc), (18.4 * sc, 3.5 * sc)], fill=(110, 71, 43, 255), width=int(2.1 * sc))
    # Green leaf (rotated on small layer)
    leaf = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    ld = ImageDraw.Draw(leaf)
    ld.ellipse((16.4 * sc, 4.2 * sc, 24.6 * sc, 8.2 * sc), fill=(71, 179, 86, 255))
    leaf = leaf.rotate(18, center=(20.5 * sc, 6.2 * sc), resample=Image.Resampling.BICUBIC)
    base.alpha_composite(leaf)
    # Maroon border & bright apple red body
    d.ellipse((6.3 * sc, 7.9 * sc, 25.7 * sc, 27.3 * sc), fill=(143, 24, 42, 255))
    d.ellipse((7.3 * sc, 8.7 * sc, 24.7 * sc, 26.1 * sc), fill=(222, 49, 72, 255))
    # Specular white highlight
    d.ellipse((10.5 * sc, 12.0 * sc, 14.1 * sc, 15.6 * sc), fill=(255, 255, 255, 235))
    # Left eye
    d.ellipse((11.6 * sc, 15.6 * sc, 14.3 * sc, 18.3 * sc), fill=(42, 12, 17, 255))
    # Right winking eye arc
    d.arc((17.4 * sc, 15.2 * sc, 21.0 * sc, 18.8 * sc), start=200, end=340, fill=(42, 12, 17, 255), width=int(1.6 * sc))
    # Happy smile arc
    d.arc((13.2 * sc, 17.8 * sc, 18.8 * sc, 22.4 * sc), start=20, end=160, fill=(42, 12, 17, 255), width=int(1.5 * sc))

    path.parent.mkdir(parents=True, exist_ok=True)
    base.save(path, format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    return path
