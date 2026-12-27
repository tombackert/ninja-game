# Multiplayer

Server-authoritative multiplayer over UDP. One player hosts (the game spawns a
dedicated server process locally), other players join by friend code over the
internet, or by address on the LAN.

## Playing

### Friend codes (once)

Every installation has a friend code, shown in **Multiplayer** (e.g.
`K7HM-2XRA`). Send yours to your friend once; they add it under
**Join Friend** → **+ Add friend**. The code is the invitation: whoever
knows it can join your game while you host.

### Host (Player A)

1. Start the game: `python app.py`
2. Menu → **Multiplayer** → **Host Game**
3. You enter the currently selected level immediately. The HUD (bottom left)
   shows your code and LAN address, e.g. `Tom | Code K7HM-2XRA | LAN 192.168.178.92:7777`
   (`(not online)` if the rendezvous cannot be reached; LAN play still works).

### Join (Player B)

1. Start the game: `python app.py`
2. Menu → **Multiplayer** → **Join Friend**: friends who are hosting show
   `hosting level N`; select one and press Enter. The game finds the host
   through the rendezvous and opens a direct path (IPv6, LAN or IPv4); the
   HUD shows which one (`via IPv6`).
3. Without the rendezvous: **Join by IP**, type the host's address
   (`192.168.178.92` or `192.168.178.92:7777`) and press Enter. The last
   address is remembered.

Two windows on one machine work the same way: host in the first window, join
`127.0.0.1` in the second.

### CLI shortcuts

```bash
python server.py --port 7777 --level 0        # dedicated server only
python server.py --port 7777 --level 1 --mode duel   # a Shadow Duel in arena 2
python app.py --multiplayer --host <ip> --port 7777 --name Tom
```

### Controls

Same as single player (arrows/WASD move, W/Up jump, Space dash, X shoot the
weapon you found). ESC pauses
locally — the connection stays alive while paused.

**F2** cycles the network HUD (top right): off → status line → status line
plus graphs. The status line rates ping, packet loss (to you / to the
server, mean of the last 10 s), view age (how old the other player you see is, p95) and own-ninja
snaps in the last 10 s, each green / yellow / red by the starting targets
in `docs/design/online-benchmark.md` (section 9). The graphs show the
last 10 s: RTT per snapshot, gaps between arriving snapshots (red ≥ 100 ms),
the interpolation buffer (headroom against the delay, red when starved,
own-ninja snaps as red marks), and what the server reports about your link.

## Rules (multiplayer specific)

Multiplayer plays like the campaign; **Race** and **Co-op** play the same
rules, only Race has friendly fire and ends at the first player at the flag.
The host picks the mode on the host setup screen (Space or left/right
switch it) or in the lobby; the next game hosted starts in the mode hosted
last. The server log records the mode (`session` line, `host_cmd` events).

- **Weapons and gear come from the Mystery Item Blocks**, as in the
  campaign: everybody starts bare-handed, a head-bonk, dash or sword slash
  opens a block, and what pops out is a run powerup (gun, rifle and stars
  with their pickup ammo, sword, grapple hook, shield, Moon Boots, Coin
  Magnet, Super Star, a heart when hurt). A hit knocks the held powerup off
  instead of costing a life (Mario rule); shot empty, the weapon is gone.
- **Each block opens once for everybody.** Whoever opens it first rolls
  the drop from their own save: the items they unlocked in the store (with
  their upgrade levels) and their favorites in the Armory (3x drop weight), so players
  do not need the same unlocks. Only the opener can grab what pops out;
  for everyone else the block is spent until the next round.
- The **Lucky Charm** is the one item worn from the start: owned and the
  favorite gear, it gives +1 life every round. The Start Pass stays single player.
- **Race (PvP):** player projectiles and the sword hit **other players**
  (never the shooter): the hit takes the held powerup, without one a life.
  The first player at the flag wins.
- **Co-op:** no friendly fire — shots and blades pass teammates, enemies
  still die. The round ends when everybody has reached the flag.
