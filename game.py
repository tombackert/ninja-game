from functools import partial
from typing import Any, Callable, Dict

import pygame

from scripts.asset_manager import AssetManager, LazyAssetMap
from scripts.audio_service import AudioService
from scripts.atmosphere import Atmosphere
from scripts.boss import EFFECTS, LOOKS, POSES, make_boss
from scripts.clouds import Clouds
from scripts.checkpoints import celebrate as celebrate_checkpoint
from scripts.checkpoints import find_checkpoints
from scripts.checkpoints import touch as touch_checkpoint
from scripts.collectableManager import CollectableManager
from scripts.constants import (
    CALM_CAMERA_BAND_Y,
    CALM_CAMERA_DEADZONE_X,
    CALM_CAMERA_EASE_FRAMES,
    CALM_CAMERA_SNAP,
    BREATH_FRAMES,
    CAMERA_EASE_FRAMES,
    FALL_CAMERA_EASE_FRAMES,
    FALL_CAMERA_LEAD,
    FALL_CAMERA_PACE_FRAMES,
    JUMP_VELOCITY,
    LEAF_SPAWNER_CLOUD_COUNT,
    MAX_FALL_SPEED,
    QUICK_RESTART_TRANSITION,
    TRANSITION_START,
)
from scripts.displayManager import DisplayManager
from scripts.entities import Enemy, Player
from scripts.enemy_kinds import KINDS, SPAWNER_IDS, kind_for_variant
from scripts.entity_id import EntityIDGenerator
from scripts.hazards import HazardSystem
from scripts.heap import frozen_heap
from scripts.item_blocks import ItemBlockSystem
from scripts.keyboardManager import KeyboardManager
from scripts.particle_system import ParticleSystem
from scripts.projectile_system import ProjectileSystem
from scripts.replay import ReplayManager
from scripts.rng_service import RNGService
from scripts.safe_start import safe_zones
from scripts.settings import CAMERA_ZOOM_SIZES, settings
from scripts.tilemap import Tilemap
from scripts.timer import Timer
from scripts.world_feedback import PopupSystem

# Enemy animations by action: (frames per image, loops); shoot plays once
ENEMY_ANIMATIONS = {"idle": (6, True), "run": (4, True), "alert": (6, True), "shoot": (6, False)}


