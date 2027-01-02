# Guardians Led by a Net

**Trial:** 2026-12-25, branch `add/rl-boss-trial` (never merged) · **First one built:** 2027-01-01, the Red Shadow (level 43), then the Stonebound (level 44), the Ember Keeper (level 45), the Tidebound (level 46), the Stone King (level 47) and the Lamplighter (level 48)

## What the trial showed
Could the next guardian be trained instead of scripted? The Gatekeeper's hall, pictures and hits stayed; only who decides changed. Fights that scripted ninjas with human flaws won on three lives (1000 a cell):

| Who decides | Average | Good |
| :--- | ---: | ---: |
| the script on `main` | 52 % | 98 % |
| a net picks the next attack, under rules | 50 % | 97 % |
| the same without rules | 29 % | 91 % |
| a net moves him, 15 times a second | 2 % | 5 % |

1. **Too strong is the default, and it is dull.** Without rules he keeps away and repeats the one attack that is safest for him.
2. **With rules he is as fair as a script, but nobody knows what comes next.** So the attacks, their warnings and the breaks after them are written by hand, and the net only picks the next one.

## The Red Shadow
Until then Shadow Duel's nets steered him move by move: every fight looked alike, and he was too easy. Now he follows the second row of the table, with two additions:

- **He remembers.** He keeps count of what caught this ninja, also over a respawn, and is trained against ninjas who are each bad at something else, up to three fights in a row.
- **He shows all he can.** In a first training he fell back to two attacks (a cut and the stars, four of five times). The rules of `Guardian.allowed` now ask for two other attacks in between, and let none stay away for long.

![His attacks](../media/guardians/red-shadow-attacks.webp)

Fights won by the scripted ninjas (`tools/rl/boss/measure.py`, 200 players a line, up to three tries each against the Red Shadow; ±7 points at most). **No person has played him yet:** the numbers rank the two bosses, they do not predict how often a player wins.

| Boss | Beginner | Average | Good | Only dashes at him | Length (average) |
| :--- | ---: | ---: | ---: | ---: | ---: |
| Gatekeeper | 0 % | 44 % | 98 % | 0 % | 39 s |
| Red Shadow | 2 % | 40 % | 89 % | 1 % | 61 s |