- **Coins are your campaign wallet.** Coins you pick up, dash kills,
  stomps and projectile kills on enemies (a coin each), a heart at full
  lives and the level-clear bonus when you reach the flag (as in the
  campaign: by chapter, plus the no-death bonus and the upgraded Lucky
  Charm; no new-best bonus) go into the same coins as in single player.
  The HUD shows your wallet; it is saved on every level change and when
  you leave. Everybody earns into their own save.
- **Co-op bubble** (as in New Super Mario Bros.): if you die while a teammate
  is still on the way, you float back to them in a bubble, through walls: it
  comes in from the edge of their screen and drifts over slowly, and your
  camera is with them meanwhile. Left and right steer it, jump pushes it
  toward the teammate. They pop it by touching it, and you go on from there,
  safe for one second. If nobody is left to pop it (everyone fell, finished or
  left), the whole team starts again from the checkpoint. A checkpoint one
  player reaches counts for the whole team, also for who joins later. **B**
  (right stick press on a controller) gets you into a bubble at any time, to
  be carried past a hard spot or out of a fall: it costs no life and no
  powerup, but the last one on their feet cannot use it.
- Falling off the map costs a life and, in a race, respawns you at your last
  checkpoint with your powerups gone (opened blocks stay opened, and a
  drop still waiting for you stays there); at 0 lives you
  respawn with full lives (arena style). Coins persist across deaths,
  rounds and levels.
- A new round closes every block for everybody and clears all powerups.

What a player brings is their **Armory** (`scripts/weapons/armory.py`): the
client sends its unlocks, upgrade levels and focus once with the connect
request; the server keeps it on the player and rolls their drops from it
(`PlayerItemBlocks` in `scripts/item_blocks.py`). Snapshots carry each
player's run powerups, the opened blocks and the pickups waiting for them.

The bubble (`scripts/bubble.py`) is moved and popped by the server alone, once
per tick; snapshots carry it as the player's `bubble` (protocol 10). While in
one, a client does not predict its own player but interpolates it like a
teammate, and the server leaves the player out of enemies, hazards, coins,
blocks, flags and checkpoints.

## Shadow Duel (1 vs 1)

**Duel** is the third mode on the host setup screen: a Shadow Duel between
two players in one of the duel arenas, no AI. The list on the left shows
the arenas instead of the levels. The host waits on the arena with their
friend code and LAN address on screen until the second player joins; the
match then starts with a countdown, best of 3. A third player cannot join
(the server takes two).

- **Keys** are the duel's against the AI, which are the campaign's: move,
  jump, dash (Space / right mouse), roll, katana (X / left mouse), **Shift**
  block and parry, **C** shuriken. ESC leaves the duel.
- **The host** picks another arena with left / right while waiting or after
  a match, and starts the rematch with Enter.
- When a player leaves, the other waits for a new opponent; the score
  starts again at 0 : 0.

The server runs the duel (`scripts/duel/net_game.py`, `server.py --mode
duel`, `--level` is the arena): the same match (`scripts/duel/match.py`)
and the same rules for turning keys into duel actions
(`scripts/duel/intent.py`) as the duel against the AI, with each player's
inputs in place of the keyboard. Every tick it sends the whole duel to both
clients as `duel_state` (fighters, shuriken, score, phase and the last 8
ticks of events, so a lost packet loses no hit sound). The clients predict
nothing: `scripts/duel/net_state.py` draws the newest states with the duel's
renderer, a few frames late, and sends the keys. A client joins through the
usual multiplayer screen, which hands its connection to the duel once the
server says it runs one.

## Two machines / firewall

The server binds UDP `[::]:7777` (IPv6 and IPv4). On macOS the Application
Firewall must allow Python to accept incoming connections — accept the prompt
on first host (and on first join by code), or check *System Settings → Network
→ Firewall → Options* if joining times out. (Loopback play is never affected.)

## Online play by friend code

See `docs/design/online-connectivity.md` for the design. No game server
runs anywhere: the host's machine is the server, as on the LAN.

