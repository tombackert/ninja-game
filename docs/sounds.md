# Sounds

Every sound in the game, when it plays, why it is there and what it is made of. A sound that gives the player nothing has no place in the game, so each one has to answer the same question: what would the player miss without it? Read this page before you add, change or remove a sound, and keep it up to date: `tests/test_audio_service.py` fails when a sound is missing here. The character that every sound has to serve is described in [vibe.md](vibe.md).

## How a Sound Should Be

These rules come from listening to every sound one by one (see [Decisions](#decisions)).

1. **It tells the player something.** That a key press counted, that a second jump is used up, that a shot is coming. The reason is in the tables below.
2. **It belongs to a pixel ninja.** Real recordings give a sound its body, but a sound can be too real: a film gunshot does not fit a ninja drawn with a few dozen pixels. Where a recording says "film", the voices of an old console lead (`pulse`, `triangle` and `static` in `tools/gen_sfx.py`) and the recording stays behind them.
3. **It is not evil.** The mood is an adventure. Dark, dull or cruel sounds are out, also for the boss: he is freed, not killed ([story](story.md)).
4. **It sits where it matters.** What warns or rewards is louder than what repeats all the time. Loudness is set in `TARGET_DB`, never in the recording.
5. **What repeats must not annoy.** Sounds heard over and over come in several takes, are short and rather quiet.
6. **Good and bad news never sound alike.** Two moments the player has to tell apart need two sounds, best of a different kind: a blow that lands is a short crack, the ninja's own damage a voice that sinks.

## Working on a Sound

1. Change its function in `tools/gen_sfx.py` (recordings: `tools/sounds/`, licences: `data/sfx/CREDITS.md`).
2. `python tools/gen_sfx.py`, then `python tools/gen_sfx.py balance` and copy the values that changed into `BASE_VOLUME` in `scripts/audio_service.py`.
3. Update its row here. If someone rejected the version before, add a line to [Decisions](#decisions) with the reason.
4. Let a person listen before it is merged. Measurements find mistakes, only an ear finds out whether a sound fits.

How the game plays sounds is described in [architecture.md](architecture.md) (Audio Service). A number in brackets is how many takes a sound has; the game picks another one each time.

## Moving

| Sound | When | Why it is there | Made of |
| --- | --- | --- | --- |
| `step_grass` (5) | Running on grass, in the very picture in which a foot comes down | Heard more often than any other sound. Gives the ninja weight, says that he is on the ground and how fast he runs | Steps on grass and carpet, a little fine gravel |
| `step_stone` (5) | Running on stone and on every ground without a sound of its own | The ground changes in the middle of a level. The harder sound lets the player hear it and sets walls apart from islands | Steps on concrete, a soft sole, a little room |
| `step_sand` (5) | Running in the desert, on Mars and on reefs | Two whole chapters are sand. Without it the ninja would run on concrete there | Steps in fine gravel, a soft sole |
| `step_wood` (5) | Running on wrecks, item blocks and the boards of the shrine hall | Hall and wrecks are plainly made of wood, stone does not fit the picture | Steps on floorboards |
| `jump` (4) | Every jump off the ground | Jumping is what the game is about. Confirms at once that the key press counted | Cloth, a short rush of air, the push of a soft sole |
| `double_jump` (3) | The second jump, the somersault | Says that the jump in the air is used up. Brighter than the first one and flutters twice, like the somersault | A rush of air, two flaps of a wing as cloth |
| `wall_jump` (3) | Pushing off a wall | Wall jumps follow each other quickly. The kick confirms every single one and gives the climb its beat | A step on concrete, gravel, a rush of air |
| `land` (3) | Landing, the louder the deeper the fall; quietly also when rolling and when letters touch down on the results screen | Ends the jump and says that the next one is possible. The loudness tells how deep the fall was | Two feet on grass, one just after the other, a soft low thud |
| `dash` (3) | The dash | Escape and attack at once, over in a moment. The rush of air makes the speed felt | A rush of air, a snap of cloth, a push |
| `wall_slide` | As long as the ninja slides down a wall, the faster the louder | Says that he holds on to the wall and can jump off now. Never stops while sliding, therefore very quiet | Many short grains of rubbing cloth and wood, fine grit |

## Water

| Sound | When | Why it is there | Made of |
| --- | --- | --- | --- |
| `splash` | Diving in | Other rules hold under water: the ninja swims and the air runs out. Marks that moment | Two splashes, a soft thud, bubbles |
| `swim` (3) | Every stroke | Under water the stroke is what the jump is on land. Says that it counted | Moving water, tuned down |
| `breath_low` | With four and with two seconds of air left | Saves lives. A swimmer looks at the way, not at the display, so the warning has to be heard | Two notes on a vibraphone, bubbles |

## Fighting

| Sound | When | Why it is there | Made of |
| --- | --- | --- | --- |
| `sword` (3) | Every slash, also in Shadow Duel | The weapon of a ninja needs a sound of its own, also when it hits nothing | A sharp rush of air, thin steel |
| `throw` (3) | Throwing stars: the ninja's, those of throwing enemies and of the Gatekeeper | Tells a star from a bullet. Stars fly in an arc, bullets straight, so the player dodges in another way | Two quick rushes of air, the second one flutters like a spinning star |
| `shoot` (3) | Gun and rifle, and enemies with guns | Bullets are small and fast. Says that one is on its way, also from outside the picture | A console's noise that darkens as it dies, a short kick, a hint of a recorded shot |
| `grapple` | The hook finds hold | The hook carries the ninja over an abyss. The click of metal says that it holds | A rush of air, a chain, a blow on metal |
| `hit` (3) | The blow lands on somebody else: an enemy falls, or another ninja is hit online or in Shadow Duel. Several enemies in a row climb in pitch | The answer to every attack. The climb rewards a quick streak without a look at numbers | A console's falling bass and a crackle, a real punch behind them |
| `hurt` (3) | The ninja himself is hit, also when a shield or a power-up takes the damage | The player must know without a look at the hearts that he was the one who got hit. A voice that sinks can not be taken for the short crack of a blow that lands. Only ever his own: another ninja's damage is a `hit` | A console's voice that gives way in two steps, a soft thud |
| `stomp` (3) | Landing on an enemy's head (climbs in a streak), and the medal on the results screen | The stomp throws the ninja up again. The bouncing sound says both: a hit, and on we go | A soft thud, a pop, a rush of air |
| `blade` | A hit on the Gatekeeper, a sword that turns a bullet back, two blades meeting in Shadow Duel | Parrying is the hardest trick in the game and deserves a sound that is known at once | Blows on metal, drawn knives, a little room |

## Progress

| Sound | When | Why it is there | Made of |
| --- | --- | --- | --- |
| `coin` | Every coin. Quickly one after the other they climb a scale | Coins show the way and pay for the gear. The scale turns a row of them into a small success | Celesta and glockenspiel, a fine click of metal |
| `collect` | Getting a weapon or gear | The ninja can do something new. More than a coin, and it should sound like more | Four notes up a harp, a glitter |
| `heart` | Picking up a heart | One more life changes how bravely someone plays. The warm chord stands apart from coin and find | Vibraphone and harp, a chord note by note |
| `checkpoint` | The banner opens; also the Super Star, and a medal or a new best time on the results screen | From here the ninja starts again. The player has to notice it, also at full speed | A snapping cloth, tubular bells, a koto |
| `level_clear` | The goal of a level, a win in Shadow Duel | The greatest moment of every level, and the only effect that may have a little tune | Koto, taiko, shakuhachi, glockenspiel |
| `death` | The ninja falls into the void, runs out of air or takes the last hit | Says without doubt that this attempt is over. Short, because it is heard often while practising | Taiko, a shamisen string that gives, a flute breathing out |

## World and Enemies

| Sound | When | Why it is there | Made of |
| --- | --- | --- | --- |
| `spring` | A war drum throws the ninja or an enemy close by | Throws higher than any jump. The note bends up, which explains why the ninja flies and sets it apart from the deep `taiko` | A small drum whose skin tightens, the slap of a stick, a console's rising voice, a rush of air |
| `crumble` (2) | A block gives way underfoot | A warning: get off. Whoever runs looks ahead and not at the crack below | Breaking ground, trickling stones |
| `enemy_telegraph` | About 0.3 seconds before an enemy close by shoots or throws | Makes shots fair. The player can dodge without having the shooter in view | A drawn knife, a catch that clicks shut |
| `enemy_hop` (3) | A hopping enemy close by leaps | Says that something is coming before it is in the picture. Quiet, because frogs leap all the time | Frogs, a soft pat |

## Menus

| Sound | When | Why it is there | Made of |
| --- | --- | --- | --- |
| `menu_move` | Every step through a menu | Confirms each step with keys and controller. Short and quiet, so that quick browsing does not annoy | A wood block, a tap on wood |
| `menu_select` | Choosing or buying | Two notes up mean yes. Says that the choice arrived, also when something has to load | Two notes of a koto, a tap on wood |
| `menu_back` | Leaving a menu, cancelling | The opposite of choosing: two notes down. Together they explain the menu without reading | Two notes of a koto, a tap on wood |

## The Gatekeeper

| Sound | When | Why it is there | Made of |
| --- | --- | --- | --- |
| `boss_roar` | Start of the fight, before the ghost fire, at each new phase | Says who lives here. In the fight also a signal: he changes what he does | Three animal voices, tuned down, in the hall |
| `boss_leap` | He leaps | A shockwave follows. Says that the ninja has to jump in a moment | Wood, a low groan, a rush of air |
| `boss_slam` | He lands, his club comes down, he runs into the wall | In this moment the shockwave starts, or he is dazed. Both have to be noticed on the spot | Heavy blows on wood and ground, a large drum |
| `boss_charge` | He storms through the hall | His fastest attack. The growl gives the moment to react | A low rising growl, a heavy rush of air |
| `boss_hurt` | Every hit but the last | He takes only six, each is a small victory and has to be heard as one | A blow, a metal plate, a cry |
| `boss_defeat` | The last hit, until he lies on the floor | The end of the first chapter, told the way old arcades let a boss go: his strength bursts out of him while he sinks, then the big blast when he hits the floor | Small console blasts all over him, a voice that sinks, a big blast with a taiko, two koto notes |
| `gate` | The gate falls behind the ninja and opens after the fight | Says that there is no way back, and later that the way is free | Sliding wood, a chain, a heavy metal plate, a closing door |
| `taiko` | The lanterns light up before the fight and turn in the last phase | Each beat lights a lantern. Builds up the tension | A taiko and a low drum |
| `bell` | Once, when he is beaten and vanishes | Brings calm after the loudest fight of the chapter | A recorded strike; the long ring is computed like that of a temple bell |
| `ghost_fire` | The flames leap out of the floor | From now on they burn. Says exactly when they are there | A burst of fire, a moaning hum, a match |
| `smoke` | The ninja dashes through his charge and he only hits a log | The classic trick of a ninja. It rarely works out and should feel like magic | A dull burst of fire as smoke, falling wood |

## Places

They loop for as long as the ninja is there. Without them the music would stand in an empty room.

| Sound | When | Why it is there | Made of |
| --- | --- | --- | --- |
| `ambience_sky` | Sky Islands and Shadow Duel | A mild wind and far birds say: high up, in the open | Birds and leaves on shaped noise |
| `ambience_cave` | Caves | A cave lives on silence. Single drops with a long echo make it large and damp | Drops of water in a long echo |
| `ambience_desert` | Deserts | Dry gusts and running sand set it apart from the mild wind of the islands | Shaped noise (no free recording fitted) |
| `ambience_mars` | Mars | Thin wind and a hum in the ground make it strange. It must not be a second desert | An eerie hum, tuned down, on shaped noise |
| `ambience_lagoon` | Lagoon, above water | Waves and gulls say sea before the water is in the picture | Waves and gulls |
| `ambience_deep` | Deep sea, above water | A long drone and single bubbles make the depth heavy, as fits the last chapter | A hum tuned far down, bubbles, shaped noise |
| `ambience_jungle` | Jungle | Water falls far away, insects breathe in the leaves and something large calls across the valley: warm, high and full of life that is not in the picture | Birds, partly tuned down until they are big, frogs, leaves and a drop on shaped noise |
| `ambience_underwater` | Head under water; the music turns dull as well | The change reminds the player that the air is running out | Flowing water, bubbles, and under them a dark, even rush that goes slowly round the head |

## Music

Synthesized by `tools/gen_audio.py`. Worlds with water also have a muffled version of their track for diving.

| Sound | When | Why it is there | Made of |
| --- | --- | --- | --- |
| `music_menu` | Main menu | The first impression of the game, before the first key is pressed | Synthesized |
| `music_sky` | Sky Islands | Every world has a piece of its own, so the player knows the place at once | Synthesized |
| `music_cave` | Caves | Sets the narrow, dark cave apart from the open sky | Synthesized |
| `music_desert` | Deserts | Carries the character of the desert through its whole chapter | Synthesized |
| `music_mars` | Mars | Carries the strange mood that picture and ambience set | Synthesized |
| `music_sea` | Lagoon | Goes along with diving and coming up | Synthesized |
| `music_deep` | Deep sea | Sets the dark depth apart from the sunny lagoon | Synthesized |
| `music_jungle` | Jungle | Two marimbas that fill each other's gaps sound like a wood where everything grows into everything, and the flute above them climbs like the ninja | Synthesized |
| `music_finale` | The last level of a chapter, from Olympus Mons on | Says that everything is at stake now | Synthesized |
| `music_boss` | The fight against the Gatekeeper | Gives the fight its pace and lifts it out of the normal level | Synthesized |

## Decisions

What was decided by ear, and why, newest first. As of 28 December 2026 all 45 effects, eight ambiences and ten pieces of music are accepted.

**28 December 2026, the jungle.** `ambience_jungle` and `music_jungle` were accepted as part of the whole new world, after playing in it. Nothing was said about the sound of either, so listen to them once more when the jungle gets a place in the campaign.

**28 December 2026.** The steel spring became a war drum in the picture, so its sound had to change too.

| Sound | What was decided | What changed |
| --- | --- | --- |
| `spring` | The version with one stroke is the better one of two | The boing of a steel spring became a drum whose note bends up |

**26 December 2026, third round.** The last three sounds were accepted, and with them the whole set.

| Sound | What was decided |
| --- | --- |
| `hit` | Accepted unchanged, now that it only stands for a blow that lands on somebody else |
| `hurt` | Accepted in the version that gives way in two steps |
| `ambience_underwater` | Accepted in the version in which the dark rush lies quietly under current and bubbles |

**26 December 2026, second round.** The five sounds that had gone back were heard again, three of them in two versions.

| Sound | What was decided | What changed |
| --- | --- | --- |
| `shoot`, `menu_select` | Accepted as they were changed in the first round | Nothing |
| `boss_defeat` | The version from the arcade is the better one | Small blasts and a sinking voice took the place of the cry and the scale |
| `hit` | The version with the console's falling bass is the better one, but the ninja's own damage must sound different from a beaten enemy | `hit` stays and belongs to others only. The ninja's own damage got a sound of its own, `hurt` |
| `ambience_underwater` | The hiss does not sound like being under water. Meant was the rush of the version before all this | The hiss (180 to 900 Hz) is gone. The dark rush of the old version (40 to 260 Hz, a little up to 540 Hz) is back, built the same way, under the new current and bubbles |

**26 December 2026, every sound heard one by one.** All 51 effects and ambiences were new. 46 were accepted as they were, and so was the unchanged music. Five went back:

| Sound | What was wrong | What changed |
| --- | --- | --- |
| `hit` | Too evil, should be more like a pixel ninja game | The low fist blows led the sound. Now a console's falling bass and crackle lead, the fist only gives it a body, and it is shorter. The Gatekeeper's `boss_hurt` keeps the old blow, it was accepted |
| `shoot` | Too real, should be more like a pixel ninja game | A film gunshot with a long tail became a console's noise with a short kick, half as long |
| `boss_defeat` | A bit too dull and evil, should be more like a pixel ninja game | Most of it lay below 150 Hz. The sinking roars became a short cry and a scale running down, his two falls sound brighter, and two koto notes end it |
| `menu_select` | A touch too high | Four semitones lower |
| `ambience_underwater` | Good, but a soft hiss like the one before is missing | A quiet, steady hiss of water lies over it |

**25 December 2026, new sounds for the whole game.** The effects before were synthesized and sounded cheap, above all the footsteps.

- Steps came every 25 ticks while the feet land every 16. They now belong to the two pictures of the run in which a foot comes down.
- Several things shared one sound. Sword, throwing stars, grapple hook, steps on wood and the Gatekeeper's leap got their own, and a parry in Shadow Duel no longer sounds like a checkpoint.
- Sounds heard often got several takes. Before, one file was bent up and down in pitch.
- The music stayed.

## Versions Not Taken

Where a sound was open, two versions were made and one was chosen. These are the others, so nobody has to try them again without knowing.

| Sound | The version that was not taken |
| --- | --- |
| `hit` | A pop upwards, a tap on wood and a quick blade. More playful, and close to `stomp` |
| `hurt` | Two notes in quick turn that sink together, as if the ninja was shaken |
| `shoot` | A classic "pew" with a falling tone. More of a laser than a gun |
| `spring` | Two strokes: the skin gives way deep down, then throws back higher. The stroke that counts comes a moment after the ninja has left the drum |
| `boss_defeat` | A short cry, his strength running down a scale, two falls on wood and two koto notes |
| `ambience_underwater` | The dark rush in the lead, current and bubbles quieter behind it |

## Open Points

- `boss_hurt` always plays together with `blade`. Check both when one of them changes.
- Flame jets and saw blades make no sound.
- The set was accepted before [vibe.md](vibe.md) was written. That page asks for few sounds, with the strike as the clearest of them, and for no streaks. Measure the climb of `hit` and `stomp` and the loudness of `dash` against it when they are next changed.
