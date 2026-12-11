"""Checkpoint fields for the alarm-driven Ib endurance in Weird Museum."""

from .room_snapshot import RoomSnapshot


ROOM = 150
BOSS = 739
PLAYER = 0
INERT_FRAME = 725
FORMAT = -138650
IDENTITY = 1208840465

# The temporary instance references (boss.shp and bsIb2_2.mv) are used only
# in the event that assigns them.
LOCALS = {
    **dict.fromkeys(range(719, 725), ("al", "sclx", "scly", "spd")),
    732: ("dir", "dir2"),
    **dict.fromkeys((733, 734, 735), ("alm",)),
    739: (*[f"count{i}" for i in range(1, 8)], "cr", "cr2", "cr3", "cr7", "dirS", "r7"),
    740: ("al",), 747: ("d",), 748: ("d", "dir", "dirM"),
    752: ("dv",), 754: ("dv",), 755: ("d", "r"), 756: ("d", "r"),
    762: ("al",), 766: ("al",), 767: ("al",), 768: ("shk",), 769: ("al",),
    770: ("scl",), 773: ("alp",), 775: ("al", "d", "d2", "r"),
    779: ("d", "r", "scl"), **dict.fromkeys(range(782, 788), ("d", "d2")),
    788: ("al",), **dict.fromkeys(range(795, 798), ("d", "dir", "r")),
    804: ("al",), 807: ("dv",), 808: ("dv", "r"), 811: ("dv", "r"), 812: ("dv", "r"),
    813: ("onCollide", "roomTo", "warpX", "warpY"),
}
PLAYER_LOCALS = ("frozen", "djump", "life")
VIEW = ("view_xview[0]", "view_yview[0]", "view_angle[0]")


SNAPSHOT = RoomSnapshot(IDENTITY, ROOM, BOSS, PLAYER, INERT_FRAME, FORMAT,
                        (259, range(719, 815)), LOCALS, PLAYER_LOCALS, VIEW)