1. The host's server learns its addresses with STUN (`stun.cloudflare.com`)
   on its own UDP socket: the IPv6 address it sends from and the public IPv4
   address and port the router maps it to; plus its LAN address. These are
   its *candidates*.
2. Every 2 s it registers its code, name, level, protocol version and
   candidates at the **rendezvous**, a Cloudflare Worker (`rendezvous/`); the
   call also returns join requests waiting for it.
3. The friend's game learns its own candidates the same way and sends them
   with a join request; the rendezvous answers with the host's candidates.
4. Both sides send `punch` packets to all of the other's candidates (every
   100 ms, up to 10 s); each router takes the other side's packets for
   replies. The first candidate that answers is the path; the game connects
   over it with the normal protocol.

The rendezvous only sees codes, names and addresses (presence expires after
15 s); game traffic never passes through it. Each code's secret token is
stored as a hash on first use, so nobody else can host under your code.
Identity and friends live in `data/online.json`.

```bash
cd rendezvous && npm install && npx wrangler dev     # local rendezvous on :8787
python tools/mp_online_e2e.py --rendezvous http://127.0.0.1:8787
python tools/mp_online_e2e.py                       # against the deployed one
cd rendezvous && npx wrangler deploy                 # after npx wrangler login
```

`NINJA_RENDEZVOUS_URL` points the game and server at another rendezvous,
`NINJA_ONLINE_FILE` gives a second game on the same machine its own identity.
If no path answers (both sides behind strict NAT without IPv6), **Join by IP**
over Tailscale is the fallback.

## Architecture

