# Level Design

What makes a level of this game good, and how to build one without a window. It is written for whoever builds with words and code, above all for AI agents; the rules hold for a hand and an eye as well. How the editor works: [level-editor.md](level-editor.md). Read [vibe.md](vibe.md) for the character of the game and [story.md](story.md) for its worlds before you start.

## What Makes One Good

The author drew levels 1 to 10 by hand. Most of the later ones were written by programs, and they are worse: they are long strips on which one test follows the other. The difference can be measured (`craft measure`, medians, taken on 27 December 2026):

| | Drawn by hand | Written by programs |
| --- | --- | --- |
| The way is so many times as long as the level | 5.7 | 2.4 |
| Long side to short side of the level | 1.5 | 3.4 |
| Time in which another part of the way is in the picture | 59 % | 13 % |
| Steps that lead in the most frequent direction | 32 % | 54 % |
| Places to stand that look like another one | 7 % | 30 % |
| Rock in the level's box | 20 % | 46 % |

Behind the numbers are a few habits:

1. **One thing to remember.** The whole level is one shape that can be said in a word: a wheel, a face, a shell. The shape is the way, not a decoration around it.
2. **You see places before you get there.** The way folds back over itself, so the flag, a coin or the next climb is in the picture long before you know how to reach it. In a strip there is nothing to look forward to.
3. **No two places alike.** Every stretch asks for another verb: hop, ride, squeeze, climb, fall, swim. A test that comes back comes back changed.
4. **Large and small.** A narrow crack, then the open sky. A long calm ride, then one leap. The scale changes as often as the verb.
5. **Mostly air.** Rock is where the ninja lands or kicks off. What is behind it is the world, and the world is the point.
6. **Rough edges.** Outlines are never straight for long. Islands have roots, walls have steps, and ledges are of different lengths.
7. **Something beside the way.** An island with a few coins that nobody has to visit.
8. **You saw it coming.** What can hurt is in the picture before it can. A fall is your own doing, and the next try starts at once.

## How to Go About It

