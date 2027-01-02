# The Story

What the game tells, and how much of it is fixed. The story is vague on purpose: a level can be rebuilt, moved or thrown away, a world, a boss or a skin can be added, and nothing here has to change. Read this page before you write words a player reads or invent a level, a boss or a skin. The character of the game, against which everything is measured: [vibe.md](vibe.md).

## The Story

A dragon once flew through the dark, and where it passed, worlds were left behind. Its path still joins them: the **Dragon Road**, from the islands above the clouds to the floor of the deepest sea, and on from there.

The **Dragon Scroll** is the key to that road. It opens the gates between the worlds. The **Wind Clan** kept it safe above the clouds, until one night the **Red Clan** came with fire and took it.

Only the youngest ninja was left. With the wind and a red headband, and nothing else, the ninja follows the thieves down the road, world after world.

At the gates stand the **guardians**. No thief ever got past them, but the Red Clan has bound them with its seal, and now they bar the way to the one they should let through. The ninja does not come to kill them. The fight breaks the seal, the guardian is free, and the gate opens.

And the ninja does not stay alone. The road is full of others who have lost something: a clan, a king, a gate, a purpose. They come along, one after the other.

They say the road ends on the floor of the deepest sea, where the dragon lies. The tracks of the thieves lead on. There stands a gate that not even the white fox has seen, and behind it the road runs on, from land to land, farther than anybody can see.

The last of the Wind Clan set out alone. Whoever stands at that gate is the first of a new clan.

**In one sentence:** The last ninja of a clan follows a stolen scroll from world to world, and is not the last any more.

**The story has no end.** The game keeps growing, and the road with it: behind the last world there is always one more gate. The scroll stays one step ahead, and nothing in the game says that it is over.

## What Is Fixed

1. The Dragon Road joins all worlds. The Dragon Scroll opens its gates.
2. The Wind Clan guarded the scroll, the Red Clan stole it.
3. The ninja is the youngest and the last of the Wind Clan.
4. A world ends at a gate, a gate has a guardian, and the guardian is under the Red Clan's seal. A beaten guardian is freed, never killed.
5. Whoever joins the ninja on the road belongs to the new clan. That is what a skin is.
6. The road has no end. After the last world there is always another gate, and the scroll is still ahead.

Everything else is open and may change with the game.

## What Stays Open

The game may hint at these, but does not answer them. They are room for later.

- Why does a ninja of the Wind Clan wear a red headband?
- Who leads the Red Clan, and what do they want from the dragon?
- Is the dragon dead, or does it sleep?
- Who built the old things on Mars and in the desert?
- What does the white fox know?
- What did the thieves read aloud in the deep, and what listened?
- Who opens gates that even the fox has never seen?

## The Worlds

The road starts in the light and leads down, out and back in time: the farther it goes, the older the worlds, as far as the deepest sea. What comes after that nobody has seen yet, so a new world is free to be anything. Chapters are defined in [campaign.md](campaign.md); this is only what each one means.

| World | What it means on the road | Who joins here | Its guardian |
| --- | --- | --- | --- |
| Sky Islands | Home, and the first trail | The white fox is seen for the first time | **The Gatekeeper**, an oni with an iron club (in the game) |
| Underground | The first time without wind | Crystal | **The Stonebound**, the rock itself, grown around its gate (in the game) |
| Fire Mountain | The sky again, but in the evening, and the mountain at its end burns | Homura, Oni | **The Ember Keeper**, the smith of the volcano, whose hammer the seal swings (in the game). The Red Clan's fire was once stolen from this hearth |
| The Sea | The road goes under | Shadow | **The Tidebound**, a crab who wears the face of her drowned captain and keeps his anchor. The seal drums the tide through her (in the game) |
| The Desert of Kings | Older than any clan | Shogun | **The Stone King**, too large for his own hall. The seal sits on his crown and makes him guard a gate that was his (in the game) |
| Ancient Mars | Someone was here before everybody | Chrome | **The Lamplighter**, a machine that still lights the Beacon for ships that never come. The seal makes it burn whoever comes instead (in the game) |
| The Deep Sea | Where the road began, and where they say it ends | Kitsune | **The Red Shadow**, no seal. One of the Red Clan who stands there of their own will, and falls back through the gate (in the game) |

Built, but without a place on the road yet, so no level of the campaign plays there and no line speaks of it. It can be chosen in the [level editor](level-editor.md) for drafts:

| World | What it means on the road | Who joins here | Its guardian |
| --- | --- | --- | --- |
| The Jungle | The road is overgrown. Somebody carved faces into every wall here, and by now they all look out of the leaves | Open | **The Temple Serpent**, who lives in the temple's walls. Her back carried many over the venom; the seal on her brow tells her to bite (built, in the draft `serpent`) |

The ideas are suggestions. A guardian's name, shape and moves are free, only the role is fixed.

