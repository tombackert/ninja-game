# The Level Editor

Every level of the game is made here. A level has one source, its map file `data/maps/<id>.json`, and the editor opens all of them, whoever drew them first.

```bash
ninja-editor          # or: python editor.py
ninja-editor 24       # straight to a level, by its number
```

On a Mac the keys below use `Cmd` and `Option`, on Windows and Linux `Ctrl` and `Alt`. The editor shows the right ones: in the tips of its buttons, on the Keys tab, and with `Cmd K`, which finds every command by its name.

![The editor with a level, the palette on the left and the level's data on the right](media/editor/window.jpg)

## Polish a Level

The way through a small change, from start to end:

1. `Cmd O` shows the campaign. Pick a level, or type its name or place ("4-4").
2. Change it. The level looks as it does in the game while you do.
3. `Return` plays it from the mouse, saved or not. `Esc` comes back, with the way you took drawn over the level.
4. `Cmd S` saves. If the planned run of the level no longer gets through, the editor plans it again in the background and tells you when it holds.
5. `Cmd R` makes the level ready: it plays the planned run in the real game, takes the new picture for the level menu, writes the tables of [campaign.md](campaign.md) and checks everything. Now the tests pass, too.

`C` shows what is new since the last commit. `Shift C` takes the change under the mouse back.

## Draw

| Key | Tool | |
| --- | --- | --- |
| `V` | Select | Click, or drag a frame. Drag to move, `Option` drag to copy, double click for the whole piece |
| `B` | Brush | Drag to paint, `Shift` click for a line from the last place |
| `U` | Box | Drag a box, with `Shift` only its frame |
| `F` | Fill | Fills a room, or turns a piece of ground into another kind |
| `I` | Pick | Takes the tile under the mouse, as `Option` click does with any tool |
| `Shift` `Q` | Hint | Drag a frame and type what the player reads there, or click a hint to change it |
| `E` | Elements | Ready parts, made to measure |

`Shift` `F` fills the whole screen and comes back to the window. `Shift` `H` shows nothing but the level: the bars come when the mouse goes to the upper or lower edge, `Esc` brings everything back.

The right mouse button always takes away, with every tool. The wheel zooms at the mouse, `Space` and drag moves the view, and so do `W` `A` `S` `D`. Edges and corners of the ground fit by themselves; a tile whose look was picked by hand keeps it.

`G` switches the grid off for coins, hearts and enemies, which can stand between the tiles. `[` and `]` change the size of the brush, `X` and `Y` mirror what is selected or about to be placed.

**Elements** are the building blocks of the big levels: islands, hills, chimneys, zigzag shafts, mazes, flame corridors, spring ladders, pools and more. Pick one, set its numbers on the right, click to place it. Afterwards it is made of ordinary tiles.

![An element before it is placed, with its numbers on the right](media/editor/elements.jpg)

**Stamps** are parts of your own. Select something, open Stamps and give it a name: from then on it is there in every level, with everything that belongs to it. Stamps lie in `tools/worlds/stamps/` in the repository.

## Objects

Select an object and the right side shows all it can do: the kind of an enemy, the power of a spring, the rhythm of a flame, the path, width, speed and head start of a platform. Several of a kind change together. A platform and a saw have handles for their path, too. The mouse over an enemy shows how far it sees and where it walks.

![A moving platform with its handles and its properties](media/editor/object.jpg)

Marks belong to a level as well. `Q` shows and hides them, the buttons under "Add to the level" make new ones, and a double click on one changes its words:

- **Hints** are what the player reads at the bottom of the screen, see below.
- **Notes** are for whoever edits the level, such as "a rest before the climb". They are a small yellow sign that opens under the mouse.
- **Parts** name a stretch of the level.
- **Scenery** are the large pieces that stand on the ground, and a **boss hall** has its gates.

## Hints

`Shift` `Q` or the speech bubble in the tool row writes a hint: drag a frame over the place where it should show, let go and type. The first line is large, the others are small below it. The view shows it as the player will read it, while you type.

![A hint, its frame and its words, and at the bottom how the player sees it](media/editor/hint.jpg)

- **Keys:** the buttons under the words put a key into the text. `[jump]` becomes the key the player has for it, or the button of his controller. A key cap of your own is written in capitals: `[X]`.
- **Change:** double click a hint, click it with the hint tool, or pick it from the list "Hints in this level". The frame has handles, and moves, copies and goes with `Del` like any object. Where two frames overlap, the older hint shows.
- **The same words twice:** "Take a text that is there" lists the words of every hint in the game. If several levels show a text, the editor says so, because a change goes to all of them; "Own words for this hint" ends that.
- **Somebody who does it:** in the map file, `"show": "<label of a stop>"` on a hint lets a shadow make the move to that stop for whoever stays in the frame (level 0 does it for the wall-jump and the dash). `python -m tools.gen_gold_ghosts` looks for the move.
- **Checks:** a hint without words, with a key that does not exist or too long for the screen is found before a player finds it.

A test with `Return` shows hints that are not saved yet, too. The words are kept in `data/strings.json`; the editor looks after their names there. The line on the level's card, its name and its story are on the Level tab.

## Play

| Key | |
| --- | --- |
| `Return` | Play from the mouse, or from the nearest ground if nothing is under it |
| `Shift Return` | Play from the start |
| `F8` | Watch the planned run |
| `F5` | Again from the same place |
| `F6` / `F7` | Slow motion / nothing hurts |
| `F9` | Sound on or off |
| `F11` | Full screen |
| `Esc` | Back to drawing |

It is the real game in the whole of the editor's window: the same physics, enemies, light and music. The bar with these keys at the lower edge goes away while the mouse rests. While another window is in front the playtest waits. A window of another shape than the game's shows a little more of the level. Nothing of it reaches your coins, best times or replays. It is as loud as you set the game in its options; where the game was never turned up, the editor picks a volume.

![The way of a playtest over the level](media/editor/trail.jpg)

The planned run is shown without enemies, and through the hall of a boss as if he was beaten.

`J` shows how far a jump goes from the ground under the mouse, in green, and with a dash in orange.

## Checks

The Checks tab lists what the level must keep: one start, one banner about halfway, a flag that can be reached, water that does not run out, spikes that hold on to something, enemies with room to move, and so on. They run by themselves after every change. A click on a finding goes there.

The tests hold every level to the same list (`tools/worlds/lint.py`), so a level without errors here has none there. If a level breaks a rule on purpose, "Allow it" writes your reason into the map.

![The checks with a finding, the planned run and the reach of a jump](media/editor/checks.jpg)

## The Route

Every level has a route, a list of stops from the start to the flag. The planner finds the inputs that get through them, and with that proves that the level can be finished. It also gives the difficulty, the hearts and the preview picture something to go by.

For a small change you never need it: saving keeps what still holds and plans only the rest. For a new level or a new way, `R` opens the route:

- `N` drafts it from the banner and the flag, `L` takes it from your own best run.
- Drag on the map for a new stop, click to select one, right click to delete it.
- `F` says whether the ninja has to stand there, `U` makes the stop a mere guide for the planner.
- `P` plans it. If a stop cannot be reached, it turns red and the view goes there.
- `R` or `Esc` goes back to the tiles.

The planner jumps off springs, waits for moving platforms, rides them and keeps out of saws and flames. It finds the way sooner with a stop on the spring or the platform itself. A stop that a platform comes through is one to stand in: the ninja boards it there and waits for the next one.

## Levels

![The campaign, with the picture of every level](media/editor/levels.jpg)

`Cmd O` opens the campaign. A card copies its level or moves it to another place in the campaign: a click puts it after a level, `Shift` click before it, and the levels after it move along. `PgUp` and `PgDn` go to the level before and after, each with its own undo.

`Cmd N` starts a new level in the world you pick. It is a draft with a name until you give it a place in the campaign; then it gets its number, the other levels of the chapter keep their lines of the story, and the Checks tab says what the new one still lacks. "Suggest" sets medal times that fit its planned run. Read [story.md](story.md) before you name it and [vibe.md](vibe.md) before you build it. Drafts are not part of the packed game.

The Level tab has the rest: name, story, the line on the level card, medal times, sky and clouds, what is in it, and the idea behind the level, for whoever works on it next.

## Nothing Gets Lost

- Every change can be undone, with `Cmd Z`, one level at a time.
- While a mouse button is down in the level, keys that would change it wait until you let go. `Esc` takes back what the button did.
- What is not saved is kept aside every few seconds, of every open level, with the words of its hints and its name and story. After a crash the editor offers it again, new drafts too: a yellow dot marks them in the campaign.
- If a file changes on the disk while it is open, by a pull or by another program, the editor takes the change over. If you changed the level too, it asks, and saves nothing until you answered.
- `Esc` closes one thing after the other. On an empty screen, twice saves and quits.

## For Programs

A maze from a seed or thirty pillars at a rhythm are easier to write than to draw. Code changes the same map file and loses nothing of what was drawn:

```python
from tools.worlds.builder import Level

lv = Level.open(26)
lv.rect(410, 60, 430, 80)
lv.save()                     # checked, then written back
```

```bash
python -m tools.editor.jobs ready 26    # what Cmd R does
python -m tools.worlds.lint 26          # only the checks
```

`python -m tools.worlds.craft try 26` does more: it plans the way, plays it in the game and shows it in pictures. What makes a level good and how to build a whole one that way is in [level-design.md](level-design.md).

An editor that has the level open shows the change at once. A part that is worth keeping becomes an element for everybody: a function with `@element(...)` in `tools/worlds/elements.py`. The map format is described in `scripts/map_format.py`, the parts of the editor in `tools/editor/__init__.py`.
