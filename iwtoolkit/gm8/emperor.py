"""Checkpoint fields for the eight combat phases in Emperor's room506."""

from .room_snapshot import RoomSnapshot


PHASES = (2409, 2425, 2436, 2457, 2468, 2493, 2504, 2529)
HEALTH_BARS = (2411, 2430, 2437, 2458, 2472, 2494, 2505, 2530)
PHASE_FIELDS = ("hp", "maxHP", "flag", "noDamage")
ARTIFACTS = (2360, range(2401, 2410), 2411, range(2415, 2441), range(2442, 2459),
             2460, 2461, range(2463, 2544), 2545, 2546, 2583, range(2611, 2615), 2653)

SNAPSHOT = RoomSnapshot(
    identity=54704843,
    room=506,
    boss=PHASES[0],
    player=0,
    inert_object=2496,
    marker=-240900,
    actors=ARTIFACTS,
    locals={
        **dict.fromkeys(PHASES, PHASE_FIELDS),
        **dict.fromkeys((2457, 2468), (*PHASE_FIELDS, "asd", "idx")),
        **dict.fromkeys(HEALTH_BARS, ("hp", "maxHP")),
        **dict.fromkeys((2477, 2479, 2480, 2481, 2485, 2487, 2488, 2489), ("doo", "ra")),
        **dict.fromkeys((2510, 2515, 2516, 2517, 2522, 2523, 2524, 2525), ("asd", "idx")),
    },
    player_locals=("frozen", "djump", "onPlatform", "tempHspeed"),
    player_fields=("x", "y", "hspeed", "vspeed", "gravity", "gravity_direction", "friction",
                   "sprite_index", "mask_index", "image_index", "image_speed", "image_xscale",
                   "image_yscale", "xstart", "ystart", "xprevious", "yprevious"),
    room_fields=("view_xview[0]", "view_yview[0]", "view_angle[0]"),
    phases=PHASES,
    extra_fields=("timeline_index", "timeline_position", "timeline_speed", "timeline_loop", "timeline_running"),
    after_restore="global.__iw_restore = 0;",
)