1. **Say the idea in one sentence** before you place a tile. "The flag lies in the mouth of a stone face, right above your head, and the way there leads once around the whole head." If the sentence could describe another level, look for a better one.
2. **Draw the silhouette** with formulas, not with rows of rectangles: `Level.fill(box, inside)` takes any function of x and y. A circle, a spiral or two mirrored eyes are one line each. Then look at it with `craft see --plain`. If the picture does not make you want to go there, start again. This is the cheapest moment to do so.
3. **Lay the way through it** as a list of stops (`Level.wp`), each with another verb. Aim for 15 to 25 stops and 40 to 90 seconds.
4. **Try it** (`craft try`). It checks the rules, plans the way, plays it in the real game and measures it. Where the planner gets stuck, look at `stuck.png`: mostly a wall is in the way, a ledge is a tile too high or a climb needs a hold.
5. **Weigh it** (`craft balance`), once the way stands. It says how many enemies, coins, item blocks and hearts suit this level, and where: [How Much of Everything](#how-much-of-everything).
6. **Watch it** (`craft film`). Twelve pictures of the run, as the player sees it. Ask of every picture: what do I want to do here? What do I see that I have not reached yet? Is at least half of it calm?
7. **Take away and change**, then try again. A good level takes many rounds, and each takes a minute or two.
8. **The title screen follows by itself.** The menu only plays clean runs on today's levels, from every world of the campaign. When you commit a changed level or a new world, the commit hook cuts what is missing (`python tools/gen_menu_clips.py --update`); add `data/menu/clips.json` and commit again. A test fails if that was left out.
9. **The companion needs a new run to gold.** It runs every campaign level in exactly the gold time, with the ninja's own moves. A level or medal time that changes needs a new run: the editor's "ready" (`Cmd R`) finds it, or `python -m tools.gold_runs` for every level that needs one (seconds to half a minute each). The commit hook and a test say which. Where it finds none, the gold time may be too short.
10. **Have it played by a person** before it gets a place in the campaign. The numbers say that a level is not a strip. They do not say that it is fun.

## How Much of Everything

No level gets a number of enemies. It gets its share of calm, and the number follows from what the level is. Ask one question of every moment on the way:

> **Could the player let go of the keys now, and nothing would hit them for three seconds?**

Yes: the moment is calm. No: it is tense, either through the level itself (a fall, spikes, a saw, crumbling ground, air running out) or through an enemy. **About half of a level is calm. The level makes a part of the tension, and the enemies make the rest.** A climb past saws needs few of them, an open walk or a labyrinth many:

![Share of calm in levels with 12 to 41 enemies, and in levels with too few](media/level-design/balance-levels.png)

| | Right |
| --- | --- |
| **Calm** | A world begins at 60 % and ends at 50 %, the first world at 65 and 55 %. Seven points more are fine, and down to 40 %. A draft aims for 55 % |
| **Enemies** | As many as it takes to get there. However hard the level is, they have a part in a quarter of its tension |
| **Coins** | One to two for a second of tension |
| **Item blocks** | One for ten seconds of tension, three at most |
| **Hearts** | One at most, and only from 20 seconds of tension |

`craft balance <level>` measures all of it, proposes places for the missing enemies and draws the way: green is calm, yellow is tense through the level, red through enemies, and a white ring is a proposal. It fails if something is out of balance, so every level passes it before it is shown to anybody. Without a level it lists the whole campaign.

![Broken Bridge with 4 enemies and four proposals, and below with 12](media/level-design/balance-bridge.jpg)

The numbers say how much. Where it goes is design:

- **Enemies stand in the calm, not in the danger.** Where the way is green for long, one is missing. Where it is yellow, one more is only unfair. A rest follows every test.
- **A level may mean it.** A garden is calmer, a fortress is tighter. Say so in `about` and move the aim by up to ten points: `craft balance fort --calm 45`.
- **Off the way** an enemy guards something: a few coins, a heart, a short cut. It does not count on the scale.
- **Coins ask for something.** They lie over a gap, behind an enemy, on an island beside the way. A trail of them shows a way that cannot be seen, once or twice in a level. Along a floor where everybody walks they are worth nothing.
- **An item block hangs in the calm before a hard stretch, the heart lies in the middle of one.** Help that is given away makes a level trivial.

The scale counts a place as tense whether one enemy stands there or three, and it knows nothing of fun. It was made from the levels the author drew and the ones he judged; when he judges differently, the numbers in `tools/worlds/balance.py` change, not he.

## The Commands

The planner needs a few seconds for a whole level, because its searches are compiled while they run ([tools/worlds/compiled.py](../tools/worlds/compiled.py)). The first one after a change to the physics takes some ten seconds longer. Numba does this, from `requirements.txt`: without it everything works the same, many times slower.

```bash
python -m tools.worlds.craft see ring                    # the whole level: tiles numbered, route, tracks
python -m tools.worlds.craft see ring --plain            # as a picture
python -m tools.worlds.craft see ring --box 0 -10 42 24  # a part of it, larger
python -m tools.worlds.craft rows ring --box 0 0 30 20   # the same as letters, to the tile
python -m tools.worlds.craft try ring                    # check, plan, play and measure it
python -m tools.worlds.craft film ring                   # what the player sees on the way
python -m tools.worlds.craft balance ring                # enemies, coins, blocks, hearts: has it enough, or too many?
python -m tools.worlds.craft measure ring                # its numbers beside those of the hand-drawn levels
ninja-editor ring                                        # by hand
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
- Water is held by rock on both sides and below. Spikes and springs are fixed to rock. What moves has a free track.
- A saw or a flame in a narrow place leaves time to stand somewhere and watch it once.
- The tutorial, level 0, explains everything the campaign asks for. Who adds an enemy, a hazard, a helper or an action gives it a place and a hint there, too: `tests/test_training_grounds.py` asks for it.

![Enemies on Broken Bridge and in Sunken Galleon: on the way, seen in time, each where the place has room for it](media/level-design/enemies.jpg)

![Training Grounds: the moves below, helpers, hazards and a dive in the middle, every enemy above](media/level-design/training-grounds.jpg)

## Four Examples

They are drafts and not part of the packed game. Open them with `ninja-editor <name>`.

| | |
| --- | --- |
| ![A stone face with horns in the jungle](media/level-design/idol.jpg) | **`idol`**, the jungle. The flag lies in the mouth of a stone face, right above your head at the start. The way goes over a hand that rises from the water, up to the ear, past an eye that follows you, through a crack in the forehead, over a horn into a long fall, and back through the other eye and the nose. |
| ![A wheel of moving platforms in the evening sky](media/level-design/wheel.jpg) | **`wheel`**, the Sky Islands in the evening. Six platforms run straight to and fro, each a little later than the one before, and together they turn like a Ferris wheel. You cross it, come back under it and ride through its middle to get out at the top. |
| ![A shell half in the sea](media/level-design/ammonite.jpg) | **`ammonite`**, the lagoon. A shell lies half in the sea. Every turn of its spiral is a run over the top, a fall, a dive and a climb, and every turn is tighter than the one before. |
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
- **Enemies.** They keep the tension up, so a beautiful level needs them as much as a plain one. How many is not a fixed number: [How Much of Everything](#how-much-of-everything). Vary the kinds, and place each where its habit and the ground make a question: a walker on a narrow ledge, a turret over a climb, a jumper where you land.

![A shoal in the deep: it hangs in the water, the ninja dashes, it scatters](media/level-design/shoal.jpg)