- The net earns its place: with attacks drawn at random under the same rules the average ninja won 42 % and the good one 92 %, against 32 % and 89 % with the net (the last drop's wave was slowed after that, for both).
- A net that trained six minutes as the ninja beats an earlier version of him in 98 % of its fights, in 35 seconds and through every one of his openings. So he can be learned, and there was no cheap trick to find.

## The Stonebound
Same rules, new kind of fight: its crystals are walls, so the net also sees how many stand, whether one is between the two, and where the nearest is (`Guardian.sights`).

![Its attacks](../media/guardians/stonebound-attacks.webp)

| Boss | Beginner | Average | Good | Only dashes at him | Length (average) |
| :--- | ---: | ---: | ---: | ---: | ---: |
| Gatekeeper | 0 % | 44 % | 98 % | 0 % | 39 s |
| **Stonebound** | 3 % | 40 % | 92 % | 1 % | 56 s |
| Red Shadow | 2 % | 40 % | 89 % | 1 % | 61 s |

With attacks drawn at random under the same rules the average ninja won 47 % and the good one 94 %, and who only dashes at it 63 %: there the net earns its place.

- **The hole the scripted ninjas never found:** a net that trained seven minutes as the ninja won every fight in 14 seconds. Each time it struck as the Stonebound called its crystals, none came, and without crystals it could only call again. It now curls up for that attack, and curled up it is armored. Trained anew, the ninja still wins every fight, but now it takes 23 seconds and uses six different openings.
- Nine hits were too many: an average ninja won 16 % and the fight dragged on. Six hits, two to a phase, keep every attack and lose only repetition.

## The Ember Keeper
His hammer changes the floor: five plates that glow, burn and cool, and two more on chains. So the net also sees whether the ninja hangs on a chain, how warm that plate is and how much of the floor is hot.

![His attacks](../media/guardians/ember-keeper-attacks.webp)

| Boss | Beginner | Average | Good | Only dashes at him | Length (average) |
| :--- | ---: | ---: | ---: | ---: | ---: |
| Gatekeeper | 0 % | 44 % | 98 % | 0 % | 39 s |
| Stonebound | 3 % | 40 % | 92 % | 1 % | 56 s |
| **Ember Keeper** | 3 % | 37 % | 88 % | 2 % | 54 s |
| Red Shadow | 2 % | 40 % | 89 % | 1 % | 61 s |

With attacks drawn at random under the same rules the average ninja won 57 %, the good one 92 %, and who only dashes at him 72 %.

- **Several fair dangers in a row are not fair.** Every single attack could be dodged, and the average ninja still won only 30 %. Three rounds of fire and two whirls in the last phase were one too many each. Shorter attacks helped, slower ones did not.
- No cheap trick turned up: a net that trained five minutes as the ninja wins every fight in 23 seconds, through nine different openings.

## The Tidebound
Her hall floods: three rafts float up, and the ninja stands on them or swims. So the net also sees how high the water stands, whether the ninja is on a raft and whether they swim.

![Her attacks](../media/guardians/tidebound-attacks.webp)

| Boss | Beginner | Average | Good | Only dashes at her | Length (average) |
| :--- | ---: | ---: | ---: | ---: | ---: |
| Gatekeeper | 0 % | 44 % | 98 % | 0 % | 39 s |
| Stonebound | 3 % | 40 % | 92 % | 1 % | 56 s |
| Ember Keeper | 3 % | 37 % | 88 % | 2 % | 54 s |
| **Tidebound** | 3 % | 36 % | 88 % | 3 % | 46 s |
| Red Shadow | 2 % | 40 % | 89 % | 1 % | 61 s |

With attacks drawn at random under the same rules the average ninja won 54 %, the good one 95 %, and who only dashes at her 41 %.

- **A test found the shelter, not the training:** who lay on the floor of the flooded hall was never hit when she broke through above them. Now the water under her hurts down to the floor. That alone took who only dashes at her from 59 % to 33 %, and changed nothing for the others.
- No cheap trick turned up: a net that trained five minutes as the ninja wins every fight in 20 seconds, through a dozen different openings.

## The Stone King
He sits behind his hall, and his hands do the fighting. So the boss is no longer a body that walks up to the ninja: the net sees how near the ninja is to a wall, and the way to hit him is a climb. A hand that is stuck makes five steps up to his crown.

![His attacks](../media/guardians/stone-king-attacks.webp)

| Boss | Beginner | Average | Good | Only dashes at him | Length (average) |
| :--- | ---: | ---: | ---: | ---: | ---: |
| Gatekeeper | 0 % | 44 % | 98 % | 0 % | 39 s |
| Stonebound | 3 % | 40 % | 92 % | 1 % | 56 s |
| Ember Keeper | 3 % | 37 % | 88 % | 2 % | 54 s |
| Tidebound | 3 % | 36 % | 88 % | 3 % | 46 s |
| **Stone King** | 3 % | 40 % | 90 % | 0 % | 68 s |
| Red Shadow | 2 % | 40 % | 89 % | 1 % | 61 s |

With attacks drawn at random under the same rules the average ninja won 50 %, the good one 95 %, and who only dashes at him never: his head is out of reach until they climb.

- **A climb takes longer than a dash, so it has to come more often.** Every second attack opens here (`StoneKing.OPEN_EVERY`), not every third, and nothing else moves while a hand is stuck.
- **What looked too hard was the stand-in.** The good scripted ninja won 2 % at first, because it forgot in the middle of a jump which step it had jumped for. With that mended it won 67 %, against the same king. Watch a ninja lose before you make a guardian weaker.
- No cheap trick turned up: a net that trained five minutes as the ninja wins 99 % of its fights, but it takes 62 seconds and climbs six times like everybody else.

## The Lamplighter
He fights with light. While he steers the great lamp nothing reaches him, and the only safe place is the shadow of a pillar. The rule for the ninja and the picture on the screen are the same lines of code: a ray ends at the first thing it meets, so what looks dark is dark.

![His attacks](../media/guardians/lamplighter-attacks.webp)

| Boss | Beginner | Average | Good | Only dashes at him | Length (average) |
| :--- | ---: | ---: | ---: | ---: | ---: |
| Gatekeeper | 0 % | 44 % | 98 % | 0 % | 39 s |
| Stonebound | 3 % | 40 % | 92 % | 1 % | 56 s |
| Ember Keeper | 3 % | 37 % | 88 % | 2 % | 54 s |
| Tidebound | 3 % | 36 % | 88 % | 3 % | 46 s |
| Stone King | 3 % | 40 % | 90 % | 0 % | 68 s |
| **Lamplighter** | 2 % | 43 % | 92 % | 1 % | 72 s |
| Red Shadow | 2 % | 40 % | 89 % | 1 % | 61 s |

With attacks drawn at random under the same rules the average ninja won 50 %, the good one 95 %, and who only dashes at him 11 %. The net learned most about the last one: it stops him.

- **The net finds what is unfair before a person does.** In the first version it sent moths more than anything else, two or three of them one after the other, and hardly a beginner won. Now one moth flies in the first phase, two in the second, three in the last.
- **Take the lapses out of the scripted ninja** (`lapse=0`) and count what still hits it. What is left is the guardian's fault, not the player's: his second sweep came while the ninja was still coming down from the first jump.
- No cheap trick turned up: a net that trained five minutes as the ninja wins 90 % of its fights in 34 seconds. It is quick because it strikes in every opening, and noon still catches it about once a fight.

## The Temple Serpent
Her mouth bites and her back carries: wherever she lies, the ninja can land on her and walk. Her body is no picture but a line through the hall with slices of her along it, so every attack is a new curve and not a new drawing.

![Her attacks](../media/guardians/temple-serpent-attacks.webp)

| Boss | Beginner | Average | Good | Only dashes at her | Length (average) |
| :--- | ---: | ---: | ---: | ---: | ---: |
| Gatekeeper | 0 % | 44 % | 98 % | 0 % | 39 s |
| Stonebound | 3 % | 40 % | 92 % | 1 % | 56 s |
| Ember Keeper | 3 % | 37 % | 88 % | 2 % | 54 s |
| Tidebound | 3 % | 36 % | 88 % | 3 % | 46 s |
| Stone King | 3 % | 40 % | 90 % | 0 % | 68 s |
| Lamplighter | 2 % | 43 % | 92 % | 1 % | 72 s |
| Red Shadow | 2 % | 40 % | 89 % | 1 % | 61 s |
| **Temple Serpent** | 2 % | 44 % | 93 % | 0 % | 60 s |

With attacks drawn at random under the same rules the average ninja won 51 %, the good one 97 %, and who only dashes at her never: most of the time she is in the wall.

- **Count the dangers, not only their speed.** At first the average ninja won 1 % and the good one 18 %, although every attack could be dodged. Most of it went when the tail only hurt where a wave runs through it, fewer drops fell and an opening came at least every second attack.
- No cheap trick turned up: a net that trained five minutes as the ninja wins 44 % of its fights, as often as the average scripted one. It hardly ever finds the way along her back.

## Try it
```bash
python -m tools.rl.boss.train deep_warden --minutes 2 --entropy 0.02     # needs torch
python -m tools.rl.boss.measure --bosses gatekeeper,deep_warden --fights 200
python -m tools.rl.boss.watch deep_warden --ninja good --out out/boss/fight.mp4   # needs ffmpeg
```
