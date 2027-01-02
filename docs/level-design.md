# Level Design

What makes a level of this game good, and how to build one without a window. It is written for whoever builds with words and code, above all for AI agents; the rules hold for a hand and an eye as well. How the editor works: [level-editor.md](level-editor.md). Read [vibe.md](vibe.md) for the character of the game and [story.md](story.md) for its worlds before you start.

## What Makes One Good

The author drew levels 1 to 10 by hand. Most of the later ones were written by programs, and many of them are weaker: long strips on which one test follows the other, and often the same one again. The strip is not the fault, the repetition is. The difference can be measured (`craft measure`, medians, taken on 27 December 2026):

| | Drawn by hand | Written by programs |
| --- | --- | --- |
| The way is so many times as long as the level | 5.7 | 2.4 |
| Long side to short side of the level | 1.5 | 3.4 |
| Time in which another part of the way is in the picture | 59 % | 13 % |
| Steps that lead in the most frequent direction | 32 % | 54 % |
| Places to stand that look like another one | 7 % | 30 % |
| Rock in the level's box | 20 % | 46 % |

Behind the numbers are a few habits:

1. **One thing to remember.** Something that no other level has, and that you could tell a friend about in one sentence. It can be a shape: a wheel, a face, a shell, where the shape is the way and not a decoration around it. It can just as well be a mood, such as the light in a cave, a move, such as a ride from eddy to eddy, or one great moment. Not every level needs a silhouette. Caves and labyrinths have none and are among the best, and a strip can be great when something new keeps happening on it.
2. **You see places before you get there.** The way folds back over itself, so the flag, a coin or the next climb is in the picture long before you know how to reach it. In a strip there is nothing to look forward to.
3. **No two places alike.** Every stretch asks for another verb: hop, ride, squeeze, climb, fall, swim. A test that comes back comes back changed.
4. **Large and small.** A narrow crack, then the open sky. A long calm ride, then one leap. The scale changes as often as the verb.
5. **Mostly air.** Rock is where the ninja lands or kicks off. What is behind it is the world, and the world is the point.
6. **Rough edges.** Outlines are never straight for long. Islands have roots, walls have steps, and ledges are of different lengths.
7. **Something beside the way.** An island with a few coins that nobody has to visit.
8. **You saw it coming.** What can hurt is in the picture before it can. A fall is your own doing, and the next try starts at once.

## How to Go About It

