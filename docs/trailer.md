# Trailer & Teaser Production Guide

Reference for the storyline, design rules, hand-curated scene selection, and verified alternates behind `tools/trailer.py`. Keeping this updated makes re-cutting future trailers and teasers fast and deterministic.

---

## Quick Commands

```bash
# Full 1080p60 Trailer (~91s) + updated social-preview.png & levels.png
python tools/trailer.py --cut trailer --no-gif

# Short 1080p60 Teaser (~24s, full 16:9) + GitHub-safe (<10 MiB) README teaser.webp
python tools/trailer.py --cut teaser

# Fast contact sheets (3 stills per item) to inspect before full encode
python tools/trailer.py --cut teaser --sheet
python tools/trailer.py --cut trailer --sheet 0-16
python tools/trailer.py --cut trailer --sheet 17-31

# Only rebuild docs/media/levels.png
python tools/trailer.py --levels

# Export itch.io 630x500 covers + TIGHT 1080p preview screenshots (docs/media/itch/)
python tools/trailer.py --itch
```

The pictures have HD graphics, as players see the game, and are drawn by the GPU renderer: every render process opens a window. On a Linux machine without a screen, put `xvfb-run -a -s "-screen 0 1920x1080x24"` in front (on four cores and without a real GPU the full trailer takes about 12 minutes, the teaser about 4 minutes). `--sd` renders without HD graphics on the software renderer.

### Generated Assets (`docs/media/`)

| File | Cut | Purpose |
|---|---|---|
| `trailer.mp4` | `--cut trailer` | Full 1080p60 trailer (~91s, -14 LUFS audio) for itch.io / YouTube |
| `teaser.mp4` | `--cut teaser` | Punchy 1080p60 full-16:9 teaser (~24s) for itch.io / socials |
| `teaser.webp` | `--cut teaser` | 960×540 15fps full-16:9 24-bit animated WebP (<10 MiB for GitHub README) |
| `social-preview.png` | `--cut trailer` | 1280×640 GitHub repository social card |
| `levels.png` | `--cut trailer` / `--levels` | 5×3 biome gallery matrix for README |

---

## Design & Framing Rules

1. **Framing (Cinema Letterbox for Trailer, Full 16:9 for Teaser):**
   - **Trailer (`--cut trailer`):** Black cinema bars (`32px` top & bottom on the `480×270` overlay grid → `128px` at 1080p) stay active on **every frame**, keeping all text strictly inside the pure black bars, `DuelShot` cropped to the `1920×824` cinema band (`zoom=1.04`), and cards positioned cleanly inside `y = 32..238`.
   - **Teaser (`--cut teaser`):** Full 16:9 edge-to-edge gameplay (no letterbox bars) so the README banner maximizes pixel-art punch, with `DuelShot` framed tighter (`zoom=1.18`, `full_frame=True`) and outlined bottom captions/lower-thirds padded cleanly off the bottom edge.
2. **Future-Proof, Epic-Samurai Copy (no hardcoded world/level counts):**
   - Avoid hardcoded numbers like `"7 WORLDS"` or `"42 LEVELS"` (which change as the campaign grows) — use `"CAMPAIGN / SHADOW DUEL / MULTIPLAYER"`.
   - Keep `16px` captions strictly **≤ 22–24 characters** so they never clip on the `480px` overlay grid.
   - Keep `8px` lines ≤ 400px wide and use `/` instead of `-` as separator.
   - Never combine `caption` (bottom-center) and `kicker`/`title` (bottom-left) on the same shot.
3. **Camera Framing & Pacing:**
   - `TIGHT (320×180)` / `CLOSE (384×216)` + `follow=True` for movement, grapple, combat, weapons, skins, cave labyrinths, underwater god-rays, and finale kills.
   - `MID (480×270)` / `WIDE (640×360)` only for establishing shots, multiplayer (`YOU` & `FRIEND` stay visible), and dimmed card backgrounds.
   - Lock `g.view_w, g.view_h = view` and stub `g._sync_camera_zoom` in `Studio.stage()` so `TIGHT`/`CLOSE` shots stay dead-center and `to_grid()` coordinates match pixel-for-pixel.
