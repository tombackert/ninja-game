"""Level 42 - The Gatekeeper (sky islands, the finale of chapter 1).

The last island holds the way down into the caves, and an oni keeps it. A few
hops over broken stones, past an item block, lead up to his hall; the banner
stands at its gate. Inside, the gate falls shut and he wakes (scripts/boss.py).
Behind the far gate stands the flag, at the edge of the shaft down.
"""

from tools.worlds.builder import Level, pillar, rooted_island

FLOOR = 40  # the hall's floor: its top row of stone
LEFT, RIGHT = 44, 65  # the columns of its walls, a gate in each
ROOF = FLOOR - 11  # the lowest row of the roof


def build() -> Level:
    lv = Level(42, "stone")

    # --- The island before: grass, a few stones over the void ------------
    rooted_island(lv, 2, 12, 44, 46, taper=4, t="grass", seed=1)
    lv.spawn(4, 43)
    lv.coins(8, 42, 11)
    lv.wp(10, 43, 12, 43, ground=True, label="island edge")

    pillar(lv, 15, 43, 47, 2)
    lv.coins(15, 40, 16)
    lv.wp(15, 42, 16, 42, ground=True, label="first stone")
    pillar(lv, 20, 42, 47, 2)
    lv.coins(20, 39, 21)
    lv.wp(20, 41, 21, 41, ground=True, label="second stone")

    # --- The forecourt: an item block, a guard, the banner at the gate ---
    rooted_island(lv, 25, 80, FLOOR, FLOOR + 3, taper=6, t="grass", seed=4)
    for x, y in [c for c, t in lv.solid.items() if t == "grass" and 41 <= c[0] <= 71 and c[1] >= FLOOR]:
        lv.solid[(x, y)] = "stone"  # the hall's foundation
    lv.item_block(30, FLOOR - 4)
    lv.enemy(34, FLOOR - 1, "patrol")
    lv.wp(26, FLOOR - 1, 28, FLOOR - 1, ground=True, label="forecourt")
    lv.checkpoint(39, FLOOR - 1)
    lv.hint(36, FLOOR - 9, LEFT - 1, FLOOR, "hint.boss")
    lv.wp(39, FLOOR - 1, 40, FLOOR - 1, ground=True, label="banner")

    # --- The hall ---------------------------------------------------------
    lv.rect(LEFT - 1, ROOF - 1, RIGHT + 1, ROOF)  # roof
    lv.rect(LEFT + 3, ROOF - 2, RIGHT - 3, ROOF - 2)
    for x0, x1 in ((LEFT - 1, LEFT), (RIGHT, RIGHT + 1)):  # walls, with a doorway
        lv.rect(x0, ROOF, x1, FLOOR - 4)
    lv.boss(
        "gatekeeper",
        (LEFT + 1, ROOF + 1, RIGHT - 1, FLOOR - 1),
        (LEFT, FLOOR - 3, FLOOR - 1),
        (RIGHT, FLOOR - 3, FLOOR - 1),
    )
    lv.wp((LEFT + RIGHT) // 2, FLOOR - 1, ground=True, label="hall")

    # --- The way down: closed over by rock, so nobody walks around him ----
    lv.rect(RIGHT + 2, FLOOR - 7, 80, FLOOR - 5)
    lv.rect(78, FLOOR - 7, 80, FLOOR - 1)
    lv.coins(RIGHT + 4, FLOOR - 2, RIGHT + 7)
    lv.flag(75, FLOOR - 1)
    lv.wp(75, FLOOR - 1, ground=True, label="flag")
    return lv