def _build_game_assets(am: AssetManager) -> LazyAssetMap:
    """Create a lazy asset map for ``Game`` backed by ``AssetManager``.

    All keys (tiles, enemy kinds, player skins) are registered up front so
    membership checks (`key in game.assets`) match the eager dict, while each
    image/animation loads only when first requested (or warmed by menu preload).
    """
    loaders: Dict[str, Callable[[], Any]] = {
        "grass": partial(am.get_image_frames, "tiles/grass"),
        "stone": partial(am.get_image_frames, "tiles/stone"),
        "sand": partial(am.get_image_frames, "tiles/sand"),
        "mars": partial(am.get_image_frames, "tiles/mars"),
        "jungle": partial(am.get_image_frames, "tiles/jungle"),
        "reef": partial(am.get_image_frames, "tiles/reef"),
        "wreck": partial(am.get_image_frames, "tiles/wreck"),
        "spikes": partial(am.get_image_frames, "tiles/spikes"),
        "crumble": partial(am.get_image_frames, "tiles/crumble"),
        "flamejet": partial(am.get_image_frames, "tiles/flamejet"),
        "moving_platform": partial(am.get_image_frames, "tiles/moving_platform"),
        "moving_platform_body": partial(am.get_image_frames, "tiles/moving_platform_body"),
        "sawblade": partial(am.get_image_frames, "tiles/sawblade"),
        "sawblade_spin": partial(am.get_image_frames, "tiles/sawblade_spin"),
        "spring": partial(am.get_image_frames, "tiles/spring"),
        "spring_anim": partial(am.get_image_frames, "tiles/spring_anim"),
        "item_block": partial(am.get_image_frames, "tiles/item_block"),
        "water/surface": partial(am.get_image_frames, "water/surface"),
        "player": partial(am.get_image, "entities/player.png"),
        "background": partial(am.get_image, "background-big.png"),
        "clouds": partial(am.get_image_frames, "clouds"),
        "enemy/idle": partial(am.get_animation, "entities/enemy/idle", img_dur=6),
        "enemy/run": partial(am.get_animation, "entities/enemy/run", img_dur=4),
        "particle/leaf": partial(am.get_animation, "particles/leaf", img_dur=20, loop=False),
        "particle/particle": partial(am.get_animation, "particles/particle", img_dur=6, loop=False),
        "particle/drop": partial(am.get_animation, "particles/drop", img_dur=6, loop=False),
        "particle/bubble": partial(am.get_animation, "particles/bubble", img_dur=7, loop=False),
        "breath": partial(am.get_image, "breath.png"),
        "breath-low": partial(am.get_image, "breath-low.png"),
        "coin": partial(am.get_animation, "collectables/coin", img_dur=6),
        "flag": partial(am.get_image_frames, "tiles/collectables/flag"),
        "checkpoint": partial(am.get_image_frames, "tiles/collectables/checkpoint"),
        "gun": partial(am.get_image, "gun.png"),  # the enemies' gun (the ninja's weapons: scripts/item_fx.py)
        "star": partial(am.get_image, "star.png"),
        "projectile": partial(am.get_image, "projectile.png"),
    }
    # Each enemy kind's own character and animations (tools/gen_enemy_art.py);
    # the gunner is the default enemy. A kind without an alert or shoot
    # animation shows its idle one (Enemy.set_action).
    for kind in KINDS:
        if kind == "gunner":
            continue
        for action, (img_dur, loop) in ENEMY_ANIMATIONS.items():
            rel_dir = f"entities/enemy/{kind}/{action}"
            if am.has_image_dir(rel_dir):
                # the jumper's run is one hop, held on its landing pose after
                once = (kind, action) == ("jumper", "run")
                loaders[f"enemy/{kind}/{action}"] = partial(
                    am.get_animation, rel_dir, img_dur=img_dur, loop=loop and not once
                )
    # The bosses, the gates of their halls and their effects (tools/gen_boss_art.py, tools/gen_shadow_art.py)
    from scripts.guardians import GUARDIANS

    for look in LOOKS:
        for pose in POSES:
            loaders[f"boss/{look}/{pose}"] = partial(am.get_image_frames, f"entities/boss/{look}/{pose}")
    for guardian in GUARDIANS.values():
        for name in guardian.frames():
            loaders[f"boss/{name}"] = partial(am.get_image_frames, f"entities/boss/{name}")
        for name in (f"{guardian.HALL.PICTURE}/back", f"{guardian.HALL.PICTURE}/front"):
            loaders[f"boss/{name}"] = partial(am.get_image, f"entities/boss/{name}.png")
        for layer in guardian.HALL.VIEW:
            for light in ("", "_red") if guardian.HALL.TURNS else ("",):
                name = f"{guardian.HALL.PICTURE}/view_{layer.name}{light}"
                loaders[f"boss/{name}"] = partial(am.get_image, f"entities/boss/{name}.png")
    for name in EFFECTS:
        loaders[f"boss/{name}"] = partial(am.get_image_frames, f"entities/boss/{name}")
    for name in ("back", "front"):
        loaders[f"boss/hall/{name}"] = partial(am.get_image, f"entities/boss/hall/{name}.png")
    # Register every store skin's animation set lazily (only equipped / used skins decode)
    for skin_path in CollectableManager.SKIN_PATHS:
        base = f"entities/player/{skin_path}"
        loaders[f"player/{skin_path}/idle"] = partial(am.get_animation, f"{base}/idle", img_dur=6)
        loaders[f"player/{skin_path}/run"] = partial(am.get_animation, f"{base}/run", img_dur=4)
        loaders[f"player/{skin_path}/jump"] = partial(am.get_animation, f"{base}/jump")
        loaders[f"player/{skin_path}/fall"] = partial(am.get_animation, f"{base}/fall", img_dur=6)
        loaders[f"player/{skin_path}/dash"] = partial(am.get_animation, f"{base}/dash", img_dur=3)
        # The tuck turning over; picked by how far it has turned (Player._advance_roll)
        loaders[f"player/{skin_path}/roll"] = partial(am.get_animation, f"{base}/roll", img_dur=1)
        loaders[f"player/{skin_path}/slide"] = partial(am.get_animation, f"{base}/slide")
        loaders[f"player/{skin_path}/wall_slide"] = partial(am.get_animation, f"{base}/wall_slide")
        loaders[f"player/{skin_path}/swim"] = partial(am.get_animation, f"{base}/swim", img_dur=8)
    return LazyAssetMap(loaders)