## The Companions

Every skin is somebody from the road. Its text in the shop (`SKIN_DEFS` in `scripts/collectableManager.py`) says in one or two sentences what they lost or left behind; the look speaks for itself. One line on a level card brings them into the campaign. The shop sells its skins from the start, so no text says that you meet somebody for the first time.

| Skin | Who they are |
| --- | --- |
| Ninja | The youngest of the Wind Clan, and the last |
| Homura | Carried the Red Clan's fire and turned away from them |
| Shogun | Guarded a king long gone |
| Chrome | Built by nobody knows whom, and woke up as the ninja walked by |
| Crystal | Grew in the dark, towards the light |
| Shadow | Sent by the Red Clan to stop the ninja, and chose to walk along |
| Oni | A guardian whose gate fell long ago |
| Kitsune | A fox spirit, older than the road. Knows every gate and will not tell, until there is one she does not know |

Some are not for sale (`won` in `SKIN_DEFS`), they have to be won: all gold medals of their world, and all of the campaign for the golden headband (`scripts/companions.py`). They walk ahead of the ninja, and only who is fast enough catches up. Until then the level select shows an outline and says "somebody", never who. Each of them has the ninja's own body, one found thing on the head and at most one thing in the wind:

| Skin | Who they are |
| --- | --- |
| Pilot | Lost her machine to the clouds |
| Miner | Dug so deep that he lost the way up |
| Climber | Reached the top and saw a higher one |
| Diver | Looks for the ship that sank without him |
| Nomad | Lost his caravan in the sand |
| Astronaut | Forgot which star is home |
| The First | Nobody else: the ninja, once the last of the old clan is the first of the new one and the headband has turned to gold |

## Everything Else

| In the game | In the story |
| --- | --- |
| Enemies | The Red Clan's people, and whoever follows its banner |
| Dash | The wind: what the Wind Clan taught |
| Flag, checkpoint | The banners of the clan. Where one flies, the road remembers you |
| Ghost of your best run | Yourself, yesterday |
| Shadow Duel | How the clan has always trained: against a shadow |
| Friends online | The new clan |

## Rules for Words in the Game

- **Tell the world, not the map.** No line may depend on a bridge, a tower or an enemy of one level.
- **No numbers.** Not how many worlds, gates, guardians or companions there are, nor how long ago.
- **One line is enough.** A level card has room for about 60 letters, a picture for about 75. Everything can be skipped, and nobody has to read it to play.
- **Ask more than you answer.** See the open questions above.
- **No blood, and nobody dies.** Seals break, guardians are freed, thieves run away.
- **Speak to the player as "you".** Whoever plays may wear any skin.

## Adding Something

- **A level:** one more line for its chapter, `story.chapter_<n>.<place>` in `data/strings.json`; `tests/test_story.py` says which one is missing. The lines belong to a place in the chapter, not to a map (`level_line` in `scripts/story.py`), so moving or rebuilding a level changes nothing.
- **A world:** another stretch of the Dragon Road, with a line for each of its levels. If it goes between two others, the lines of the chapters after it move up a number. The way into the next world is a scene of two pictures after the chapter's last level: its name in `AFTER_CHAPTER` and `SCENES` (`scripts/states/story.py`), its words as `story.<scene>.<picture>`, its pictures in `tools/gen_road_art.py`. The first picture shows the clan with whoever joined in the world it leaves, the second one the gate to the next world, and somewhere ahead the white fox.
- **A world after the last one:** the same, and the open road moves behind it by itself (`OPEN_END`). The way out of what was the last world until then (`fox`) has one picture so far and gets its second one, the gate to the new world. Players who saw only the first part are shown the whole way as they start it.
- **A boss:** the guardian of that world's gate. It wears the Red Clan's seal, speaks before the fight and is free after it. Its level gets the line `story.chapter_<n>.end`. The scene after the chapter then follows the fight by itself; a picture of the freed guardian can go in front, as in `gate_open`. No boss ends the story, not even the one of the last world.
- **A skin:** somebody who lost or left something and joins the ninja. Two short sentences in the shop, and if it fits, a line in the world they come from. One that has to be won names its world in `won` and gets the line `levels.ahead.<attr>` in `data/strings.json`.

## Where It Is Told Today

- **Pictures** before the first level and on the way from every world into the next, two each (`scripts/states/story.py`). With every world one more companion walks along, there is always a gate, and the white fox is always somewhere ahead. The music of the next world comes in with the first picture
- **The open road** after the last level: the white fox walks along from here on, and before the clan stands a gate that not even she knows
- **A line on every level card**, from the first level to the last. Between the lines about each world runs the chase: what the thieves were looking for and how close they are
- **Conversations** with the guardians (`scripts/story.py`)
- **The shop:** every skin's text
- **The level select:** who walks ahead in a world, until all its gold medals are won

Not in the game yet: the other guardians.