1. **Say the idea in one sentence** before you place a tile. "The flag lies in the mouth of a stone face, right above your head, and the way there leads once around the whole head." If the sentence could describe another level, look for a better one.
2. **Draw the large forms**, a silhouette if the level has one, with formulas, not with rows of rectangles: `Level.fill(box, inside)` takes any function of x and y. A circle, a spiral or two mirrored eyes are one line each. Then look at it with `craft see --plain`. If the picture does not make you want to go there, start again. This is the cheapest moment to do so.
3. **Lay the way through it** as a list of stops (`Level.wp`), each with another verb. Aim for 25 to 40 stops and the [target time](#how-long).
4. **Try it** (`craft try`). It checks the rules, plans the way, plays it in the real game and measures it. Where the planner gets stuck, look at `stuck.png`: mostly a wall is in the way, a ledge is a tile too high or a climb needs a hold.
5. **Look for the way past it** (`craft review`, then `craft doubt`). `try` proves that the planned way works. It does not prove that anybody would take it. See [The Way a Player Takes](#the-way-a-player-takes).
6. **Watch it** (`craft film`). Twelve pictures of the run, as the player sees it. Ask of every picture: what do I want to do here? What do I see that I have not reached yet? Is at least half of it calm?
7. **Take away and change**, then try again. A good level takes many rounds, and each takes a minute or two.
8. **The title screen follows by itself.** The menu only plays clean runs on today's levels, from every world of the campaign. When you commit a changed level or a new world, the commit hook cuts what is missing (`python tools/gen_menu_clips.py --update`); add `data/menu/clips.json` and commit again. A test fails if that was left out.
9. **The companion needs a new run to gold.** It runs every campaign level in exactly the gold time, with the ninja's own moves. A level or medal time that changes needs a new run: the editor's "ready" (`Cmd R`) finds it, or `python -m tools.gold_runs` for every level that needs one (seconds to half a minute each). The commit hook and a test say which. Where it finds none, the gold time may be too short.
10. **Have it played by a person** before it gets a place in the campaign. The numbers say that a level is not a strip. They do not say that it is fun.

**When is a level boring?** When its second half brings nothing that the first did not have, or when another level does the same thing better. Watch the film of the run and ask of every picture what is new in it. The numbers of `craft measure` only say where to look: a level can miss half of them and be great. Whether it is boring is decided by playing it, and in the end by the author.

## How Long

**Two minutes for the first clean run**, without a death and without hurrying. That is the time a player feels as the length of a level. Between 1:30 and 2:30 is fine; a world begins on the short side and ends on the long one. The first levels of the game are shorter, guardians have times of their own.

| The same level, measured as | Target | In the frame |
| --- | --- | --- |
| First clean run | 2:00 | 1:30 to 2:30 |
| Gold | about 1:15 | 0:55 to 1:35 |
| The planned run of `craft try` | about 1:20 | 1:00 to 1:40 |

The numbers come from the author's own play: a clean run took about 1.6 times as long as gold. Two minutes are enough to see the goal, come near it, be led away and arrive. With one banner halfway a fall costs a minute at most, and a run to gold is short enough to start again at once. Make a level longer with another place and another verb, never with more of the same.

## The Way a Player Takes

A planned run goes from stop to stop because it was told to. A player sees the flag and takes the shortest way that looks possible. The first versions of two examples below failed here, although every check was green:

- In `wheel` the way crossed the whole wheel, went around its right side and came back under it, 22 seconds in all. From the first platform you could step onto the one that goes up, and be at the top after 2.
- In `idol` the long fall from the horn led past the island at the height of the ear. The plan went on down to a lower island and climbed back up to it.

An eye finds this in a moment, and no search is needed for it. So whoever builds a level, above all an agent that can look at pictures, does this before it shows the level to anybody, and again after every change of the way:

1. `craft review <level>` draws the level with its numbered stops but without the planned way. Look at it before you look at the plan, and decide where you would go.
2. Go from stop to stop and ask what else is in reach: up 3 tiles, across 3, with a dash 7, down any depth. Ask it above all of what moves, of springs and of long falls: a platform carries you wherever it goes, not only where the plan gets off.
3. `craft doubt <level> <from> <to>` tries each suspicion with one short search, mostly in a few seconds. `--via X Y` names a tile to land on, if you see one. "No way found" is no proof: if the picture still says that it works, name the tile.
4. Decide on each way that was found:
   - **It leaves out what the level is about, or the banner:** close it. Best is a reason to go the long way that can be seen, such as a gate of rock, a platform that turns back earlier or an island that stands elsewhere. Do not put spikes in the way, that only looks like a punishment.
   - **It is harder than the planned way and saves a few seconds:** keep it. That is how a gold run is found.
   - **It is better than the plan:** make it the plan.
5. Say in the pull request which ways you suspected, which ones were real and what became of them.

## The Commands

The planner needs a few seconds for a whole level, because its searches are compiled while they run ([tools/worlds/compiled.py](../tools/worlds/compiled.py)). The first one after a change to the physics takes some ten seconds longer. Numba does this, from `requirements.txt`: without it everything works the same, many times slower.

```bash
python -m tools.worlds.craft see ring                    # the whole level: tiles numbered, route, tracks
python -m tools.worlds.craft see ring --plain            # as a picture
python -m tools.worlds.craft see ring --box 0 -10 42 24  # a part of it, larger
python -m tools.worlds.craft rows ring --box 0 0 30 20   # the same as letters, to the tile
python -m tools.worlds.craft try ring                    # check, plan, play and measure it
python -m tools.worlds.craft film ring                   # what the player sees on the way
python -m tools.worlds.craft review ring                 # the level without the planned way, and what to ask of it
python -m tools.worlds.craft doubt ring 5 9              # can you get from stop 5 straight to stop 9?
python -m tools.worlds.craft measure ring                # its numbers beside those of the hand-drawn levels
ninja-editor ring                                        # by hand
python -m tools.play ring wheel 23                       # play several in a row; your save stays as it is
```

A level is written with `tools/worlds/builder.py`. The map file is what counts: the script is only a way to get there and is not kept, so that everybody can go on with the level in the editor. Go on by code with `Level.open("ring")`.

```python
import math
from tools.worlds.builder import Level

lv = Level("ring", "grass", "background-dusk.png")
lv.about("A ring of rock in the evening sky. The flag hangs in the middle of it, and the way there goes once around.")
lv.fill(-14, -14, 14, 14, lambda x, y: 11 <= math.hypot(x, y) < 13)
lv.carve(-2, -13, 2, -11)          # open at the top
lv.sketch(-2, 0, """
    ..F..
    #####
""")
lv.wp(0, 0, label="flag")
# still missing: a start, a banner, and the way there, stop by stop
lv.save()
```

`Level.sketch` draws a place as letters. `#` is rock, `x` takes away what is there, `%` crumbles, `?` is an item block, `^ v < >` are spikes, `n` is a spring, `o` a coin, `h` a heart, `~` water, `S` the start, `B` the banner, `F` the flag, and `g p t c j r` are enemies (gunner, patrol, turret, chaser, jumper, thrower).

## What the Ninja Can Do

One tile is 16 px. The picture shows 40 by 22 tiles.

| Move | Reach |
| --- | --- |
| Jump | not quite 3 tiles high |
| Jump over a gap | 3 tiles, 2 if it leads two tiles up |
| Jump and dash over a gap | 7 tiles, 6 if it leads two tiles up |
| Kick up between two walls | walls 3 or 4 tiles apart, with a hold every 5 tiles or so |
| Spring | 6.6 tiles, more with `power` |
| Under water | 12 seconds of air, and then some to get out |

Leave a tile to spare on what everybody has to do. What only the best can do belongs on the way to a few coins, or saves them time.

## Rules

`craft try` and `python -m tools.worlds.lint` check them. The ones that shape a design:

- One start, one flag on the ground, one banner between 30 and 67 % of the way, on the ground where everybody passes.
- No enemy beside the start, the banner or the flag, and none where the player lands without having seen it.
- At most one heart in a level, off the way. More make it trivial. A trail of coins that shows a jump is good; over half a level it is too much.
- Water is held by rock on both sides and below. Spikes and springs are fixed to rock. What moves has a free track.
- A saw or a flame in a narrow place leaves time to stand somewhere and watch it once.
- The tutorial, level 0, explains everything the campaign asks for. Who adds an enemy, a hazard, a helper or an action gives it a place and a hint there, too: `tests/test_training_grounds.py` asks for it.

![Training Grounds: the moves below, helpers, hazards and a dive in the middle, every enemy above](media/level-design/training-grounds.jpg)

## Examples

They are drafts and not part of the packed game. Open them with `ninja-editor <name>`.

![Enemies in the eleven drafts, each on the way and seen in time](media/level-design/enemies-drafts.jpg)

| | |
| --- | --- |
| ![An anchor hanging on three links of a chain in the sky](media/level-design/anchor.jpg) | **`anchor`**, the Sky Islands. The flag is behind the wall you start at. You jump off the edge, fall the whole length of a chain, walk once through the anchor and climb back up link by link. |
| ![A tree that grows down from the roof of a cave](media/level-design/tree.jpg) | **`tree`**, the Underground. A hollow tree grows downwards. The flag lies in a nest right under its trunk, and the way leads around the whole crown before you may fall through it. |
| ![A tortoise with a temple on its back at dusk](media/level-design/tortoise.jpg) | **`tortoise`**, the Fire Mountain. In at the tail, hall by hall under the shell, out at the mouth, back over the head and up the temple. |
| ![A breaking wave of stone over a lagoon](media/level-design/wave.jpg) | **`wave`**, the sea. The flag is on an island in the curl of a wave that stands still. The way goes under the wave, up inside it and down its claws. |
| ![A pair of scales with a heart and a feather in the desert](media/level-design/scales.jpg) | **`scales`**, the desert of kings. A heart of stone weighs more than a feather. You climb the heart, run up the beam, fall through the hollow column and come back over the lighter side. |
| ![A moon broken in two halves over Mars](media/level-design/moon.jpg) | **`moon`**, Mars. The flag is on the core between the halves, under a hood of rock that is open only from below. Up through one half, down through the other. |
| ![A jellyfish as large as a cathedral](media/level-design/jelly.jpg) | **`jelly`**, the deep sea. The flag is a few strokes above you behind a closed floor. You swim around the whole animal from breath to breath and in through its crown. |
| ![A stone butterfly in the jungle](media/level-design/butterfly.jpg) | **`butterfly`**, the jungle. Four wings full of chambers, one after the other, and the flag on the head between the feelers. |
| ![A stone face with horns in the jungle](media/level-design/idol.jpg) | **`idol`**, the jungle. The flag lies in the mouth of a stone face, right above your head at the start. Over a hand that rises from the water to the ear, past an eye that follows you, through the brow, over a horn into a long fall, and up through the long ear ring that stands in the pool. |
| ![Three wheels of moving platforms in the evening sky](media/level-design/wheel.jpg) | **`wheel`**, the Sky Islands in the evening. Platforms run straight to and fro, each a little later than the one before, and together they turn like a Ferris wheel. You cross the first, ride the second up, pass the third and come down inside the case of the clock. |
| ![A shell half in the sea](media/level-design/ammonite.jpg) | **`ammonite`**, the lagoon. Every turn of its spiral is a run over the top, a fall, a dive and a climb, and every turn is tighter than the one before. |
| ![A temple with faces in every wall, and a serpent in it](media/level-design/serpent.jpg) | **`serpent`**, the jungle. A causeway of old steps leads to a temple with faces in every wall. The gate falls shut, and the temple serpent looks out of a stone mouth: a whole fight, ready for the end of a chapter in the jungle (`scripts/guardians/serpent.py`). |

Two levels of the campaign are built the same way, and they show how far pictures behind the tiles can go (`Level.stand`, `tools/gen_galleon_art.py`, `tools/gen_bridge_art.py`):

![A dragon ship, broken in two on the sea floor, her masts in the sun](media/level-design/galleon.jpg)

**Sunken Galleon** (`ninja-editor 23`), the sea. The whole level is one ship. Her planks are the ground, and the way leads through all of her: along the bowsprit, down with a current into the dragon's mouth, over the guns, through the break and the hold, up through the cabins and along the last yard to the crow's nest.

![A stone bridge over the clouds, broken in the middle](media/level-design/bridge.jpg)

**Broken Bridge** (`ninja-editor 2`), the Sky Islands. You start under the break. The way leads beneath the arches to the left, over the road to the right, and back to the middle over what is left of the gallery.

### What May Stand Behind the Tiles

A weak picture behind a strong level makes the whole level look weak. So paint little, and only what passes all three:

1. **It is the place.** A hull, a sail, an arch, a railing: without it the silhouette is not what the name says. No furniture, cargo or windows to fill a wall.
2. **The game does not have it yet.** Pillars, gates, walls, banners, lanterns, trees, kelp and coral stand and grow by themselves, in the style of every other level. An empty wall wants more of those, not a picture.
3. **It holds up beside the tiles.** As many shades, a dark edge, the same pixels. Look at it in the game at full size, under water too, where flat colors turn to grey.

A large picture that passes, such as the sails of a ship or the pillars of a bridge, lifts a level above the others. Nothing that lives may ever give way to it: plants grow over it as anywhere.

### What Keeps a Level Alive

- **Plants.** They bend when the ninja passes. Count them on the way; a strong level in the sky or the sea shows 25 to 45 at a time. They grow on what you build by themselves, except at the foot of a gate, a wall or a banner set by hand (`shrine.STANDING`). Give them ground to grow on: grass for trees, reef for coral.
- **Animals.** Butterflies and parrots live in the jungle's flowers and crowns, fish in open, still water near the planned way, at least 5 tiles wide and 3 high.
- **Enemies.** They keep the tension up, so a beautiful level needs them as much as a plain one. Count those the planned way passes (within 10 tiles to the side and 6 up or down): 10 to 20 a minute on land, 6 to 12 under water, and never more than about 15 seconds without one, unless the calm is meant. Vary the kinds, and place each where its habit and the ground make a question: a walker on a narrow ledge, a turret over a climb, a jumper where you land.

![A shoal in the deep: it hangs in the water, the ninja dashes, it scatters](media/level-design/shoal.jpg)
