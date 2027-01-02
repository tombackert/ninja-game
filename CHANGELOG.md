# Changelog

All notable releases of **Ninja Game**. Detailed release notes live in [`docs/release-notes/`](docs/release-notes/) and automatically feed [GitHub Releases](https://github.com/tombackert/ninja-game/releases) and the [changelog website](https://tombackert.github.io/ninja-game/).

## [Unreleased]

- **The camera falls with you:** In a long fall the ninja used to drop out of the picture, and you steered blind. Now it drops first, as before, and a moment later the camera is with it and keeps it in the middle, so you see what comes from below and can steer towards it. A landing gives a little before the picture is still. Jumps look as they did. The same goes for a spring or a drum that throws you up fast.
- **Fish in the sea:** Small shoals now hang in the open water of the sea levels, close to your way. Swim through one and it parts before you; dash, and the whole shoal is gone in a blink, until it is quiet again and the fish find each other. They are company, never in the way.
- **Broken Bridge has its bridge back:** The fourth level is now a stone bridge over the clouds, with round arches, a red railing and two towers, overgrown with grass and cherry trees, and it is broken in the middle. You start under the break, run left beneath the arches, climb the tower and come back over the road: loose stones, gaps, a ride across the break and over the gatehouse. A lift takes you up the second tower, and the last way home leads over what is left of the gallery. It takes about a minute instead of ten seconds, so it has new medal times, and your ghost there starts over.
- **Sunken Galleon is a whole ship now:** The wreck of Chapter 4 is rebuilt from keel to crow's nest. A dragon ship lies on the sea floor, broken in two, her masts with their torn sails still in the sun. You run along her bowsprit, and then the dragon drinks: a current draws you down into its mouth. From there the way leads over the guns, through the break, past the kelp in the hold and up through the captain's cabin to the last yard. Wherever you swim, trapped air is never far, and whoever falls off the last yard rides a hoist back up. The level is twice as long as before, so it has new medal times, and your ghost there starts over.
- **Every level in its own world, and a mountain that burns:** Chapter 3 no longer mixes all the worlds. *Deep Caverns* now lies underground, *Desert* opens the Desert of Kings, and *Mars Caverns* and *Olympus Mons* open Ancient Mars. Chapter 3 is now *Fire Mountain*, a second way through the sky: *Sky Ruins*, *Crate Tower*, *Sky Fortress*, *Sky Labyrinths* and the fight at the Caldera Gate stand in the setting sun, and behind them a volcano burns. *Mars*, *Sandstone Canyons*, *Jungle Temple*, *Hoodoo Valley* and *Tide Pools* have left the campaign. What you unlocked and your best times stay.
- **A level editor that holds:** Zooming out in a window wider than 16:9 stopped the editor, and nearer the picture was squeezed there, so a tile was not quite where the mouse painted it. Both are fixed, and a playtest has the right shape in every window, too. More ways to lose work are gone: a broken map file no longer opens as an empty level, more than 500 steps of undo no longer count as saved, and Ctrl C in the terminal keeps a copy. Large levels are faster after a stroke and with much selected, and neither levels you opened nor zoom steps fill the memory any more (nor does pulling at the window of the game).
- **A new Training Grounds:** The tutorial is a new level on three floors. It now explains everything the road asks for, one thing at a time and with one line each: every move, every hazard, the war drum, the heart, the ? blocks, swimming, breath and currents, and all six kinds of enemies, each in a place of its own that you see from a hill before you go in. A fall mostly lands you a floor further down. The times for its medals are new (gold 1:15, silver 1:50, bronze 2:30).
- **A shadow that shows you how:** If you stay a moment where the tutorial asks for a wall-jump or a dash, your own shadow makes the move, again and again, until you go on. Whoever knows the move never sees it.
- **Companions keep their feet on the ground:** In levels with water, the companion ahead of you was drawn swimming from start to flag, even on dry land. It now swims only in the water.
- **No way around the best part:** In three levels you could walk over the roof and miss the level itself. In *Mars Caverns* a steep ridge now stands behind the crater, in *The Leviathan's Bones* the reef rises out of the water, and in *Desert* the pyramid has its tip back, so the way leads through the cave, the skeleton and the tomb. The planned ways have not changed.
- **The whole screen on iPhone, whichever way you hold it:** Started from the Home Screen, the game could leave an empty strip beside the picture while the iPhone took itself for upright, or stay at the wrong size after you flipped the phone. It now fills the screen from edge to edge and fits itself again within a moment of every turn.
- **Chase the shadow ahead for gold:** Until you win a level's gold medal, the world's companion now runs ahead of you, dark against the light with gold on its edge. It makes a real run with the same moves as yours and reaches the flag in exactly the gold time, so whatever it does, you can do, too. Where there is time to spare it stops and looks back at you, and at the flag it waits a moment before it moves on. The timer shows how far you are ahead of it or behind it right where you are. Once the companion has joined your clan, it runs in its own colors. Options → Ghost Mode also lets you race it anytime (`GOLD`), your own best (`BEST`) or your previous run (`LAST`).
- **One-key instant restart:** `R` in single player now starts the level over right away, with full lives, a fresh clock and the ghost back at the start: no lost life, no death fade and no trip through a menu. It works in the middle of a fall, in the pause menu, on the game over screen and after the flag. On a controller it is `Create` (PlayStation), `View` (Xbox) or `-` (Switch). Coins and hearts you already took in the level stay yours and do not come back, and a Start Pass counts for every try. Save points move to the touchpad on PlayStation; on other controllers you choose a button for them in Options → Controls.
- **Clean runs behind the menu:** The runs behind the main menu are now played by the real game on today's levels. Before, they followed recordings from older versions of the levels, so the ninja could run through enemies and bullets as if they were not there. Now every strike lands and nothing hits the ninja. The menu shows every world of the campaign, and the runs follow when a level changes or a world is added.
- **The windows of the boss halls without HD graphics:** With HD graphics switched off, and when a boss level was played in the level editor, the window behind the fight stayed black. The land behind it is back.
- **A serpent in the temple walls (draft):** The jungle has its guardian. It does not belong to the campaign yet: open it with `ninja-editor serpent` and press `Return`. The Temple Serpent lives in the walls of a temple full of faces and comes out of four stone mouths. Her mouth bites, but her back carries: you ride her through the hall, jump the waves that run through her tail, and when venom covers the floor, she herself is the bridge to the seal on her brow. At the end she winds herself around you, and only a dash leads out. A trained net picks her next attack, and she remembers what catches you.
- **The Lamplighter over the dry harbour:** Chapter 6 (*Ancient Mars*) now ends with a single-player boss level, *The Beacon Lamp* (level 48). A monk of clockwork still tends the great lamp for ships that never come, and the seal makes him burn whoever comes instead. When he steers the lamp, pillars rise out of the floor, and only their shadow is safe: a small dark ninja who has to hide from the light. He sweeps his ringed staff, lets burning moths out of his lantern, swings it through the hall on a chain and sends the light from mirror to mirror. At the end noon comes, and one shadow is left. When the lamp goes out, he is open. Every chapter now has its boss. A trained net picks his next attack, and he remembers what catches you.
- **The Stone King on his buried throne:** Chapter 5 (*The Desert of Kings*) now ends with a single-player boss level, *The Throne of Sand* (level 47). The king is too large for his own hall: he sits behind it, looks in over the wall, and you fight his hands. They come down as fists, wipe the floor and clap together where you stand. He rolls his crown through the hall, low one way and high the other, and lets the floor run into his open hand with dunes on it. But when a fist is stuck in the floor, his arm is a stairway: climb it, and dash at the crown with the seal. Behind his shoulders lies his city in the desert, with its pyramids and obelisks. A trained net picks his next attack, and he remembers what catches you.
- **The Tidebound under the stranded junk:** Chapter 4 (*The Sea*) now ends with a single-player boss level, *The Sunken Arch* (level 46). A war junk lies keel up over a stone arch, and under it waits a crab with her drowned captain's face and his anchor. When she drums, the sea comes in: three rafts float up, and you stand on them or swim while she hunts from below. Where the water boils she breaks through, and then the sea runs out from under her. She blows strings of bubbles, climbs over the roof and drops on you, hauls herself after her anchor, and at the end she comes on a wave too high to jump. On her back she is yours. A trained net picks her next attack, and she remembers what catches you.
- **The Ember Keeper over the caldera:** Chapter 3 (*Fire Mountain*) now ends with a single-player boss level, *The Caldera Gate* (level 45). The smith who kept the mountain's fire swings his hammer for the Red Clan's seal. What he hits glows, then burns, so you keep moving to the plates that are still cool. Two plates hang on chains above the heat, but iron does not stay cool for long. He whirls through the whole smithy, throws coals that fall where they are marked, and sends his hammer out low and back high; when it sticks in the floor, he is yours. At the end his fire turns blue and all of the floor burns. The smithy stands on the crater's rim, and behind its round window lies the lake of lava in the evening sun. A trained net picks his next attack, and he remembers what catches you.
- **The Stonebound under the islands:** Chapter 2 (*Underground*) now ends with a single-player boss level, *The Heart of Stone* (level 44). The rock has grown around its gate and swallowed the shrine in front of it; a split geode is its window, and behind it lies a cave as wide as a land. The Stonebound calls crystals out of the floor right where you stand. Hide behind them, lure it into them: only a crystal stops it once it rolls. Before it breaks through one, the crystal cracks. It drums waves into the floor and brings down the roof, and at the end every crystal bursts. A trained net picks its next attack, as with the Red Shadow.
- **The Red Shadow at the deepest gate:** Chapter 7 (*The Deep Sea*) now ends with a new single-player boss level, *The Deepest Gate* (level 43). One of the Red Clan stands in a sunken shrine before the deepest gate, of his own will and without a seal. Behind its round window lies a drowned city, where a whale passes by. A line shows where his blade will go, and then he is one cut from wall to wall. He throws stars from the walls, comes down on you out of the smoke, runs at you with his blade drawn, and when the sun behind the gate turns red there are three of him. A trained net picks his next attack, and he remembers which ones catch you.
- **Shadow Duel arenas in true 2x HD:** *Moonlit Dojo*, *Twin Pillars* and *Sky Pagoda* are redrawn at true 2x pixel density (`tools/gen_duel_art.py`) with calm dominant light sources, shrine-level architectural detail, 2x tile layers, clouds and animated props (lanterns, flames and banners), keeping 1x fallback for HD off and software rendering.

## [v3.7.8](docs/release-notes/v3.7.8.md) — 2026-12-29

- **Full-screen play on phones:** On a smartphone, the game now fills the whole screen from edge to edge with the notch embedded in the sky, while keeping the HUD, menus and on-screen controls clear of the notch and home bar. Desktop keeps its 16:9 view.
- **Centered start on iPhone:** Fixes a startup timing bug where the game could start shifted to the left on iPhone with the top-left HUD cut off.
- **Pause and Jump always in reach:** Keeps every on-screen button inside the safe area in every orientation, so the Pause and Jump buttons no longer end up under the notch or screen edges on iPhone.

[Full release notes](docs/release-notes/v3.7.8.md) · [GitHub Release](https://github.com/tombackert/ninja-game/releases/tag/v3.7.8)

## [v3.7.7](docs/release-notes/v3.7.7.md) — 2026-12-28

- **Traps and helpers that belong to a ninja:** The sawblade is now a giant shuriken, the spikes are spearheads, and the flames leap out of a fire lantern. You bounce off a war drum instead of a steel spring, and it sounds like one. Moving platforms are wooden planks that travel along a rope. They all have few details and clear shapes, so you see them at once in every world. How they work and where they hurt you is the same as before.
- **A new flag at the end of a level:** It is a good deal smaller, the pole is as tall as before, and it carries a gate instead of the star on a white disc.
- **Old stone on Mars:** The steel towers, plated walls and striped gates on Mars are gone. In their place stand ruins of great worn blocks: piers, broken walls with a flying dragon cut into them, and round stone gates half sunk in the sand. Nobody knows who built them.
- **The right way in Island Hop:** The third level shows its flag right at the start, and its hint sent you straight at it, up the hardest climb of the first levels. Now it points to the way around, which is much easier. The climb is still there if you want it.
- **Nothing in front of the menus on a phone:** In the browser of a phone held upright, the full screen button lay on top of the level select and the Armory, right where you tap World 1 or the weapons. It now only shows up where there is room beside the picture. Full screen is still in the options.
- **A new level editor:** For everybody who builds levels from the source: `ninja-editor` now opens every level of the campaign, shows it as the game does and lets you play it from where the mouse is, without saving. Islands, chimneys, mazes and more come ready to place, everything can be undone, and the editor tells you what a level still lacks ([guide](docs/level-editor.md)).
- **A jungle to build in:** The editor has a world that is not on the road yet: giant trees in blossom, temples held together by roots, pools with water lilies, and butterflies and parrots that take off when you come near.

[Full release notes](docs/release-notes/v3.7.7.md) · [GitHub Release](https://github.com/tombackert/ninja-game/releases/tag/v3.7.7)

## [v3.7.6](docs/release-notes/v3.7.6.md) — 2026-12-27

- **A tidy Armory:** One look tells you what is yours, what it costs and what it does. The list shows a price, a level or a check mark and nothing else, every item says in one plain sentence what it is good for, and a button only offers what you can do right now. "Focus" and "In pool" are gone: you make a weapon and a piece of gear your favorite, and it turns up most often in the ? blocks. All prices are the same as before.
- **No wrong clicks in the Armory:** With the mouse, the way to the buttons no longer selects every item you cross. A click in the list only selects, so nothing is bought by accident.
- **A tidy level select, too:** It now looks and works like the Armory. The name of the world stands on top, a bar shows how much of it you have done, every world fits on the screen without scrolling, and a level shows one thing: its medal, a check mark or a padlock. On the right is a bigger picture with your best time, the times for the medals and the button to play, and a locked level tells you which one to finish first.
- **Look before you jump:** In the level select, a click or a tap now selects a level instead of starting it at once. Click it again or press Play to start.
- **The story goes all the way:** Every level now tells a piece of it on its card, from the first island to the floor of the deepest sea. Follow the tracks of the Red Clan and find out, bit by bit, what they are looking for.
- **From world to world:** A gate of the Dragon Road now stands on every way into a new world, and the music of that world leads you in. If you stop after the last level of a world and carry on later from the level select, you no longer miss the way.
- **The road goes on:** After the last level the story does not just stop anymore. Two new pictures show who walks beside you from here on, and what lies behind the next gate.
- **See where the road leads:** The level select now shows the picture of every level, also of those you have not reached yet. A padlock on it tells you which ones are still locked.

[Full release notes](docs/release-notes/v3.7.6.md) · [GitHub Release](https://github.com/tombackert/ninja-game/releases/tag/v3.7.6)

## [v3.7.5](docs/release-notes/v3.7.5.md) — 2026-12-27

- **Every coin once:** You never lose coins, wherever you fall, and also when you leave a level or lose your last life. In return, a coin you took is gone until you start the level anew. Before, every respawn put them all back, and they paid again and again.
- **The level stays as you left it:** When you come back at the checkpoint, defeated enemies and opened ? blocks stay that way.
- **Safe at every flag:** Nothing attacks you at a checkpoint or at the flag of a level anymore, just as at the start: enemies stay away from it, and their shots end before they reach you. No enemy waits right beside one, so 23 of them in 21 levels have a new place or are gone.
- **Enemies attack only when you can see them:** Each enemy now has an oval reach around it, ten tiles to either side at most, where some reached almost seventeen before. Nobody shoots or throws from outside the picture anymore, not even in the "Closer" view, and a throwing star that misses ends soon after instead of falling on across half the level.
- **Always in landscape on phones and tablets:** Held upright, your phone now shows the game lying on its side in full size, instead of a small picture with empty space above and below. Turn the phone and play, even with its rotation lock on.
- **The music stays off your iPhone's lock screen:** 3.7.4 was meant to do that, but where the phone had kept the page of an older version, the music still played the old way. Now it no longer depends on the page. The silent switch mutes the game, too.
- **No false crash message in the browser:** After closing or reloading the page of 3.7.4, the next start could say that the game had crashed. It had not, and it no longer says so.
- **The browser version is all of one version again:** After an update a phone could start the new game in the old page it had kept, so half of the update was missing. The game now notices an old page and loads the new one by itself, once after an update. Your progress stays.

[Full release notes](docs/release-notes/v3.7.5.md) · [GitHub Release](https://github.com/tombackert/ninja-game/releases/tag/v3.7.5)

## [v3.7.4](docs/release-notes/v3.7.4.md) — 2026-12-26

- **No pop-up question on the iPhone:** Swiping up to leave the game could touch a link at the bottom of the title menu, and the iPhone asked whether the site may open a pop-up. Links now open only when you tap them.
- **The music ends with the game:** On an iPhone the game's music showed up on the lock screen like a song and stayed there after you had closed the game. It no longer does. The silent switch now mutes the music as well.

[Full release notes](docs/release-notes/v3.7.4.md) · [GitHub Release](https://github.com/tombackert/ninja-game/releases/tag/v3.7.4)

## [v3.7.3](docs/release-notes/v3.7.3.md) — 2026-12-26

- **New line-ups on the Sky Islands:** Nine levels of the first world have their enemies, checkpoints, coins and ? blocks in new places. Fewer gunners shoot from afar, more enemies walk their ledges, and chasers and a star thrower wait in the later levels.

[Full release notes](docs/release-notes/v3.7.3.md) · [GitHub Release](https://github.com/tombackert/ninja-game/releases/tag/v3.7.3)

## [v3.7.2](docs/release-notes/v3.7.2.md) — 2026-12-26

- **Skins you have to win:** Somebody is ahead of you in almost every world. The level select shows only an outline, and how many gold medals you still need. Win all gold medals of a world and you catch up: the Pilot, the Miner, the Climber, the Diver, the Nomad or the Astronaut drops in beside you at the end of the level and waits in the Armory from then on. Whoever wins all gold on the whole road turns the ninja's headband to gold. None of these skins is for sale, and none makes you faster.
- **Fairer gold times on the Sky Islands:** The first world had the hardest gold medals of the game. Nine of its levels now give you more time for every medal, so gold asks for a clean, fast run as in the other worlds.
- **Gold medals from before December 24:** Until version 3.6.7 the clock started over at a checkpoint, so some old times show only the end of a run. Those gold medals look pale now and do not count for the new skins until you win them again. A gold medal you win from now on stays yours, even if a level changes later.
- **Which version you play:** The title menu now shows the version number, small in the bottom left corner.
- **One icon for every version on the iPhone:** Put on your Home Screen, Ninja Game now always opens the latest version and keeps your progress. Before, the icon stayed on the version you made it with, and a new icon started from scratch. If you already have one, make it once more: tap the full screen button in the browser version and follow the steps.

[Full release notes](docs/release-notes/v3.7.2.md) · [GitHub Release](https://github.com/tombackert/ninja-game/releases/tag/v3.7.2)

## [v3.7.1](docs/release-notes/v3.7.1.md) — 2026-12-26

- **A closer view:** Camera Zoom in the options has a third step, "Closer". The ninja and the world are about a third bigger, which helps most on a phone. The default stays as it was.
- **Music in the browser:** Almost every level was silent in the browser version because the game asked for a track that was not there. Now each world has its music, as on the desktop.
- **No more error after unlocking the phone:** If you locked your phone during a level, a message greeted you when you came back. It is gone.
- **Opened ? blocks look empty again:** With HD Graphics on, a ? block kept its golden look after you had opened it. Now it turns into an empty crate as soon as its item pops out.

[Full release notes](docs/release-notes/v3.7.1.md) · [GitHub Release](https://github.com/tombackert/ninja-game/releases/tag/v3.7.1)

## [v3.7.0](docs/release-notes/v3.7.0.md) — 2026-12-26

- **The first boss:** At the end of the Sky Islands waits the Gatekeeper, an oni with an iron club, in a new level of his own. The lanterns of his shrine light up one by one to the beat of drums, he speaks to you, and then the fight begins: he leaps, throws stars, storms across the hall and calls ghost fire out of the floor. Strike whenever you see an opening, best of all when he has run into the wall and sees stars; after a hit he hops away blinking, and nothing hurts him until he lands; dash through his charge and he hits only a log. Six hits in three phases, each faster than the last, with a health bar, music of his own and a shower of coins for the winner. The level is for single player; if you are already past the Sky Islands, it is open to you right away.
- **A story to follow:** The Red Clan has stolen the Dragon Scroll, the key to every world, and you are the last ninja of the Wind Clan. Follow the thieves down the Dragon Road, from the islands above the clouds to the floor of the deepest sea. Painted scenes open the game and lead from every world into the next, with one more companion at your side each time, and lines on the level cards tell the way through every world. Every scene can be skipped with one key.
- **Play on your phone:** The browser version now works on phones and tablets. A stick appears under your left thumb and buttons for jump, dash and your weapon under the right one, in Shadow Duel for katana, block and shuriken, too. Menus, the shop and the story work with taps and swipes, the hints show the buttons on the screen instead of keys, and the picture is sharp now. Plug in a keyboard or controller and the buttons make way. An iPhone gives games in the browser no full screen, so there the full screen button shows how to put Ninja Game on your Home Screen, where it runs without the browser around it.
- **Every skin has a past:** You are not alone on the road. The shop now tells who Homura, Shogun, Chrome, Crystal, Shadow, Oni and Kitsune are, and you come across each of them on your way.
- **The Sky Islands, redrawn:** The first world is now a land of old shrines: a great mountain over a drifting sea of clouds, islands with pagodas and shrine gates in the mist, wooden pillars, temple walls, the banners of the clans and many more cherry trees with falling petals. The boss waits at dusk, before a huge red sun. The same clouds now lie below the Sky Pagoda in Shadow Duel.
- **New sounds everywhere:** Every sound effect in the game is new. Most are made from real recordings, while shots and hits speak with the voice of an old console. Your steps now sound like steps, on grass, stone, sand and wooden boards, and each one falls exactly when the ninja's foot comes down. You hear at once whether you landed a hit or took one. The sword swishes, throwing stars hiss instead of cracking like a gun, the grapple hook rattles on its chain, and the Gatekeeper roars for real. What you hear often comes in several versions, so nothing sounds canned. The worlds breathe as well: birds over the islands, drops falling in the caves, waves and gulls at the lagoon.
- **Joining a co-op game late:** If your team already hoisted the checkpoint banner, you now see it up and start again from there like everybody else. Before, it looked untouched to you, and you went back to the start of the level.
- **Crash reports:** If the game crashes, it now remembers what happened. At the next start a small card in the title menu offers to report it: one click opens a filled-in report on GitHub, which you read and send yourself. Nothing is sent without you. In the browser, a crash no longer leaves a frozen picture but a button to reload.
- **HD Graphics:** The world is now drawn with twice as many pixels in each direction: edges of the ninja, enemies, plants and stones look rounder, and light fades more smoothly. It is on by default, on the desktop and in the browser, and can be switched off under Options → HD Graphics if your device struggles.
- **A new look for the whole game:** Everything is redrawn with twice the detail and in one style. The ninja, all seven skins and every enemy have new, fuller animations, from the fluttering headband to the dash. Walls are one piece of earth, sand, rock or reef with real edges and overhanging grass, and hide boulders, roots, fossils and crystals. Trees, vines, corals, ruins, weapons, traps and flags are new, and each world got its own land and sky in the distance: pyramids in the desert, a great arch of rock on Mars, towering clouds and huts by the lagoon, sunbeams in the deep sea, a pillared hall in the caves. Without HD Graphics you get the same design with fewer pixels. Nothing changes in how the game plays.
- **Volume in one move:** Click anywhere on a volume bar in the options, or drag it, with the mouse or a finger. Before, each click moved it by one step only.
- **A nicer shop:** The stage where skins and items show their moves is now drawn as finely as the levels, and long descriptions are no longer cut off.
- **Tidier worlds:** Clouds no longer lie on the ground of the desert and Mars or on the water of the lagoon, and nothing green grows in the two dry worlds anymore. Pillars stand on real ground only, not on ? blocks or in the middle of an archway, and the light of a checkpoint shines instead of darkening the sky behind it. A crumbling block in The Whirlpool was solid but invisible, now you see it.
- **Smoother multiplayer and Shadow Duel:** Both are now drawn by the graphics card like the rest of the game, so each picture takes less work, on the desktop and for Shadow Duel in the browser too. Starting a level, pausing and reaching the flag stutter less as well.
- **Honest memory display on the Mac:** The performance display now shows the same memory as the Activity Monitor. Before, the number could drop while the game took more, because macOS had compressed some of it.

[Full release notes](docs/release-notes/v3.7.0.md) · [GitHub Release](https://github.com/tombackert/ninja-game/releases/tag/v3.7.0)

## [v3.6.7](docs/release-notes/v3.6.7.md) — 2026-12-24

- **A checkpoint halfway through every level:** All 42 levels now have exactly one checkpoint banner around the middle, where every route passes. The finales of the last three worlds had two and now have one as well.
- **Continue after Game Over:** If you reached the checkpoint, the Game Over screen lets you continue from there with full lives, or start over. Your clock and coins carry on; only the no-death bonus is gone.
- **Honest best times:** Dying after a checkpoint no longer sets the clock back to zero, so a best time is always the time from the start to the flag.
- **Fairer Root Caves:** Level 9 has 41 enemies instead of 48, and far fewer of them shoot: 4 instead of 29, all where you have room to jump the shot or can reach them with one dash. The narrow tunnels now belong to enemies you can dash through, the checkpoint is calm, and the side caves hold more coins, with something guarding them.
- **A livelier Deep Labyrinth:** Level 10 has 49 enemies instead of 34, but only 6 of them attack from a distance instead of 20. Chasers, jumpers and patrols you can dash through now fill the tunnels, there are more coins to find, and the checkpoint stands in a calm alcove of its own.
- **Co-op bubble:** If you die in co-op while a teammate is still going, you float back to them in a bubble that drifts in slowly from the edge of the screen. Jump to push it closer; they pop it by touching it and you play on right there. Too hard a spot, or already falling? Press B (or the right stick) to get into a bubble on purpose; that costs no life. Only when everybody is down does the team go back to the checkpoint, which now counts for the whole team. Everyone needs the new version to play together.
- **A finish worth reaching:** The flag at the end now waves in the wind on a tall pole. Touch it and it shoots up, turns to gold and snaps tight in a burst of light and confetti while the camera moves in on your cheering ninja. The checkpoint got the same care: its banner is tied up beside a dark lantern until you cut it loose.
- **New Level Complete screen:** Your time counts up along a bar with the bronze, silver and gold times, a big medal is stamped down, and you see how far off your best you were, what each coin was for, how fast the next medal is and a picture of the level that comes next. You can go straight to the level selection from there, too.
- **Walls can no longer be climbed forever:** Kicking off the same wall again and again with a dash in between used to carry you up any height. Now a wall gives one full kick; the next ones from higher up lift you less, until you land, slide on a wall on the other side or jump in the air. Everything else moves as before, and every level can still be finished.
- **No more shots from nowhere:** Enemy bullets now fly only as far as the enemy sees, a little over half a screen, and dim before they fizzle out. They used to cross almost two screens.
- **Parries count online:** In multiplayer, a bullet you knock back with an upgraded sword now looks like yours to everyone, with the sparks and the "PARRY!" that were missing.
- **Crumbling blocks are the same for everybody online:** In multiplayer, a crumbling block now cracks, falls away and comes back at the same moment for every player, whoever stood on it. Before, you only saw the blocks you had stepped on crumble and could stand on one your friend had already broken. Host and guests need this version to play together.

[Full release notes](docs/release-notes/v3.6.7.md) · [GitHub Release](https://github.com/tombackert/ninja-game/releases/tag/v3.6.7)

## [v3.6.6](docs/release-notes/v3.6.6.md) — 2026-12-23

- **Choose your own controls:** Options has a new Controls screen where every move gets the key, mouse button or controller button you want: pick a move, press the new one, done. If it is already in use, the game asks and swaps the two, and one click brings back the defaults. Shadow Duel's block and shuriken can be changed too, and the ninja shows each move while you choose.
- **The game knows your controller:** PlayStation, Xbox, Nintendo Switch and Joy-Con controllers are recognized by name as soon as you plug them in, and each kind keeps its own buttons. Hints in the tutorial, the menus and Shadow Duel show the buttons of whatever you used last, keyboard or controller.
- **A cleaner update notice:** A new version now shows as a small card in the corner of the title menu instead of an extra menu row that pushed "Quit" down. It tells you the headline of the update, "What's new" opens its notes before you decide, and once closed only a small link is left until the next version.

[Full release notes](docs/release-notes/v3.6.6.md) · [GitHub Release](https://github.com/tombackert/ninja-game/releases/tag/v3.6.6)

## [v3.6.5](docs/release-notes/v3.6.5.md) — 2026-12-23

- **Update from inside the game:** When a newer version is out, the title menu of the Windows and Mac version offers "Update to vX.Y.Z". One click downloads it, checks it and restarts the game in the new version; if the new version does not start on your computer, the old one comes back by itself. Your saves are not touched. This works from this version on, so it is the last one to download by hand.
- **Full speed on slow computers:** When a machine or browser cannot draw 60 pictures a second, a single-player level now keeps its normal speed with fewer pictures instead of running in slow motion, so best times count the same everywhere.
- **Quicker level starts, fewer hitches:** Cave and deep-sea levels start faster the first time, and Python's memory clean-up now runs while a level loads instead of in the middle of play.
- **Faster without a graphics card:** On computers where the game has to draw on the processor, a picture now takes 11 to 20 % less time and looks exactly the same.
- **Your progress is safe from crashes:** Coins, settings and best times are saved in one step with a backup copy, so a crash or power cut while saving can no longer wipe them, and a damaged file is restored or set aside instead of stopping the game at start.
- **Multiplayer games survive broken packets:** A single malformed or hostile network packet can no longer crash a hosted game or fill its memory; it is ignored and everybody plays on.
- **No gray flash before the title intro in the browser:** The loading screen now stays until the game has drawn its first picture.

[Full release notes](docs/release-notes/v3.6.5.md) · [GitHub Release](https://github.com/tombackert/ninja-game/releases/tag/v3.6.5)

## [v3.6.4](docs/release-notes/v3.6.4.md) — 2026-12-22

- **Loading screen in the browser:** Instead of a plain "Loading..." box, the browser version now shows the game's logo and a progress bar with a running ninja, so you can see how far the first download is.
- **Correct desktop systems in the browser's multiplayer screen:** It no longer promises a Linux download; the ready-made desktop versions are for Windows and macOS.
- **The ninja opens the game:** When the game starts, the ninja dashes in, cuts the logo free and somersaults into the world behind the menu. It takes just over a second, and any key or click skips it.

[Full release notes](docs/release-notes/v3.6.4.md) · [GitHub Release](https://github.com/tombackert/ninja-game/releases/tag/v3.6.4)

## [v3.6.3](docs/release-notes/v3.6.3.md) — 2026-12-16

- **Desktop downloads on itch.io stay up to date:** The Windows, Apple Silicon Mac and Intel Mac versions on itch.io are now replaced with every release, just like the browser version.

[Full release notes](docs/release-notes/v3.6.3.md) · [GitHub Release](https://github.com/tombackert/ninja-game/releases/tag/v3.6.3)

## [v3.6.2](docs/release-notes/v3.6.2.md) — 2026-12-15

- **Clean black bars in fullscreen on non-16:9 screens:** On displays that are not 16:9, such as a MacBook's built-in screen, the bars above and below the picture in fullscreen are black again instead of flickering with leftover pixels.

[Full release notes](docs/release-notes/v3.6.2.md) · [GitHub Release](https://github.com/tombackert/ninja-game/releases/tag/v3.6.2)

## [v3.6.1](docs/release-notes/v3.6.1.md) — 2026-12-15

- **Better spread lights in caves, on Mars and in the deep sea:** Torches, crystals and glowing anemones no longer stand right beside or above one another, where their light only piled up (most noticeable in cave labyrinths); torches now light the dark stretches between the crystals, never burn under water, and crystals still glow far off in the dark.
- **Clean edges on thin ledges and pillars:** Platforms, pillars and lone blocks one tile thin in levels 0–10, the title menu and the Shadow Duel arenas now show proper edges, as in the later levels, instead of a row of corner pieces, and the level editor's auto-tile (T) now fits them too.

[Full release notes](docs/release-notes/v3.6.1.md) · [GitHub Release](https://github.com/tombackert/ninja-game/releases/tag/v3.6.1)

## [v3.6.0](docs/release-notes/v3.6.0.md) — 2026-12-15

- **What's new in the title menu:** A "What's new" link next to the GitHub link opens the changelog at your version. After an update, a small dot on it shows there is something you haven't looked at yet.
- **Changelog website:** Every update can now be read at [tombackert.github.io/ninja-game](https://tombackert.github.io/ninja-game/), sorted into New, Improvements and Fixes, with an RSS feed.
- **Smoother, more responsive browser build:** The title screen now runs at a steady 60 FPS in the browser (it dropped to ~37 FPS), gameplay frames take ~40 % less time, so slower machines keep 60 FPS and quick input response, and the first dive into water no longer stutters.
- **GPU rendering on desktop and in the browser:** The desktop edition (Metal / Direct3D / OpenGL) and the browser build (WebGL) now draw through the same SDL2 GPU pipeline, with an automatic fallback to software drawing. Open worlds look as before on desktop, and their clouds now glide without jitter; in the browser, their parallax layers now glide at screen resolution as on desktop instead of stepping by whole game pixels.
- **No more deaths from long wall-slides:** Sliding down a tall wall no longer counts as a fatal fall and triggers a respawn (single player and multiplayer); real falls off the wall still do.

[Full release notes](docs/release-notes/v3.6.0.md) · [GitHub Release](https://github.com/tombackert/ninja-game/releases/tag/v3.6.0)

## [v3.5.1](docs/release-notes/v3.5.1.md) — 2026-12-11

- **itch.io fullscreen icon:** The web title menu's link pills no longer sit under itch.io's fullscreen icon, which covered the "b" of "★ Open Source on GitHub".

[Full release notes](docs/release-notes/v3.5.1.md) · [GitHub Release](https://github.com/tombackert/ninja-game/releases/tag/v3.5.1)

## [v3.5.0](docs/release-notes/v3.5.0.md) — 2026-12-10

- **Sturdier, lower-latency multiplayer:** 16-tick input redundancy, faster burst catch-up, O(1) reconciliation that keeps wall-jump grace and stomp bounces, 2-tick interpolation, a compact lossless vector codec (protocol v9), and hardening against malformed/stray UDP packets — 0 snaps across all six `mp_netbench` profiles.
- **Multiplayer feedback sync:** Instant local shots with smooth server handoff, server-confirmed hit/respawn feedback, directional kill FX and combos, spatial earshot audio, instant checkpoint hoisting, and visible/audible remote dashes, jumps, grapples, sword swings, parries, and hits.
- **Multiplayer fixes:** No phantom enemy hits from prediction, no enemies left harmless by unconfirmed stomps, no stuck "power-up lost" effect on other players, and stale-state/RTT handling for online Shadow Duel.
- **Joy-Con (R) sideways mapping:** Fixed single sideways Joy-Con (R) buttons on Safari and SDL2.

[Full release notes](docs/release-notes/v3.5.0.md) · [GitHub Release](https://github.com/tombackert/ninja-game/releases/tag/v3.5.0)

## [v3.4.1](docs/release-notes/v3.4.1.md) — 2026-12-09

- **Browser & itch.io controller support:** Added a direct W3C Gamepad API bridge for the HTML5/WASM build with zero idle overhead, analog L2/R2 trigger hysteresis, and Firefox raw-HID fallback.
- **PS5 DualSense & Shadow Duel controls (Web + Desktop):** Added DualSense / DualSense Edge recognition, shooter-style `R1` dash + `R2` shoot ergonomics, Touchpad checkpoint click, desktop startup scan + raw joystick fallback, and full Shadow Duel controller support.
- **Browser arrow keys & iframe focus:** Fixed Safari/WebKit arrow-key misclassification, prevented itch.io iframe scrolling on arrows/Space, and fixed Shadow Duel setup arrow routing.

[Full release notes](docs/release-notes/v3.4.1.md) · [GitHub Release](https://github.com/tombackert/ninja-game/releases/tag/v3.4.1)

## [v3.4.0](docs/release-notes/v3.4.0.md) — 2026-12-09

- **Playable HTML5 / WASM browser build:** Runs directly on itch.io with `requestAnimationFrame` VSync pacing, browser storage persistence, and a lean web bundle (`packaging/build_web.py`).
- **Shadow Duel (1v1 RL Arena & PvP):** Pure-NumPy neural ninja opponents (`0.12 ms/step`), three bespoke arenas, live AI showcase, and 1v1 online multiplayer duel mode.
- **Mystery Item Blocks, moving elements & world overhaul:** Added lose-on-hit powerups (incl. Super Star), moving platforms, sawblades, spring pads, stereo OGG + underwater crossfade audio, pixel-art background architecture, local lighting, and deterministic living decor.
- **Performance & leaner desktop builds:** Frame p50 down to `3.05 ms` (-10 %), Water p50 `-31 %` (`2.25 ms`), Cave p50 `-27 %` (`2.36 ms`), and `-57 %` desktop asset payload (64 MB → `27.4 MB`) with full desktop quality preserved.

[Full release notes](docs/release-notes/v3.4.0.md) · [GitHub Release](https://github.com/tombackert/ninja-game/releases/tag/v3.4.0)

## [v3.3.0](docs/release-notes/v3.3.0.md) — 2026-11-29

- **New tutorial & 42-level campaign:** Added *Training Grounds* (level 0) with on-screen control hints and reworked the opening levels with dressed ground.
- **Game controller support & unified key bindings:** Play menus, campaign, and multiplayer with a Switch Joy-Con or any controller using one shared key table.
- **Visual & game-feel overhaul:** Parallax backdrops, ambient particles, cave/deep-sea lighting, per-world color grading, hit-stop, squash & stretch, roll/flip poses, and 16 new SFX.
- **Real level transitions & living title screen:** Iris transitions, revamped Level Complete & Game Over screens, and live world clips behind the title menu.

[Full release notes](docs/release-notes/v3.3.0.md) · [GitHub Release](https://github.com/tombackert/ninja-game/releases/tag/v3.3.0)

## [v3.2.0](docs/release-notes/v3.2.0.md) — 2026-11-23

- **Single-player arsenal in multiplayer:** Equipped campaign weapons (Gun, Rifle, Sword, Ninja Stars, Grapple Hook) now carry into multiplayer sessions with full host/client sync.

[Full release notes](docs/release-notes/v3.2.0.md) · [GitHub Release](https://github.com/tombackert/ninja-game/releases/tag/v3.2.0)

## [v3.1.2](docs/release-notes/v3.1.2.md) — 2026-11-23

- **macOS online lobby fix:** Bundled `certifi` CA certificates so the packaged macOS `.app` reaches the online rendezvous lobby cleanly over TLS.

[Full release notes](docs/release-notes/v3.1.2.md) · [GitHub Release](https://github.com/tombackert/ninja-game/releases/tag/v3.1.2)

## [v3.1.1](docs/release-notes/v3.1.1.md) — 2026-11-23

- **Windows launch fix:** Fixed console-less PyInstaller builds crashing when started from Windows Explorer and added a CI startup smoke test.

[Full release notes](docs/release-notes/v3.1.1.md) · [GitHub Release](https://github.com/tombackert/ninja-game/releases/tag/v3.1.1)

## [v3.1.0](docs/release-notes/v3.1.0.md) — 2026-11-23

- **Full 41-level campaign:** Completed chapters up to level 40 with themed level names, preview thumbnails, checkpoint banners, collectable hearts, and a Game Over screen.
- **Distinct enemy kinds, head-stomps & hazards:** Gave each enemy kind unique art and behavior, added bounce-stomp kills, world hazards, and safe level starts.
- **Redesigned store, skins & controls:** Distinct animated ninja skins, categorized store with animated previews, mouse menu navigation, and `F11` scaled fullscreen.
- **Difficulty calibration & RL combat playtester:** Timing-window difficulty ratings calibrated on playtests plus an RL playtester for combat stretches.

[Full release notes](docs/release-notes/v3.1.0.md) · [GitHub Release](https://github.com/tombackert/ninja-game/releases/tag/v3.1.0)

## [v3.0.0](docs/release-notes/v3.0.0.md) — 2026-11-23

- **First desktop releases (macOS & Windows):** Standalone PyInstaller bundles published automatically on tagged releases plus pip console entry points.
- **Online multiplayer with friend codes:** Server-authoritative UDP netcode, client-side prediction, Cloudflare Rendezvous worker + STUN hole punching, F2 Network HUD, and `mp_netbench`.
- **Desert, Mars & Water worlds (levels 11–25):** Added swimming physics, breath meter, underwater currents, and 13 new store weapons, gear, and skins.
- **60 Hz pacing, gliding camera & benchmark suite:** Smooth sub-pixel camera glide, calm camera option, `BENCHMARKS.md` with interactive dashboard, and automated replay trailers.

[Full release notes](docs/release-notes/v3.0.0.md) · [GitHub Release](https://github.com/tombackert/ninja-game/releases/tag/v3.0.0)

## [v3.0](docs/release-notes/v3.0.md) — 2026-01-19

- **Core game-feel & determinism fixes:** Fixed pause-state leaks, deterministic respawn bugs, and ghost idle polish at the finish flag.
- **Level Complete screen & new AI policies:** Added dedicated completion screen with best-time highlights plus `Chaser` and `Jumper` enemy policies.
- **Audio, key bindings & localization:** Per-level music, audio ducking, persistent configurable key bindings, `LocalizationService`, and fixed F1 Performance HUD.

[Full release notes](docs/release-notes/v3.0.md) · [GitHub Release](https://github.com/tombackert/ninja-game/releases/tag/v3.0)

## [v2.0.0](docs/release-notes/v2.0.0.md) — 2025-12-03

- **Full architecture rework:** Introduced `StateManager`, unified `Renderer`, `InputRouter`, `AssetManager`, `AudioService`, `RNGService`, `ProjectileSystem`, and `ParticleSystem`.
- **Deterministic replays & Ghost Mode:** Input-driven ghost playback with sparse 6 Hz snapshot drift correction.
- **Modular AI, RL & networking foundations:** Added `PolicyService`, `TrainingEnv`, `BatchSimulation`, delta compression, and interpolation buffers.
- **CI quality stack:** Consolidated formatting, linting, typing, and headless tests on Black, Ruff, Mypy, and Pytest.

[Full release notes](docs/release-notes/v2.0.0.md) · [GitHub Release](https://github.com/tombackert/ninja-game/releases/tag/v2.0.0)