4. **Clean Overlays:**
   - **Enemies:** Action in bottom-left cinema bar (`COMBAT / DASH STRIKE`), enemy type badge(s) in bottom-right cinema bar (`CHASER`).
   - **8 Skins One-Take:** Clean orange bar + `8 SKINS` + crisp skin name inside the bottom-left cinema bar — no burst circles or progress dots.
   - **Multiplayer:** `YOU` and `FRIEND` tags (clamped inside the cinema band); captions `PLAY ONLINE WITH FRIENDS` → `HOST AND PLAY ONLINE` (no friend-code explanation needed).
   - **Endcard (shared by Trailer & Teaser):** `NINJA GAME` + 8 running ninjas → `PLAY FREE NOW` → `ITCH.IO / WINDOWS / MACOS / LINUX` → `OPEN SOURCE / github.com/tombackert/ninja-game`.
5. **Music & Beat Sync (160 BPM):**
   - 1 beat = `0.375s` (22.5 frames at 60 FPS); 1 bar = 4 beats = `1.5s`.
   - **Trailer `MUSIC = [(0, 32), (8, 24), (32, 6)]`:** Bars 0–4 = intro (20b) → Bar 5 = Title drop → Bar 32 = track loops to Bar 8 → Bar 56 = quiet outro under Endcard.
   - **Teaser `MUSIC_TEASER = [(0, 4), (16, 10), (32, 4)]`:** Bars 0–3 = intro (16b) → Bar 4 = Title Hit into peak energy → Bar 13.5–16 = resolving Endcard.

---

## Trailer Cut (`TIMELINE` — 242 Beats / ~91.1s)

### Act 1: Samurai Journey Intro & Title (Bars 0–6 · 28 Beats)

| # | Bars | Beats | Shot / Card | Camera & Config | Text / Purpose |
|---|---|---|---|---|---|
| 0 | 0 | 4 | `L41` (`plan @ 40`) | `MID` | `FROM THE SKY ISLANDS` — Sky islands, cherry blossoms & new plants |
| 1 | 1 | 4 | `L10` (`dev @ 900`) | `CLOSE`, `follow` | `INTO THE DARK BELOW` — Deep Labyrinth cave lighting & purple/cyan crystals |
| 2 | 2 | 4 | `L29` (`plan @ 1200`) | `MID` | `ACROSS FORGOTTEN LANDS` — The Hourglass desert monument |
| 3 | 3 | 4 | `L25` (`plan @ 1150`) | `CLOSE`, `follow` | `TO THE DEEPEST ABYSS` — Abyssal trench with cyan glow & light shafts |
| 4 | 4 | 4 | `L21` (`plan @ 420`) | `CLOSE`, `follow` | Clean, serene Coral Lagoon dive with sunlit god rays right before Title |
| 5 | 5–6 | 8 | `Card("title")` | `bg=L41 WIDE` | Riser + Boom → `NINJA GAME` / `CAMPAIGN / SHADOW DUEL / MULTIPLAYER` |

### Act 2: Movement, Grapple, Hazards & Underwater God-Rays (Bars 7–15 · 36 Beats)

| # | Beats | Shot | Camera & Config | Lower-Third (Bottom Bar) | Purpose |
|---|---|---|---|---|---|
| 6 | 8 | `L14` (`dev @ 4668`) | `TIGHT`, `follow`, `press=roll`, `slow=(74,116)` | `MOVEMENT / ROLL & FLIP` | Signature slow-mo aerial salto (only `L14` shot in main acts) |
| 7 | 6 | `L12` (`dev @ 1595`) | `CLOSE`, `follow` | `MOVEMENT / WALL-JUMP` | 7× wall-jump chain in cave light |
| 8 | 5 | `L13` (`plan @ 900`) | `CLOSE` | `MOVEMENT / AIR DASH` | Crisp mid-air chasm dash |
| 9 | 5 | `L26` (`plan @ 2245`) | `CLOSE`, `follow`, `Grapple Hook`, `fire=(30,)`, `sync_until=30` | `MOVEMENT / GRAPPLE HOOK` | 164px horizontal grapple zip across Buried City canyon |
| 10 | 6 | `L11` (`dev @ 2540`) | `CLOSE` | `HAZARDS / FLAME JETS` | Dodging active flame traps |
| 11 | 6 | `L22` (`plan @ 552`) | `CLOSE`, `follow` | `UNDERWATER / SWIM & DIVE` | Kelp Currents dive with huge diagonal sunlit god rays |