| Piece | File | Role |
| --- | --- | --- |
| Dedicated server | `server.py` | 60 Hz fixed-timestep loop, session log (see [Session logs](#session-logs)) |
| World simulation | `scripts/network/headless_game.py` | Full sim without rendering: players, enemies (AI targets nearest player), projectiles, collectables, respawns |
| Networking (server) | `scripts/network/game_server.py` | Connections, input ingestion, snapshot broadcast (30 Hz, deltas against each client's acked snapshot) |
| Networking (client) | `scripts/network/game_client.py` | Connection lifecycle, input sending, snapshot reconstruction, RTT |
| Client gameplay | `scripts/multiplayer_state.py` | Prediction (rewind+replay), interpolation, world application, HUD |
| Lobby UI | `scripts/multiplayer_menu.py` | Host/Join menu states, server subprocess spawn |
| Netcode metrics | `scripts/network/netstats.py` | Link statistics, metrics, events, session logs |
| Online play | `scripts/network/online.py`, `stun.py` | Friend codes, rendezvous calls, STUN, candidates, hole punching |
| Rendezvous | `rendezvous/src/index.js` | Cloudflare Worker + Durable Object: presence, join requests |

Protocol decisions:

- **One physics step per input.** Every client frame is one input: held
  movement plus the actions pressed in it. The server runs each player one
  physics step per input, in input order, with that input's actions (as the
  Source engine runs player commands), so its trajectory matches the
  client's prediction step for step, however the packets arrive: a tick
  without a new input makes no step for that player, a burst catches up at
  most 2 steps per tick. Before, the server applied the newest movement
  once per tick, and arrival jitter alone made the friend's ninja snap up
  to 200 times a minute (see `docs/design/online-benchmark.md`).
- **Inputs survive loss.** Each packet carries the movement of the 15
  previous ticks (`history`, 16 ticks total in 4 bytes, covering ~267 ms of
  consecutive packet loss); a hole that stays anyway is filled with the
  last movement after 3 ticks. Actions (jump/dash/shoot/roll/bubble) carry a sequence
  number and their tick, are re-sent until the server has run that tick,
  and are deduplicated server-side. Client ticks advance by exactly one
  per input, so they are never resynced to the server's tick.
- **Acks for prediction.** Snapshots carry per-player `acks`: the newest
  input that has run. An O(1) predicted-state ring buffer skips rewind and
  replay whenever server state matches local prediction; on divergence, the
  client rewinds to server state and replays unacked inputs with full
  wall-jump grace parity and smooth visual offset decay.
- **Deltas against the acked snapshot.** Every input carries `snap`, the
  newest snapshot the client has reconstructed; the server keeps its last
  128 broadcasts (~2.1 s at 60 Hz) and sends each client a delta against its
  acked one (as Quake 3 does), or a full snapshot without a usable ack. A lost
  packet only makes the next delta a little larger. Before, deltas went against
  the previous broadcast, and one lost delta made every following one
  unusable until a requested full snapshot arrived.
- **Compact binary wire codec.** Snapshots exclude RNG state, omit player-only
  fields for enemies, use lossless fixed-point 2D vectors for quantized
  coordinates, and compress large packets with zlib (keeping even 48-enemy
  levels well below the 1200 B internet MTU).
- **Remote entities render on a 60 Hz interpolation clock** trailing the
  newest snapshot by an adaptive `INTERP_DELAY` (settling down to 2 ticks ≈
  33 ms on clean 60 Hz links, growing on gaps and snapping cleanly across
  remote respawns).
- **Crumbling blocks sync as cracks.** Snapshots carry every block stepped
  on as `[index, tick it cracked]` (`crumbles`, index into the level's
  crumbling blocks in position order); the fall and the return follow from
  that tick, so a delta carries them only when a block cracks or is back.
  The client takes the server's cracks, adds the ones its own unacked
  inputs cracked (re-simulated in the replay), and shows the blocks at its
  predicted hazard clock: every block falls and comes back on the same tick
  as on the server. Only the local player cracks blocks in the prediction;
  the others' cracks arrive with the snapshots a round trip late, which
  shows their crack a little late but, under 500 ms ping, still before the
  block falls (30 ticks). A block the server keeps away past
  its time (somebody stood inside) comes back when the server says so.
- **Co-op banners come from the server.** Snapshots list the hoisted
  checkpoint banners (`banners`, indices into the level's checkpoints), so
  whoever joins later sees them hoisted, too; the server gives them the
  team's respawn point. The own touch is still shown at once. In a race
  everybody hoists their own, and the list stays empty. Clients that do not
  know the field skip it, so it needed no new protocol version.
- **Collectables sync by stable ID** — extraction order from the level JSON
  (coins, then ammo) is identical on client and server.
- **Packet sequence numbers are per peer**, so a receiver counts loss from
  sequence gaps. Every header carries the sender's send time (for jitter).
- **RTT from every snapshot.** Snapshots carry `holds`: how long each acked
  input has waited on the server. The client measures
  `snapshot arrival - input send - hold`, with kernel receive timestamps
  (`SO_TIMESTAMP`) as arrival times, so the time packets sit in socket
  buffers until the next tick/frame reads them is not counted as ping.
- **Dual stack.** Sockets bind `::` with IPv4 mapped in; peers are plain
  `(host, port)` tuples either way (IPv4 never as `::ffff:a.b.c.d`), host
  names are resolved once. STUN answers arrive on the game socket and go to
  the STUN probe instead of the game.
- **Protocol version.** `connect_request` carries `version`
  (`PROTOCOL_VERSION` in `messages.py`); the server rejects another version
  with a clear reason instead of letting it run with a broken state.
- **The server keeps real time.** A stall of up to 1 s is caught up with
  back-to-back ticks instead of being dropped, so the server world never
  runs slower than the clients' prediction. On macOS the server also lifts
  the "darwin background" state every second: spawned by the packaged app,
  macOS throttled it to timers every ~100 ms (about 30 ticks/s, the world at
  half speed, every own ninja snapping back). Each lift is logged as
  `server_background_lifted`.
- **The hosted server follows its game.** It gets `--parent-pid` and shuts
  down when the host's game exits; closing the window also leaves the
  session cleanly.

## E2E testing

```bash
python tools/mp_e2e.py                                  # as CI runs it, but strict about speed (~50 s)
python tools/mp_e2e.py --level 29 --mode race --seconds 40   # any other level, that long
```

A real server and real games (`app.py`, without a window) play as separate
processes over UDP: host and friend run a level's planned route in co-op to
the flag and begin the next level, a guest drops in halfway and leaves. Level
23 has a crumbling block on the way; the friend follows far enough behind that
it is back and falls once more. The test fails when

- a process crashes, hangs or drops a message it could not handle,
- a snapshot does not arrive as the server sent it (codec, delta chain),
- a player's world differs from the server's for half a second or longer:
  crumbling blocks, Item Blocks, banners, pickups, enemies, shots and whose
  they are, positions, lives, coins, weapons and gear,
- the round does not get to its end, or
- the speed is off: 60 ticks/s, ~60 fps, RTT, ack lag, packet loss. CI only
  shows these (`--lenient`), its runners share their processors.

**New state in the world belongs into this test**: add it to `_world` in
`tools/mp_e2e_bot.py`, and the players must agree with the server on it.
Something that each client simulates only for itself (as crumbling blocks and
parried bullets once were) then shows up as a difference. `--keep-logs`
retains the logs.

Windowed instances can run scripted too:

```bash
NINJA_MP_AUTOPILOT=runner NINJA_MP_METRICS=/tmp/a.jsonl python app.py --multiplayer
```

Patterns: `runner` (moves/jumps/dashes), `shooter` (jumps/shoots), `combat` (moves/jumps/dashes/rolls/shoots).
A server started with `--start-weapon Gun` gives everybody a weapon without
finding one first (a tool option, not a game rule).
`NINJA_MP_METRICS` writes the client's session log to that file.

To test against an emulated bad network, put `tools/mp_netem.py` between a
client and the server (delay, uniform or correlated jitter, independent or
Gilbert-Elliott burst loss, MTU fragmentation, duplication, Wi-Fi doze bursts,
and bidirectional congestion spikes).

## Netbench

```bash
python tools/mp_netbench.py           # 6 network profiles x 3 runs (~3 min)
python tools/mp_netbench.py --check   # fail if any profile regresses past its guardrail
python tools/mp_netbench.py --quick   # 1 short run per profile
python tools/mp_netbench.py --save    # record a new reference point
```

Each run plays a real two-player session: the server, the host's game
client on loopback and the friend's game client behind `tools/mp_netem.py`,
both the real game with a scripted autopilot (`runner` by default, `combat`
with Rifle on Level 9 for `heavy_combat`) and closing their window at
the end. The session logs are reduced to the core metrics (own-ninja snaps
per minute, freezes, view age, inputs per server tick, RTT, loss,
bandwidth, server tick and client reconcile CPU), and the median of the runs
is shown next to the reference point `docs/benchmarks/netbench-baseline.json`.
The netbench fails if any player data file changes during the runs, or (with
`--check`) if any profile violates its guardrail thresholds.

| Profile | Emulates | `mp_netem` / workload settings |
| --- | --- | --- |
| `loopback` | both on one machine | none |
| `internet` | wired lines within Germany | 12 ms delay, 0-4 ms jitter, 0.5 % loss, MTU 1200 |
| `wlan` | friend on Wi-Fi at home | 15 ms, 0-10 ms, 1 %, MTU 1200, 40 ms doze every 500 ms |
| `bad_wlan` | weak Wi-Fi with power-save bursts | 15 ms, 0-25 ms, 2 %, MTU 1200, 80 ms doze every 300 ms |
| `burst_wlan` | bursty Wi-Fi with queue waves & dups | 20 ms, 0-25 ms (corr 0.65), 3 % loss (0.45 burst), 0.5 % dup, MTU 1200, 80 ms doze / 350 ms |
| `heavy_combat` | Level 9 (41 enemies) + Rifle combat on congested internet | 30 ms, 0-20 ms (corr 0.60), 2.5 % loss (0.40 burst), 0.5 % dup, MTU 1200, 85 ms spikes / 2.5 s |

The profiles are starting values until a real session calibrates them.
`mp_netem` adds jitter independently per packet, so it reorders more than a
real line with the same jitter.

## Session logs

Every multiplayer session writes a JSONL log to `data/netlogs/` (newest 20
per role are kept): the game client as `<date>-<time>-client-<name>-<pid>.jsonl`,
the server as `...-server-<pid>.jsonl`. `NINJA_MP_METRICS=<path>` (client) and
`--metrics-file <path>` (server) log to that file instead; `NINJA_NETLOG=0`
(client) and `--no-netlog` (server) turn logging off.

Each line has a `type`:

| Type | When | Content |
| --- | --- | --- |
| `session` | first line | role, name/host/port (client), level/port/tick rate (server) |
| `sample` | every second | flat metrics of that second (below) |
| `event` | when it happens | `event` name, wall-clock `t`, server `tick`, details |
| `summary` | at exit | duration and session totals of counters and link statistics |

Metrics are reported as `<name>_p50`, `_p95`, `_p99` and `_max` over the
second; counters are the count in that second.

**Client sample** (the game client, `scripts/multiplayer_state.py`):

| Field | Meaning |
| --- | --- |
| `rtt_ms_*` | Network RTT, measured from every snapshot (queueing removed); `rtt_hb_ms_*` the same from heartbeats |
| `snap_gap_ms_*`, `stalls` | Real time between arriving snapshots (expected 33 ms); stalls are gaps of 100 ms or more |
| `link_*` | Packet level from the client's side: `link_lost`, `link_loss_pct`, `link_jitter_ms` for server-to-client, `link_rx_bytes`, `link_tx_bytes`, `link_tx_oversize` (packets > 1200 B) |
| `view_age_ms_*` | How old the rendered other players and enemies are: half the RTT + interpolation delay + age of the newest snapshot |
| `interp_delay_ms` | Current adaptive interpolation delay |
| `reconcile_px_*`, `mispredictions`, `corrections`, `respawns` | How far reconciliation moved the own ninja; mispredictions > 0.5 px, corrections > 2 px (a visible snap); a move while the lives change is a respawn, not counted as a snap |
| `reconcile_ms_*` | CPU time of rewind and replay |
| `freeze_ms_*`, `freezes` | How long a remote player stood still while it should move; freezes of 50 ms or more |
| `frame_ms_*`, `frame_hitches` | Real frame intervals; hitches > 25 ms |
| `server_view` | How the server receives this client: `c2s_loss_pct`, `c2s_jitter_ms`, `starved_pct`, `burst_pct`, `no_step_pct`, `multi_step_pct`, `backlog`, `s2c_max_bytes` / `s2c_oversize` (largest packet to this client, packets > 1200 B) |

The older cumulative fields (`interp_underruns`, `remote_frozen_frames`,
`remote_jump_frames`, `net_*`, ...) are still there.

**Server sample** (`server.py`):

| Field | Meaning |
| --- | --- |
| `tick_ms_*`, `tick_interval_ms_*`, `hitches` | Simulation time per tick, time between tick starts; hitches are ticks > 16.7 ms or starting > 33 ms after the previous one |
| `background_lifts` | Times macOS had put the server into background throttling and the server lifted it (see below) |
| `full_bytes_*`, `delta_bytes_*` | Sizes of sent snapshot packets |
| `input_stalls` | Gaps of 100 ms or more between a client's inputs |
| `peers.<id>` | Per client: `c2s_loss_pct`, `c2s_jitter_ms`, `starved_pct` / `burst_pct` (server ticks in which no / 2+ new inputs arrived), `no_step_pct` / `multi_step_pct` (ticks in which the player made no / 2+ physics steps), `backlog` (inputs waiting), `ticks` (counts, also `filled`, `dropped`, `late_actions`), `link` (rx = client to server, tx = server to client), `client` (the client's own summary from its heartbeats) |

Since every client sends its summary with its heartbeat, the host's server
log alone shows how the session went for every player.

**Events:** client `connected`, `joined` (with ms since connecting),
`net_stall`, `correction` (> 8 px), `respawn`, `remote_freeze`, `client_hitch`
(> 50 ms), `disconnected`; server `client_joined`, `client_left`,
`input_stall`, `server_hitch`, `server_background_lifted`.
