# Campaign Overview

Every level of the campaign with its name, its place in the story and what the player does there. The tables come from `data/levels.json`, where the menus and the HUD read the names, too: change a level there (or in the level editor, which also writes this page) and run `python -m tools.campaign docs`. Map files, saves, replays and best times keep the numbers.

## Campaign Order

The order the levels are played in is the order `data/levels.json` lists them, not their ids: the level menu, the next level after the flag, unlocking and the chapter numbers on the level card all follow that file (`scripts/level_info.campaign_order`, `scripts/level_cache.list_levels`). A level's id never changes, because map files, saves, best times, replays, plans, thumbnails and trailer runs are keyed by it. A new level takes the next free id and goes wherever it fits. Change the order with `python -m tools.campaign`:

```bash
python -m tools.campaign                      # the order, numbered
python -m tools.campaign move 41 --after 0    # play level 41 right after level 0
python -m tools.campaign add 43 --name "Name" --setting "Story" --gameplay "What the player does" --before 9
python -m tools.campaign check                # every map listed once, every listed level has a map
python -m tools.campaign docs                 # write the tables of this page
```

`tests/test_campaign.py` runs the check and compares this page, so a map that is missing from the campaign or a page out of step fails the tests. The tables below are in campaign order; the # column is the id.

Each level has a preview in the level menu, `data/thumbnails/levels/<id>.png`, rendered by `python tools/thumbnails.py [ids]`: a 320x180 frame of the real game from the first 30% of the run, chosen for the most to see (or picked by hand: `preview` in the level's map), so the finale stays unseen. Locked levels show it as well, under a padlock.

Every level is drawn in the [level editor](level-editor.md); its map, `data/maps/<id>.json`, is its only source. The idea behind a level is told in full in its map (`about`), its named stretches and the notes on them are shown on the map in the editor. The first levels show control hints in a panel at the bottom of the screen where a move or an enemy kind first appears (`map_data.hints`, scripts/hints.py); the keys in them are the player's own key bindings.

## The Story in Short

The youngest and last ninja of the Wind Clan follows the stolen Dragon Scroll down the Dragon Road, through every world, and does not stay alone on the way. What is fixed in this story, what stays open on purpose, and who the guardians and the skins are: [story.md](story.md).

The road starts on the floating islands over the clouds and leads down into the caves beneath them. When it comes up again it is evening, and at the end of the sky a mountain burns: the smith of its fire guards the gate there. Then the road goes under the sea. Three journeys follow, each deeper into the past: a desert full of the monuments of forgotten kings, Mars and the traces of whoever was there before us, and the sea floor, where the bones of the leviathan lie. There the campaign stops for now, but not the road: after the last level the story stays open.

<!-- chapters: written by `python -m tools.campaign docs` -->

| Chapter | Levels | World | Arc |
| --- | --- | --- | --- |
| 1 | 0, 41, 1-7, 42 | Sky islands | Learn to move on islands over the clouds, then find the way through ever larger island courses; ends with the oni who guards the way underground |
| 2 | 9, 12, 49, 10, 44 | Underground | The islands' roots: three great caves, an open shaft of saws and fire and the rock grown around their gate |
| 3 | 11, 13, 17, 8, 45 | Sky islands at sunset | Ruins, a tower and a fortress in the evening sky, with a burning mountain on the horizon; ends at the smithy on its crater |
| 4 | 21-25, 46 | The sea | Learn to swim, breathe and ride currents; from the lagoon to the abyss, and up again to the tide's own gate |
| 5 | 14, 26, 28-30, 47 | The desert of kings | From the pyramid in the dunes to a buried civilisation: up to the crown of the Colossus, then before the king who sits under the sand |
| 6 | 18, 20, 31-35, 48 | Ancient Mars | Through caverns under the crust and up the highest volcano to structures nobody can explain: to the top of the Beacon, then before the one who still lights its lamp |
| 7 | 37-40, 43 | The deep sea | From the whirlpool down to the leviathan and the deepest gate; the open road lies beyond |

<!-- /chapters -->

## Levels

Hazards are placed only where the setting explains them. Steel spikes are traps or broken metal in ruins, castles, tombs, temples, mines and wrecks. Flame jets are volcanic vents, old traps and machine exhausts, and hydrothermal vents in the deep sea. Crumbling clay blocks are loose stones, crates, rotten wood, weathered sandstone and broken bridge pieces. The sky and cave levels 2-10 have crumbling blocks only, and levels 41 and 1 have no hazards. Level 0, the tutorial, has one of each on purpose: it shows everything the campaign asks for (`tests/test_training_grounds.py`).

<!-- levels: written by `python -m tools.campaign docs` -->

### Chapter 1: Sky Islands (0, 41, 1-7, 42)

| # | Name | Story setting | Gameplay |
| --- | --- | --- | --- |
| 0 | Training Grounds | A quiet island in the clouds, where the ninja learns to move | The tutorial: everything the campaign asks for, once, on three floors that fold back over each other. Below, the moves: run, jump, wall slide, wall-jump, dash and roll. In the middle, a lift, a moving platform, spikes, a giant shuriken, crumbling blocks, a flame jet, a heart and the checkpoint, then a dive under the rock and a ride up a current. Above, ? blocks and all six enemy kinds, each in an arena seen from a hill first. Every one has its hint, and a shadow shows the hard moves to whoever stays |
| 41 | First Steps | A small island in the clouds, where the journey starts | Run, jump and collect coins on a few grass islands; the first enemies, explained on screen: walkers, and one turret |
| 1 | Island Hop | Islands drift apart over the void | Hops between islands, out to the east and back up over the start to the flag in the west; the way around and the first gunners explained on screen |
| 2 | Broken Bridge | A stone bridge in the sky, broken in the middle | Under its arches to the left, up a tower, over the road to the right and home over what is left of the gallery; the first crumbling blocks and a first ride over the break |
| 3 | The Cliff | A stone cliff hanging under the islands | Ledges along the cliff and islands below it; a fall from the start island lands in a hollow with a way back up |
| 4 | Sky Course | Rock walls standing in the open sky | Wall jumps and coin trails along walls and platforms |
| 5 | The Ramparts | Ruined stone walls float in the clouds | Wall-jump shafts, ramps and platform chains |
| 6 | Cloud Gardens | Overgrown islands with stone towers | A long course mixing climbs, hops and enemies |
| 7 | The Arch | A great arch of floating platforms | Platform arcs, a first small labyrinth |
| 42 | The Last Shrine | An oni guards the way underground (finale) | At dusk along a path of shrine gates to his hall, then the first boss fight, the Gatekeeper (`scripts/boss.py`): six hits in three phases, easiest when he has run into a wall. Single player only (`solo` in `data/levels.json`) |

### Chapter 2: Underground (9, 12, 49, 10, 44)

| # | Name | Story setting | Gameplay |
| --- | --- | --- | --- |
| 9 | Root Caves | Under the islands, earth and stone hold hollow caves | A large cave labyrinth with chambers and tunnels |
| 12 | Deep Caverns | Caves under the mountains | A drop shaft, a low crawlway over pits with spikes (first spikes), a zigzag chimney, a labyrinth, a gauntlet under ceiling spikes |
| 49 | Pauli Special | A shaft of saws and fire, where hardly a floor is left | Up over small stones and lifts, a spring, an open shaft to climb with wall-jumps, a run between flames, a fall past six saws along a trail of coins, a climb between hanging stones and a drop through a gate to the flag |
| 10 | Deep Labyrinth | The heart of the rock | The largest labyrinth in the game, with many enemies |
| 44 | The Heart of Stone | The rock itself grew around the gate underground (finale) | Along cavern shelves to a shrine the mountain has swallowed, then the Stonebound (`scripts/guardians/stone.py`): it calls crystals out of the floor where the ninja stands, and rolls. Crystals are cover and the one thing that stops it: six hits in three phases. Single player only (`solo` in `data/levels.json`) |

### Chapter 3: Fire Mountain (11, 13, 17, 8, 45)

| # | Name | Story setting | Gameplay |
| --- | --- | --- | --- |
| 11 | Sky Ruins | The ruins of a city on the islands, in the light of a burning mountain | Pillar run, a dash chasm, a chimney up a ruined tower, crumbling crates, a ruin labyrinth with flame traps (first flame jets), a fortress under ceiling spikes |
| 13 | Crate Tower | A storehouse tower full of crates | Six storeys, each a different climb up to the hole in the floor above |
| 17 | Sky Fortress | A castle on an island in the sky | Moat, murder holes, battlements, a sky bridge to the floating keep |
| 8 | Sky Labyrinths | The last islands before the mountain, and the largest | Two labyrinths and a long drop to the END island |
| 45 | The Caldera Gate | The smith of the mountain's fire guards the gate (finale) | Over crags on the crater's rim to the smithy over the caldera, then the Ember Keeper (`scripts/guardians/ember.py`): what his hammer hits glows, then burns. Two plates on chains are the cool place, and his hammer stuck in the floor is the opening: six hits in three phases. Single player only (`solo` in `data/levels.json`) |

### Chapter 4: The Sea (21-25, 46)

| # | Name | Story setting | Gameplay |
| --- | --- | --- | --- |
| 21 | Coral Lagoon | A shallow lagoon behind a lighthouse | Learn to swim: wading, diving, a reef tunnel with one breathing hole |
| 22 | Kelp Currents | A kelp sea under rock islands | Currents that carry, geysers, a drain into a flooded cave |
| 23 | Sunken Galleon | A dragon ship, broken in two on the sea floor | Down with the current into the dragon's mouth, over the guns and through the hold from one pocket of air to the next, then up through the cabins and along the last yard to the crow's nest |
| 24 | Undertow Caves | Flooded caves | Breath management in a flooded labyrinth, drains, a geyser shaft |
| 25 | The Abyss | The deepest trench of the sea | A drain to the bottom, a current along the floor, a geyser up the whole depth |
| 46 | The Sunken Arch | The tide guards the gate in a junk she set down keel up (finale) | Over stacks in the surf to a stranded war junk, then the Tidebound (`scripts/guardians/tide.py`): a crab with a drowned captain's face and his anchor. When she drums the water rises, and the fight goes on from three rafts; on her back she is open: six hits in three phases. Single player only (`solo` in `data/levels.json`) |

### Chapter 5: The Desert of Kings (14, 26, 28-30, 47)

| # | Name | Story setting | Gameplay |
| --- | --- | --- | --- |
| 14 | Desert | The edge of the desert: dunes, a canyon, a pyramid | Quicksand, sandstone pillars, a stepped pyramid with a tomb labyrinth |
| 26 | The Buried City | A city the desert swallowed; only roofs and towers stand out of the sand | Wall jumps in narrow alleys, dashes through tower windows, a cistern under the palace |
| 28 | The Sinkhole | One night the desert floor fell in | The first level going down: ledges tucked under overhangs, into the dark |
| 29 | The Hourglass | A monument of the old kings in the shape of an hourglass | Wide chamber, narrow waist, wide chamber, out on to its crown |
| 30 | The Colossus | A king carved out of a mountain, sitting on his throne | Climb him: foot, knee overhang, arm and scepter, shoulder, crown |
| 47 | The Throne of Sand | A king too large for his hall guards the gate (finale) | Over sandstone piers to a buried palace, then the Stone King (`scripts/guardians/king.py`): a giant behind the hall, and the fight is against his hands. When one is stuck in the floor his arm is a stairway to the crown: six hits in three phases. Single player only (`solo` in `data/levels.json`) |

### Chapter 6: Ancient Mars (18, 20, 31-35, 48)

| # | Name | Story setting | Gameplay |
| --- | --- | --- | --- |
| 18 | Mars Caverns | Lava caverns under the Martian crust, where the red sky begins | Stalagmites, a free-standing chimney, a tube labyrinth, lava pits |
| 20 | Olympus Mons | The highest volcano in the solar system | A vertical climb inside the volcano to the caldera |
| 31 | Rift Bridge | A rock bridge over a bottomless rift in the crust | Under the bridge from hook to hook, six crossings |
| 32 | The Geode | A lava bubble lined with crystal under the red plain | Round and round up the inside wall to the hole at the top |
| 33 | The Monolith Field | Black slabs, some hovering; nobody knows who set them up | Climbs between monoliths, through a window, over drifting fragments |
| 34 | The Polar Layers | The ice cap, a million years of ice and dust sheets | Storey by storey up through offset cracks, each storey a new obstacle |
| 35 | The Beacon | A lighthouse for ships nobody has seen | Up the tower, outside along its antenna mast, to the lamp |
| 48 | The Beacon Lamp | Over a harbour without a sea somebody still tends the lamp (finale) | Over piers of red rock to the lamp room, then the Lamplighter (`scripts/guardians/lamp.py`): a monk of clockwork who steers the great lamp. Only the shadow of a pillar is safe from its light, and when it goes out he is open: six hits in three phases. Single player only (`solo` in `data/levels.json`) |

### Chapter 7: The Deep Sea (37-40, 43)

| # | Name | Story setting | Gameplay |
| --- | --- | --- | --- |
| 37 | The Whirlpool | Two tides meet and the sea never stops turning | Ride eddies, break out at the right moment |
| 38 | Kelp Forest | Kelp on rock pillars under the cliffs | Current lanes up and down, gaps in the trunks, little air |
| 39 | The Drowned City | A coastal town that sank into a cave under the sea | Air only in the attics; alleys with currents, up the bell tower |
| 40 | The Leviathan's Bones | The skeleton of a sea monster in the trench | Through the ribcage, air under the spine, out through the skull's teeth |
| 43 | The Deepest Gate | A warrior of the Red Clan waits before the deepest gate (finale) | Along quiet trench stones to the sunken shrine before the deepest gate, then the Red Shadow (`scripts/guardians/shadow.py`): one line, one cut, three phases; a trained net picks his next attack. Single player only (`solo` in `data/levels.json`) |

<!-- /levels -->
