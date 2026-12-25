# A Boss Led by a Policy

**Date:** 2026-12-25
**Branch:** `add/rl-boss-trial` (a trial, not meant for `main` as it is)

## Goal
Could the guardian of the next world be trained instead of scripted? How much work is it, does he get too strong, and is it more fun than a script?

## Method
The Gatekeeper's hall, pictures and six hits stay (`scripts/boss.py`); only who decides changes (`scripts/boss_policy.py`):

| Boss | The policy decides |
| :--- | :--- |
| `script` | nothing: the fixed cycle on `main` |
| `mixed` | which of his attacks comes next, where a leap is aimed, whether he waits or hops away. Warnings and breaks are the script's. Rules: a charge (he sits dazed after it) at least every 4th attack, no attack twice running, no endless waiting or hopping |
| `unruled` | the same without the rules |
| `free` | every move, 15 times a second, with 10 frames of warning |
| `paced` | every move, with 30 frames of warning and 34 of rest around each attack |

PPO on whole fights in the real game without picture and sound (`tools/rl/boss/train.py`), 3 to 5 minutes each on 4 CPU cores. The nets have two layers of 64, 80 KB a file, and need about 0.05 ms a decision in NumPy.

The opponents (`tools/rl/boss/ninjas.py`) are scripted ninjas that see late, miss attacks and mistime moves, plus ninjas trained for 4 minutes against one boss (they see 200 ms late). **No person has played these bosses.** The numbers rank the bosses; they do not predict how often a player wins.

## Results
Fights the ninja wins on three lives (1000 fights a cell, ±3 points at most; `unruled` 400, ±4; the trained ninjas 100 to 200, ±2):

| Boss | Beginner | Average | Good | Trained against him | Length (average player) |
| :--- | ---: | ---: | ---: | ---: | ---: |
| `script` | 1 % | 52 % | 98 % | 100 % | 36 s |
| `mixed`, attacks drawn at random | 2 % | 68 % | 99 % | | 43 s |
| `mixed` | 1 % | 50 % | 97 % | 100 % | 57 s |
| `unruled` | 0 % | 29 % | 91 % | | 78 s |
| `paced` | 0 % | 12 % | 36 % | 100 % | 14 s |
| `free` | 0 % | 2 % | 5 % | 97 % | 10 s |
| `script` with the block PR 211 removed | 0 % | 0 % | 1 % | | 37 s |

1. **Too strong is the default.** `free` beats even the good ninja in 12 seconds. Half a second of warning and of rest (`paced`) lifts that ninja from 5 to 36 %, still far from the script's 98 %.
2. **A policy that may do anything to win is dull.** `unruled` keeps away, waits, and in the last phase calls ghost fire in about 3 of 4 decisions; he hardly ever charges, because that leaves him dazed. `paced` leaps or charges in 97 % of his attacks. The rules of `mixed` cure this.
3. **With rules he is as hard as the script, but not predictable.** `mixed` wins as often as the fixed cycle and the fight lasts longer. The policy does earn its place: picking at random under the same rules is 18 points easier for an average ninja.
4. **Every boss can be learned.** A ninja that trains against one boss beats him nearly always, so none is impossible.
5. **The script had a hole.** The trained ninja beats the boss on `main` in 8 seconds without losing a life (60 of 60 fights): after each hit he hops away, harmless but open, and it lands on his head again. Closed in pull request 215; the table was measured before that.

## Decision
Tom chose `mixed` on 2026-12-26: the guardian of the next world is led by a policy that picks the attacks, not one that steers him. He is built in a session of his own, from `main`, not from this branch. What to keep from the trial:

- The attacks, their warnings and the breaks after them are written by hand and stay the same whatever the policy does.
- The rules of `MixedBoss.allowed`: the attack that leaves him open comes at least every 4th time, none comes twice running, no endless waiting or hopping. Without them he is dull (finding 2).
- He hops away from a hit blinking, and no other counts until he lands, as the Gatekeeper does.
- After every change of an attack: train again, measure against the scripted ninjas, and let a new ninja train against him to look for a hole. Then let people play him; nobody has yet.

## What it would take
The hall, the pictures, the attacks and their warnings are the same work as for a scripted boss. On top come the rules, a training run after every change of an attack (minutes) and a measurement. A scripted boss needs none of that and is easier to tune, one number at a time.

## Try it
```bash
ninja-game --boss mixed      # or script, paced, free: straight to the gate of the hall
python -m tools.rl.boss.train boss mixed --minutes 4            # needs torch
python -m tools.rl.boss.measure --bosses script,mixed --fights 200
python -m tools.rl.boss.watch mixed good --out out/boss/mixed.mp4
```