### Act 3: Combat & 6 Enemy Kinds (Bars 16–22 · 28 Beats)

| # | Beats | Shot | Camera | Bottom-Left Action | Bottom-Right Badge |
|---|---|---|---|---|---|
| 12 | 6 | `temple` (`dev`, kill @ 2386) | `CLOSE`, `follow` | `COMBAT / DASH STRIKE` | `CHASER` |
| 13 | 5 | `L6` (`dev`, kill @ 2343) | `CLOSE`, `follow` | `COMBAT / AMBUSH` | `PATROL` |
| 14 | 7 | `L9` (`dev`, kill @ 2596) | `CLOSE`, `follow` | `COMBAT / DODGE FIRE` | `TURRET` · `GUNNER` *(Root Caves labyrinth!)* |
| 15 | 5 | `L26` (`plan`, kill @ 784) | `CLOSE`, `follow` | `COMBAT / AIR STRIKE` | `JUMPER` *(Buried City)* |
| 16 | 5 | `hoodoos` (`plan`, kill @ 294) | `CLOSE`, `follow` | `COMBAT / CLOSE THE GAP` | `THROWER` *(Hoodoo Valley)* |

### Act 4: 8 Skins One-Take & Armory Weapons (Bars 23–31 · 36 Beats)

| # | Beats | Shot / Card | Camera & Config | Overlay (Bottom Bar) | Purpose |
|---|---|---|---|---|---|
| 17 | 12 | `L0` (`plan @ 40`) | `TIGHT`, `follow`, `skins=SKIN_SEQUENCE` | `8 SKINS` + crisp skin name | Seamless 1-take cycle through all 8 skins |
| 18 | 6 | `Card("store")` | `bg=L6 WIDE` | `UNLOCK WEAPONS IN THE ARMORY` | Live Armory/Shop UI scrolling weapons |
| 19 | 5 | `L5` (`evening @ 2672`) | `CLOSE`, `follow`, `skin=2`, `Sword`, `fire=(50,)` | `ARMORY / KATANA` | Verified katana slash kill |
| 20 | 5 | `L10` (`dev @ 333`) | `CLOSE`, `follow`, `skin=4`, `Ninja Stars`, `fire=(35,)` | `ARMORY / NINJA STARS` | Verified shuriken kill in Deep Labyrinth cave light |
| 21 | 4 | `L7` (`dev @ 865`) | `CLOSE`, `follow`, `skin=3`, `Rifle`, `fire=(35,)` | `ARMORY / RIFLE` | Verified rifle burst kill |
| 22 | 4 | `L13` (`plan @ 754`) | `CLOSE`, `follow`, `skin=6`, `Gun`, `Shield`, `fire=(45,)` | `ARMORY / GUN` | Verified gun kill |

### Act 5: Campaign Biomes, First Boss, Ghost Race & Online Multiplayer (Bars 32–44 · 50 Beats)

| # | Beats | Shot | Camera & Config | Overlay (Bottom Bar) |
|---|---|---|---|---|
| 23 | 4 | `L9` (`dev @ 1800`) | `CLOSE`, `follow` | `CAMPAIGN / ROOT CAVES` *(red-earth & green-vine labyrinth)* |
| 24 | 4 | `canyons` (`plan @ 1390`) | `CLOSE`, `follow` | `CAMPAIGN / SANDSTONE CANYONS` |
| 25 | 4 | `L34` (`plan @ 30`) | `MID` | `CAMPAIGN / ANCIENT MARS` |
| 26 | 5 | `L42` (`boss @ 128`) | `MID` | `THE FIRST BOSS / THE GATEKEEPER` — his leap, and the ninja jumps the shockwave |
| 27 | 4 | `L42` (`boss @ 4180`) | `MID` | *(same)* — ghost fire in his last phase |
| 28 | 3 | `L42` (`boss @ 4420`) | `MID` | *(same)* — dash through his charge, he hits a log |
| 29 | 10 | `L4` (`evening @ 1290`) | `MID`, `ghost="dev"`, `race=True` | `RACE YOUR BEST RUN` *(timer in top bar)* |
| 30 | 8 | `L5` (`best @ 945`) | `MID`, `skin=7`, `tag="YOU"`, rival `"FRIEND"` | `PLAY ONLINE WITH FRIENDS` |
| 31 | 8 | `L4` (`devlast @ 1590`) | `MID`, `skin=7`, `tag="YOU"`, rival `"FRIEND"` | `HOST AND PLAY ONLINE` |

