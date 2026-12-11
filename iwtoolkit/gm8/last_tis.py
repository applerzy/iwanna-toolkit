"""Checkpoint fields for the taisa4 fight in The Last TIS."""

from .room_snapshot import RoomSnapshot


SNAPSHOT = RoomSnapshot(
    identity=1244444615,
    room=266,
    boss=1154,
    player=0,
    inert_object=1164,
    marker=-175939,
    actors=(1018, 1026, 1027, 1036, 1047, 1119, 1129, 1138, 1152, 1154,
            1156, 1157, 1158, 1159, 1161, 1163, 1164, 1166, 1167, 1168,
            1169, 1170, 1171, 1172, 1173, 1178),
    locals={
        1152: ("a",),
        1154: ("a", "b", "c", "d", "e", "f", "g"),
        1156: ("a",),
        1159: ("b", "c", "d"),
        1161: ("e",),
        1163: ("e",),
        **dict.fromkeys((1170, 1171, 1172, 1173), ("a",)),
    },
    player_locals=("frozen", "djump"),
    room_fields=("global.pk",),
)
