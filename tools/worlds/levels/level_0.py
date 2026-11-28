"""Level 0 - Training Grounds (grass islands over the clouds).

The tutorial. Every move of the ninja is shown once, safely, with its keys
on the screen (control hints, scripts/hints.py), before the next one:

1. Run across the start meadow and pick up a row of coins on the ground.
2. Jump up a 2-tile step, then over a 3-wide ditch: missing the jump only
   drops the player into the ditch, two tiles deep, to jump out again.
3. Wall slide and wall-jump up a 4-wide chimney between a floating stone slab and the
   cliff, eight rows high, with a rest notch halfway.
4. Jump and dash across a 6-tile gap from the cliff top to the next island.
   A ledge four rows below the gap catches a short dash; a notch in the
   cliff leads back up to try again.
5. Down a staircase of islands (the pause key) and over a last ditch to
   the flag. The landing island after the dash shows the roll, a move for
   looks only.

Nothing in this level can take a life: no enemies, no hazards, and no fall
reaches the void.
"""

from tools.worlds.builder import Level, rooted_island

DEPTH = 2  # solid rows under an island's top before its root


def land(lv: Level, x0: int, x1: int, top: int, bottom: int | None = None, taper: int = 3, t=None):
    """Solid ground x0..x1 from `top` down to `bottom`, with a rounded root
    below it up to `taper` rows deep (a floating island's underside)."""
    bottom = top + DEPTH if bottom is None else bottom
    rooted_island(lv, x0, x1, top, bottom, taper, t, seed=x0 * 31 + top)


def build() -> Level:
    lv = Level(0, "grass")

    # The first island carries sections 1-3: meadow, step, ditch, plateau, cliff
    rooted_island(lv, 0, 41, 12, 14, taper=4, seed=7)

    # --- 1. Start meadow: run ----------------------------------------------
    lv.spawn(3, 11)
    lv.hint(-2, 4, 8, 11, "hint.run")
    lv.coins(7, 11, 11)
    lv.big_decor(1, 11, 2)
    lv.decor(5, 11, 0)
    lv.decor(13, 11, 1)
    lv.big_decor(9, 11, 0)

    # --- 2. Step and ditch: jump -------------------------------------------
    lv.rect(16, 10, 21, 11)
    lv.hint(9, 4, 19, 11, "hint.jump")
    lv.hint(20, 4, 29, 11, "hint.jump_gap")
    lv.coin(18, 8)
    lv.coin(19, 8)
    lv.decor(20, 9, 2)
    lv.wp(16, 9, 21, 9, ground=True, label="step")
    # the ditch: 3 wide, its floor two rows down, so a short jump only costs a hop out
    lv.coin(23, 7)
    lv.rect(25, 10, 36, 11)
    lv.wp(25, 9, 29, 9, ground=True, label="over the ditch")
    lv.big_decor(27, 9, 2)
    lv.decor(29, 9, 0)

    # --- 3. Chimney: wall-jump ---------------------------------------------
    # left wall: a floating stone slab x 31-32, rows 1-7; the player walks
    # in under it (rows 8-9). Right wall: the cliff, x 37-41, top at row 2.
    lv.rect(31, 1, 32, 7, "stone")
    lv.rect(37, 2, 41, 11)
    lv.rect(36, 6, 36, 6)  # rest notch on the cliff face
    lv.hint(30, 7, 36, 9, "hint.wall_slide")  # the chimney's bottom: first box wins
    lv.hint(30, 1, 36, 9, "hint.wall_jump")
    lv.coins(34, 7, 35)
    lv.coins(34, 3, 35)
    lv.wp(33, 9, 36, 9, ground=True, label="chimney bottom")
    lv.wp(37, 1, 41, 1, ground=True, label="cliff top")

    # --- 4. Dash gap -------------------------------------------------------
    # gap x 42-47 (6 tiles: a jump alone reaches ~3.7). A short dash lands on
    # the ledge below (row 6); the notch at x 42 (row 4) steps back up.
    lv.hint(37, -4, 41, 1, "hint.dash")
    lv.hint(42, 3, 47, 7, "hint.dash_retry")
    lv.decor(38, 1, 1)
    lv.coins(43, 0, 46)
    lv.rect(43, 6, 47, 6, "stone")
    lv.rect(42, 4, 42, 4)
    lv.coin(45, 5)
    land(lv, 48, 58, 2)
    lv.wp(48, 1, 51, 1, ground=True, label="dash landing")
    lv.hint(48, -4, 58, 1, "hint.roll")
    lv.big_decor(53, 1, 2)
    lv.decor(56, 1, 0)
    lv.coins(52, 1, 56, 2)

    # --- 5. Staircase down, last ditch, flag -------------------------------
    lv.hint(59, -2, 67, 9, "hint.pause")
    for i, (x0, top) in enumerate(((59, 4), (62, 6), (65, 8))):
        land(lv, x0, x0 + 2, top, taper=1)
        lv.coin(x0 + 1, top - 1)
        lv.wp(x0, top - 1, x0 + 2, top - 1, ground=True, label=f"stair {i + 1}")
    rooted_island(lv, 68, 84, 10, 11, taper=3, seed=3)  # its west end is the ditch floor
    lv.rect(71, 8, 84, 9)
    lv.hint(68, -2, 84, 9, "hint.flag")
    lv.coins(72, 7, 75)
    lv.big_decor(82, 7, 2)
    lv.decor(77, 7, 2)
    lv.flag(80, 7)
    lv.wp(80, 7, ground=True, label="flag")
    return lv