class Game:
    """World state and simulation: level, entities and systems.

    `GameState` (see app.py) drives it each frame: `step()` advances the
    world one tick and `scripts.renderer.Renderer` draws it.
    """

    allow_camera_zoom: bool = True

    def __init__(self, fullscreen=True, *, audio=None, replay=None, level=None):
        pygame.init()

        dm = DisplayManager()
        self.BASE_W = dm.BASE_W
        self.BASE_H = dm.BASE_H
        self.WIN_W = dm.WIN_W
        self.WIN_H = dm.WIN_H

        self.screen = self._open_window(fullscreen)
        self.WIN_W, self.WIN_H = self.screen.get_size()

        # World viewport size in game pixels (independent of canonical BASE_W/BASE_H HUD size).
        self.view_w, self.view_h = self._target_view_size()

        # World buffers have one spare column/row: the renderer draws at
        # floor(scroll) and shifts the upscaled image by the remainder.
        # display_2 has alpha so the background can stay unshifted beneath it.
        self.display = pygame.Surface((self.view_w + 1, self.view_h + 1), pygame.SRCALPHA)
        self.display_2 = pygame.Surface((self.view_w + 1, self.view_h + 1), pygame.SRCALPHA)
        self.display_3 = pygame.Surface((self.BASE_W, self.BASE_H))

        # Clock
        self.clock = pygame.time.Clock()

        # Movement flags
        self.movement = [False, False]

        # Initialize RNG service to ensure it's ready for gameplay

        RNGService.get()

        # Lazy-loaded asset dict backed by shared AssetManager caches.
        am = AssetManager.get()
        self.assets = _build_game_assets(am)

        # Centralized audio service for SFX, ambience, and music.
        # Silent callers (e.g. menu DemoGame) pass their own stub to skip mixer/SFX init at boot.
        self.audio = audio if audio is not None else AudioService.get()

        # Entities
        self.clouds = Clouds(self.assets["clouds"], count=LEAF_SPAWNER_CLOUD_COUNT)
        self.tilemap = Tilemap(self, tile_size=16)

        # Global variables
        self.level = settings.selected_level if level is None else level
        self.screenshake = 0
        # Hit-stop: frames the picture holds after a kill or a hit. Only
        # GameState reads it (it skips its steps); step() never does, so
        # replays, training and the netcode simulate the same with it.
        self.hitstop = 0
        self.timer = Timer(self.level)
        self.popups = PopupSystem()

        # Collectable Manager
        self.start_lives = 3  # lives of the current run's start (Game.load_level)
        self.forget_run()
        self.cm = CollectableManager(self)
        self.cm.load_collectables()

        # Replay / ghost manager
        self.replay = replay if replay is not None else ReplayManager(self)

        # Keyboard Manager
        self.km = KeyboardManager(self)

        self.playerID = 0
        self.playerSkin = settings.selected_skin

        # Load the selected level
        self.load_level(self.level)

        # Debug prints (kept as comments for reference)
        # print(f"id: {self.players[self.playerID].id}")
        # print(f"size: {self.players[self.playerID].size}")

        # Global simulation tick counter for multiplayer synchronization
        # Incremented once per simulation tick in step()
        self.tick = 0

    def _open_window(self, fullscreen: bool) -> pygame.Surface:
        """The window the game shows in: the one that is open, if it has the size."""
        from scripts import gpu_renderer

        if gpu_renderer.active():
            return gpu_renderer.screen_surface()
        pygame.display.set_caption("Ninja Game")
        if fullscreen:
            return pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
        # Every level start builds a new Game: keep a window that is
        # already open at this size (recreating it stalls 5-12 ms)
        screen = pygame.display.get_surface()
        if screen is None or screen.get_size() != (self.WIN_W, self.WIN_H):
            screen = pygame.display.set_mode((self.WIN_W, self.WIN_H))
        return screen

    # Backward compatibility shim for old calls (will be removed):
    def update_sound_volumes(self):  # pragma: no cover - compatibility
        self.audio.apply_volumes()

    @property
    def midway(self) -> bool:
        """Whether a death brings the player back further on than the level's
        start: at a checkpoint banner, or where P saved."""
        start = getattr(self, "level_start", None)
        player = getattr(self, "player", None)
        return start is not None and player is not None and list(player.respawn_pos) != list(start)

    def forget_run(self):
        """A new run: the next load puts everything back in the level, also with
        `respawn` (training episodes, which do not read the map again)."""
        self.same_run = False
        self.hearts_taken: set = set()  # hearts picked up this run (tile px; of a block its tile)
        self.defeated: set = set()  # enemies defeated this run (their spawn)
        # A boss beaten once stays beaten for the run; met once, his entrance is short
        self.boss_beaten = self.boss_met = False
        self.boss_memory = None  # what a guardian learned about this ninja (scripts/guardians/brain.py)

    def load_level(self, map_id, lives=3, respawn=False):
        if respawn:  # Little new on the heap
            self._load_level(map_id, lives, respawn)
        else:
            with frozen_heap():
                self._load_level(map_id, lives, respawn)

    def quick_restart(self) -> None:
        """Start the current level over from tick 0 without reloading the map or
        rebuilding its atmosphere: full lives, reset clock, reset ghost.

        As after a fall back to the start, nothing pays twice: coins and hearts
        taken stay gone and a defeated enemy gives no second coin. A Start Pass
        spent on this level counts for every try at it. A boss stands again, and
        his entrance stays short."""
        self.cm.save_collectables()
        self._load_level(self.level, lives=3, respawn=False, quick=True)

    def _load_level(self, map_id, lives, respawn, quick=False):
        """Within a run the player keeps his coins, so what gave them pays only
        once: taken coins and hearts stay gone. A respawn at the banner
        (`midway`) also leaves enemies and item blocks as they are; at the
        start, where the clock begins again, they are back, but a defeated
        enemy gives no second coin."""
        if quick:
            self.boss_beaten = False
        elif not respawn:
            self.forget_run()
        self.loads = getattr(self, "loads", 0) + 1  # (GameState.catch_up_key)
        # Back at a checkpoint the run goes on, and so do its clock and its ghost;
        # back at the start it begins again
        midway = respawn and self.midway
        if not midway:
            self.timer.reset(map_id)
        if hasattr(self, "popups"):
            self.popups.clear()
        path = "data/maps/" + str(map_id) + ".json"
        same_tiles = (respawn or quick) and self.tilemap.loaded_path == path
        if same_tiles:
            # Tiles only change by extraction (spawners, pickups), boss barriers
            # and crumbling blocks: put those back instead of parsing the map
            # file again (up to ~45 ms)
            if getattr(self.tilemap, "barriers", None):
                self.tilemap.set_barrier(list(self.tilemap.barriers), False)
            if getattr(self, "hazards", None) is not None:
                self.hazards.restore()
            if getattr(self, "item_blocks", None) is not None and not midway:
                self.item_blocks.restore()
            self.tilemap.restore_extracted()
        else:
            self.tilemap.load(path)
            # Worlds can bring their own sky (e.g. desert, Mars) via meta_data
            background = self.tilemap.meta_data.get("background", "background-big.png")
            self.assets["background"] = AssetManager.get().get_image(background)
            # ... and leave the clouds out (e.g. under the sea)
            self.show_clouds = self.tilemap.meta_data.get("clouds", True)
            # The world's parallax layers, ambient particles and light
            # (render-only; built on the first drawn frame)
            self.atmosphere = Atmosphere(background)
            self.atmosphere.read_fine_art(self.assets["background"])
            self.clouds.set_world(self.atmosphere.world)

        # Extract flags
        self.flags = []
        flag_tiles = self.tilemap.extract([("flag", 0)], keep=True)
        for tile in flag_tiles:
            flag_rect = pygame.Rect(tile["pos"][0], tile["pos"][1], 16, 16)
            self.flags.append(flag_rect)

        # Spikes, crumbling blocks and flame jets
        self.hazards = HazardSystem(self.tilemap)
        # Mario-style Item Blocks (run powerups)
        if not (midway and same_tiles):
            self.item_blocks = ItemBlockSystem(self.tilemap)

        # A boss and the gates of his hall
        self.boss = make_boss(self)
        self.talk = None

        # Checkpoints (their banners stay hoisted through a respawn: the tiles are kept)
        self.checkpoints = find_checkpoints(self.tilemap)

        # START LOAD LEVEL
        standing = {enemy.spawn for enemy in self.enemies} if self.same_run else set()
        if self.same_run:
            self.defeated |= self.enemy_spawns - standing
        self.enemy_spawns = set()
        self.enemies = []
        # Only clear players if this is a fresh load, not a respawn
        if not respawn:
            self.players = []

        # Deterministic RNG seeding

        rng = RNGService.get()
        id_gen = EntityIDGenerator.get()

        if respawn:
            # Restore RNG state to ensure deterministic replay
            if hasattr(self, "level_rng_state") and self.level_rng_state is not None:
                rng.set_state(self.level_rng_state)
            # Restore entity ID generator state for deterministic enemy IDs (MP-02)
            if hasattr(self, "level_id_gen_state"):
                id_gen.set_state(self.level_id_gen_state)

            for player in self.players:
                # Enforce strict coordinate reset
                player.pos = list(player.respawn_pos)
                player.air_time = 0
                player.velocity = [0, 0]  # Reset velocity too for safety
                player.breath = BREATH_FRAMES
                player.swim_cooldown = 0
                player.kick_side = 0
                if hasattr(player, "clear_run_powerups"):
                    player.clear_run_powerups()
            for spawner in self.tilemap.extract(SPAWNER_IDS):
                if spawner["variant"] != 0 and (not midway or tuple(spawner["pos"]) in standing):
                    self.enemies.append(self._spawn_enemy(spawner, id_gen.next_id()))
        else:
            # Capture RNG state at start of level
            self.level_rng_state = rng.get_state()
            # Reset and capture entity ID generator state (MP-02)
            id_gen.reset(0)
            self.level_id_gen_state = id_gen.get_state()

            skin = self.playerSkin
            # Lucky Charm gear: +1 life on fresh level start (not on respawn)
            try:
                gear_name = CollectableManager.GEAR[settings.selected_gear]
            except (IndexError, AttributeError):
                gear_name = "None"
            if gear_name == "Lucky Charm" and self.cm.lucky_charm > 0:
                lives += 1
            # A new run: hearts take lives back up to this
            self.start_lives = lives
            for spawner in self.tilemap.extract(SPAWNER_IDS):
                if spawner["variant"] == 0:
                    player = Player(
                        self,
                        spawner["pos"],
                        (8, 15),
                        id_gen.next_id(),
                        lives=lives,
                        respawn_pos=list(spawner["pos"]),
                    )
                    player.skin = skin
                    player.air_time = 0
                    self.players.append(player)
                else:
                    self.enemies.append(self._spawn_enemy(spawner, id_gen.next_id()))
            self.saves = 1
            # Where the run began: how far it got is measured from here (game over)
            self.level_start = list(self.players[0].pos) if self.players else None

            # Set the current player if there are any players
            if self.players:
                self.player = self.players[self.playerID]
                # Lucky Charm passive companion on fresh start
                if gear_name == "Lucky Charm" and self.cm.lucky_charm > 0:
                    self.player.grant_run_gear("Lucky Charm")
                # Optional Start Pass: bring Armory-focused weapon/gear for this attempt (still lost on hit!)
                self._apply_start_pass(map_id, again=quick)
            # The start, the banner and the flag are safe from enemies (scripts/safe_start.py)
            spawns = [p.respawn_pos for p in self.players]
            self.safe_zones = safe_zones(self.tilemap, spawns, self.checkpoints, self.flags)
        # END LOAD LEVEL

        # Systems / collections (post-refactor additions)
        self.projectiles = ProjectileSystem(self)
        self.particle_system = ParticleSystem(self)
        # Backward compatibility aliases so existing code that directly
        # appends to game.particles / game.sparks continues to work.
        self.particles = self.particle_system.particles
        self.sparks = self.particle_system.sparks

        self.dead = 0
        self.hitstop = 0
        self.screenshake = 0
        if self.players:
            # Set using canonical name; alias still supports legacy code.
            self.player.lives = lives
        # The camera starts on the ninja: the iris opens there (scripts/transitions.py)
        self.scroll = [0, 0]
        if getattr(self, "player", None) is not None:
            self.snap_camera()
        self.transition = QUICK_RESTART_TRANSITION if quick else TRANSITION_START
        self.endpoint = False
        # The level end (GameState starts it at the flag) and the level card,
        # which a respawn or quick restart does not show again
        self.outro = None
        self.flag_raised = False  # multiplayer: somebody of the team is there
        if not respawn and not quick:
            self.level_card = 0
            self._card_text = None
        else:
            self.level_card = None

        self.cm.load_collectables_from_tilemap(self.tilemap, same_run=self.same_run)
        self.same_run = True
        # Initialise replay state now that level and player exist
        player_ref = getattr(self, "player", None)
        if player_ref is not None:
            try:
                if midway:
                    self.replay.on_midway_respawn()
                else:
                    self.replay.on_level_load(self.level, player_ref)
            except Exception:
                pass

    def _apply_start_pass(self, map_id, again=False) -> None:
        """Consume 1 Start Pass (if owned) on a fresh non-tutorial level start to
        equip the player's Armory-focused Weapon & Gear (subject to lose-on-hit).
        `again` (a quick restart): only the one this level began with, at no cost."""
        if again:
            if not self.start_pass:
                return
        else:
            self.start_pass = False
            if map_id == 0 or getattr(self.cm, "start_token", 0) <= 0:
                return
        try:
            wname = CollectableManager.WEAPONS[settings.selected_weapon]
        except (IndexError, TypeError):
            wname = "Default"
        try:
            gname = CollectableManager.GEAR[settings.selected_gear]
        except (IndexError, TypeError):
            gname = "None"
        has_w = wname != "Default" and self.cm.get_amount(wname) > 0
        has_g = gname not in ("None", "Lucky Charm") and self.cm.get_amount(gname) > 0
        if not has_w and not has_g:
            return
        if not again:
            self.start_pass = True
            self.cm.start_token -= 1
            self.cm.save_collectables()
        if has_w:
            self.player.grant_run_weapon(wname)
        if has_g:
            if gname == "Super Star":
                self.player.grant_super_star()
            else:
                self.player.grant_run_gear(gname)
        from scripts.world_feedback import BIG_LIFE, GOLD, emit_popup

        emit_popup(self, "START PASS!", (self.player.rect().centerx, self.player.rect().top - 6), GOLD, life=BIG_LIFE)

    def _spawn_enemy(self, spawner, entity_id):
        """The enemy of a spawner tile; its variant names the kind (scripts/enemy_kinds.py)."""
        enemy = Enemy(self, spawner["pos"], (8, 15), entity_id, kind=kind_for_variant(spawner["variant"]))
        enemy.pays = enemy.spawn not in self.defeated
        self.enemy_spawns.add(enemy.spawn)
        return enemy

    def apply_inputs(self, inputs):
        """Map input names (left/right/jump/dash/roll/shoot) onto the player."""
        self.movement = [False, False]
        for key in inputs:
            if key == "left":
                self.movement[0] = True
            elif key == "right":
                self.movement[1] = True
            elif key == "jump":
                self.player.jump()
            elif key == "dash":
                self.player.dash()
            elif key == "roll":
                self.player.roll()
            elif key == "shoot":
                self.player.shoot()

    def step(self):
        """Advance the world by one simulation tick.

        The single source of truth for update order. Every single-player
        loop (GameState, legacy run, TrainingEnv, prediction re-simulation)
        calls this, so all of them consume the shared RNG identically.
        Rendering must never touch simulation state.
        """
        self.tick += 1
        self.screenshake = max(0, self.screenshake - 1)

        # Hazards first: their clock is this tick for everything below
        hazards = getattr(self, "hazards", None)
        if hazards is not None:
            hazards.update(self.players, self, enemies=self.enemies)

        self.projectiles.update(self.tilemap, self.players, self.enemies)
        self.clouds.update()

        for enemy in self.enemies.copy():
            kill = enemy.update(self.tilemap, (0, 0))
            if kill:
                self.enemies.remove(enemy)
        if hazards is not None:
            hazards.burn_enemies(self.enemies, self)

        if not self.dead:
            for idx, player in enumerate(self.players):
                # Use list index (not entity ID) to match playerID selection
                if idx == self.playerID:
                    player.update(self.tilemap, (self.movement[1] - self.movement[0], 0))
                else:
                    player.update(self.tilemap, (0, 0))
            if not self.dead:  # a checkpoint is no use to a player who just died
                for player in self.players:
                    reached = touch_checkpoint(self.checkpoints, player)
                    if reached is not None and player is self.player:
                        celebrate_checkpoint(self, reached)

        item_blocks = getattr(self, "item_blocks", None)
        if item_blocks is not None and not self.dead:
            item_blocks.update(self.players, self)

        boss = getattr(self, "boss", None)
        if boss is not None:
            boss.update(self.players)

        self.particle_system.update()
        self.cm.update(self.player.rect())

        for flag_rect in self.flags:
            if self.player.rect().colliderect(flag_rect):
                self.endpoint = True

    def _target_view_size(self) -> tuple[int, int]:
        """Target world viewport size in game pixels.

        When ``camera_zoom`` is ``"classic"`` (or ``allow_camera_zoom`` is False),
        starts from ``(self.BASE_W, self.BASE_H)`` so external callers overriding
        ``BASE_W`` / ``BASE_H`` directly (e.g. ``tools/trailer.py``) still work.
        On wider screens (full-screen smartphones), expands ``view_w`` to match
        the screen's aspect ratio while keeping vertical view height unchanged.
        """
        if self.allow_camera_zoom and settings.camera_zoom != "classic":
            w, h = CAMERA_ZOOM_SIZES.get(settings.camera_zoom, (self.BASE_W, self.BASE_H))
        else:
            w, h = self.BASE_W, self.BASE_H
        screen = getattr(self, "screen", None)
        if screen is not None:
            sw, sh = screen.get_size()
            if sw > 0 and sh > 0 and sw * 9 > sh * 16 and sw * h > sh * w:
                w = round(h * sw / sh)
        return (w, h)

    def sync_camera_zoom(self) -> bool:
        """Keep world viewport and buffers aligned with ``settings.camera_zoom``.

        Adjusts ``scroll`` by half the viewport delta so the screen center stays
        locked in world space without a visual jump when toggling zoom live.
        """
        new_w, new_h = self._target_view_size()
        old_w, old_h = self.view_w, self.view_h
        size_changed = (old_w, old_h) != (new_w, new_h)
        buf_size = (new_w + 1, new_h + 1)
        buf_mismatch = self.display.get_size() != buf_size or self.display_2.get_size() != buf_size
        if not size_changed and not buf_mismatch:
            return False
        if size_changed and hasattr(self, "scroll"):
            self.scroll[0] += (old_w - new_w) / 2
            self.scroll[1] += (old_h - new_h) / 2
        self.view_w, self.view_h = new_w, new_h
        self.display = pygame.Surface(buf_size, pygame.SRCALPHA)
        self.display_2 = pygame.Surface(buf_size, pygame.SRCALPHA)
        return True

    start_pass = False  # a Start Pass was spent on this level (_apply_start_pass)
    boss = None  # the level's boss fight (scripts/boss.py)
    talk = None  # a conversation that holds the game (scripts/story.py)

    # Whom the camera follows instead of the player (co-op bubble: the teammate)
    camera_target = None
    camera_pace = 0.0  # px a frame the camera moves along with a fall (_camera_fall)

    def snap_camera(self):
        """Center the camera on the player at once."""
        self.sync_camera_zoom()
        center = (self.camera_target or self.player).rect().center
        self.scroll = [center[0] - self.view_w / 2, center[1] - self.view_h / 2]
        self.camera_pace = 0.0

    def update_camera(self):
        """Ease the camera toward the player (once per tick).

        "classic" always eases back to center the player. "calm" lets the
        player move within a box around the center, follows vertically only
        on the ground (or when the player leaves a band mid-air) and stops once
        it arrives, so the picture stands still more often. Both go along with
        a fall (`_camera_fall`).
        """
        self.sync_camera_zoom()
        target = self.camera_target or self.player
        hall = self.boss.camera if self.boss is not None else None
        fall = self._camera_fall(0.0 if hall is not None else target.velocity[1])
        if hall is not None:  # a boss fight: the picture holds the whole hall
            hall_y = max(hall[1], self.boss.arena.bottom - 0.3 * self.view_h)  # his bar is below the floor
            self.scroll[0] += (hall[0] - self.view_w / 2 - self.scroll[0]) / CAMERA_EASE_FRAMES
            self.scroll[1] += (hall_y - self.view_h / 2 - self.scroll[1]) / CAMERA_EASE_FRAMES
            return
        cx = target.rect().centerx - self.view_w / 2
        cy = target.rect().centery - self.view_h / 2 + FALL_CAMERA_LEAD * fall
        # Nearer than "close" there is less room to lag behind, so the camera follows faster
        tight = min(1.0, self.view_h / CAMERA_ZOOM_SIZES["close"][1])
        calm = settings.camera_style == "calm"
        frames = CALM_CAMERA_EASE_FRAMES if calm else CAMERA_EASE_FRAMES
        frames_y = frames + (FALL_CAMERA_EASE_FRAMES - frames) * abs(fall)
        self.scroll[1] += self.camera_pace
        if not calm:
            self.scroll[0] += (cx - self.scroll[0]) / (frames * tight)
            self.scroll[1] += (cy - self.scroll[1]) / (frames_y * tight)
            return
        tx = min(max(self.scroll[0], cx - CALM_CAMERA_DEADZONE_X * tight), cx + CALM_CAMERA_DEADZONE_X * tight)
        ty = cy
        if not target.collisions["down"]:
            band = CALM_CAMERA_BAND_Y * tight * (1 - abs(fall))
            ty = min(max(self.scroll[1], cy - band), cy + band)
        for axis, goal, ease in ((0, tx, frames), (1, ty, frames_y)):
            gap = goal - self.scroll[axis]
            if abs(gap) < CALM_CAMERA_SNAP:
                self.scroll[axis] = goal
            else:
                self.scroll[axis] += gap / (ease * tight)

    def _camera_fall(self, speed: float) -> float:
        """How much of a fall the camera is in: 0 on the ground and in a jump,
        1 at full speed (-1 when something throws the player up that fast).

        Easing alone trails behind by CAMERA_EASE_FRAMES of the speed, more in a
        long fall than half the picture is high. So beyond the speed of a jump the
        camera moves with the player (`camera_pace`) and only eases what is left.
        """
        jump = abs(JUMP_VELOCITY)
        share = (abs(speed) - jump) / (MAX_FALL_SPEED - jump)
        goal = 0.0 if self.dead else speed * min(1.0, max(0.0, share))
        self.camera_pace += (goal - self.camera_pace) / FALL_CAMERA_PACE_FRAMES
        return min(1.0, max(-1.0, self.camera_pace / MAX_FALL_SPEED))