### Act 6: Shadow Duel — Neural AI Arenas (Bars 45–50 · 26 Beats)

| # | Beats | DuelShot | Policies & Seed | Zoom / FX | Bottom Bar | Highlights |
|---|---|---|---|---|---|---|
| 32 | 12 | Arena 0 (`start=195`) | `v3` (`skin=5`) vs `apprentice` (`skin=2`), `seed=102` | `zoom=1.04`, `flash=True` | `TRAINED NEURAL POLICIES / MOONLIT DOJO` | 4 parries, 2 clashes, counters |
| 33 | 14 | Arena 2 (`start=195`) | `v3` (`skin=1`) vs `v2` (`skin=5`), `seed=106` | `zoom=1.04`, `slow=(90,120)` | `SHADOW DUEL / SKY PAGODA` | 3 parries, 3 clashes, golden sunset |

### Act 7: Finale Kill Montage & Clean Endcard (Bars 51–60 · 38 Beats)

- **Items 34–41 (16 beats = 8 × 2-beat verified kills, `CLOSE` + `follow`, varied skins, no text):**
  1. `L31` (`plan`, @ 1957, Ancient Mars, `skin=1`)
  2. `L4` (`plan`, @ 1416, Sky Islands, `skin=2`)
  3. `L9` (`dev`, @ 2089, Root Caves, `skin=5`)
  4. `canyons` (`plan`, @ 1271, Sandstone Canyons, `skin=3`)
  5. `tidepools` (`plan`, @ 5425, Tide Pools, `skin=4`)
  6. `L26` (`plan`, @ 4722, Buried City, `skin=6`)
  7. `L13` (`plan`, @ 2249, Crate Tower, `skin=7`)
  8. `L21` (`plan`, @ 2594, Coral Lagoon, `skin=0`)
- **Item 42 (4 beats):** `L42` (`boss @ 4728`, `MID`) — the last blow against the Gatekeeper, held in front of the sun.
- **Item 43 (18 beats):** `Card("end", 18, bg=Shot(0, 40, 0, "plan", view=WIDE))` — Clean `PLAY FREE NOW` endcard.

---

## Teaser Cut (`TEASER_TIMELINE` — 64 Beats / ~24.4s)

Full 16:9 (no letterbox bars), zero menus, varied worlds/skins/weapons shown directly through gameplay, plus one explosive Shadow Duel clash:

| # | Beats | Shot / Card | Config | Purpose |
|---|---|---|---|---|
| 0 | 4 | `L41` (`plan @ 40`) | `MID`, `skin=0` | `MASTER THE BLADE.` (Sky & new plants) |
| 1 | 4 | `L10` (`dev @ 900`) | `CLOSE`, `follow`, `skin=5` | `CONQUER THE DARK.` (Deep Labyrinth cave light) |
| 2 | 4 | `L25` (`plan @ 1150`) | `CLOSE`, `follow`, `skin=4` | `NO MERCY.` (The Abyss trench) |
| 3 | 4 | `L21` (`plan @ 420`) | `CLOSE`, `follow`, `skin=1` | Calm sunlit Coral Lagoon god-ray dive before Title |
| 4 | 6 | `Card("title_teaser")` | `bg=L41 WIDE` | Fast Title Hit (`NINJA GAME / ONE BLADE. NO MERCY.`) |
| 5 | 4 | `L14` (`dev @ 4730`) | `TIGHT`, `follow`, `skin=1`, `slow=(14,42)` | Desert slow-mo salto |
| 6 | 4 | `L5` (`evening @ 2672`) | `CLOSE`, `follow`, `skin=2`, `Sword` | Sky Ramparts katana kill |
| 7 | 4 | `L10` (`dev @ 333`) | `CLOSE`, `follow`, `skin=4`, `Ninja Stars` | Deep Labyrinth shuriken kill |
| 8 | 4 | `L26` (`plan @ 2245`) | `CLOSE`, `follow`, `skin=3`, `Grapple Hook` | Buried City 164px grapple zip |
| 9 | 4 | `L42` (`boss @ 4180`) | `MID` | `THE FIRST BOSS / THE GATEKEEPER` — ghost fire |
| 10 | 4 | `L42` (`boss @ 4728`) | `MID` | The last blow, held in front of the sun |
| 11 | 8 | `DuelShot` Arena 2 (`start=205`) | `v3` (`skin=1`) vs `apprentice` (`skin=5`), `seed=106`, `zoom=1.18`, `full_frame=True`, `flash=True` | `SHADOW DUEL / NEURAL AI 1V1` clash |
| 12 | 10 | `Card("end_teaser")` | `bg=L0 WIDE` | Clean `PLAY FREE NOW` endcard |

---

## Verified Alternate Candidates Pool

- **Cave Labyrinths:** `L9` (`dev @ 600`), `L10` (`dev @ 2100`), `L9` kills (`869`, `1392`, `1953`, `2308`, `3565`).
- **Underwater:** `L23` (`plan @ 1100`, Sunken Galleon, between the guns), `L39` (`plan @ 2400`, Drowned City), `L40` (`plan @ 1600`, Leviathan's Bones).
- **Desert (distinct landmarks):** `L28` (`plan @ 900`, The Sinkhole), `L30` (`plan @ 2595`, The Colossus climb).
- **8-Skins One-Take:** `L6` (`dev @ 2100`, Cloud Gardens, `TIGHT`, `follow=True`), `L26` (`plan @ 3650`, Buried City).
- **Wall-Jump Chains:** `L13` (`plan @ 905`, 8×), `L4` (`evening @ 1620`, 7× Sky Course), `hoodoos` (`plan @ 4174`, 8×).
- **Grapple Pulls:** `L7` (`dev @ 4650`, `fire=(32,)`, `sync_until=32`).
- **Weapon Kills:** `L6` (`dev @ 68`, Sword double kill — pair with `gear="Shield"`), `L33` (`plan @ 726`, Mars Ninja Stars), `L7` (`dev @ 867`, Sky Ninja Stars), `L9` (`dev @ 820`, Cave Rifle).
- **Kills:** `L30` (`plan @ 1750`, The Colossus), `L6` (`dev @ 915`, Cloud Gardens).
- **Teaser:** `L7` (`dev @ 865`, `Rifle`, Sky Arch), `L22` (`plan @ 552`, Kelp Currents god rays).
- **The first boss** (`run="boss"`, the scripted ninja of `tests/boss_bot.py`, counted from his gate): first hit `602`, stars `1606` and `2316`, new phase with a roar `1323` and `2808`, charge in both directions `3460`.
- **Shadow Duel Seeds:** Arena 1 `seed=108, start=45` (`v3` vs `v2`, 4 clashes, 10 dashes, crystal glow); Arena 0 `seed=106, start=180` (`v3` vs `v2`, 3 parries/2 clashes); Arena 1 `seed=103, start=60` (4 clashes); Arena 2 `seed=104, start=90` (`v3` vs `tactician`, 3 parries/3 clashes).

---

## Maintenance Checklist for Future Cuts

- **After map or level edits:** Re-verify kill timestamps and resync drift before rendering.
- **After changes to the boss fight or its bot:** his moments move, look at the sheet again.
- **Camera lock:** Keep `g.view_w, g.view_h = view` and `g._sync_camera_zoom = lambda: None` in `Studio.stage()`.
- **Weapons & Grapple:** Run powerups live on `player.run_weapon` / `run_ammo` / `run_gear` / `run_shield` and re-apply at `f == 0`; add `gear="Shield"` if a pre-cut hit spawns a `"LOST"` popup.
- **Shadow Duel determinism:** Always call `agent.reset(state.sim, fighter_id)` after assigning custom `LiveDuelAgent` instances.
- **Inspect sheets first:** Always check `--sheet` before running full `libx264 -preset veryslow` encodes.
- **GitHub README animation limit:** Keep `docs/media/teaser.webp` strictly under **10 MiB** (`960×540` exact `2×` scale of `480×270` / `3×` of `320×180`, `15 fps`, full 24-bit animated WebP `quality=75`, `minimize_size=True` → `9.6 MiB`).
