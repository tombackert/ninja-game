"""Active gameplay and pause overlay states."""

from __future__ import annotations

from typing import Sequence

import pygame

from scripts import gpu_renderer
from scripts.constants import QUICK_RESTART_TRANSITION
from scripts.input_devices import DEVICES, action_label, prompt
from scripts.states.base import State, draw_veil, opaque_surface, soft_backdrop
from scripts.states.level_complete import LevelCompleteState
from scripts.states.results import GameOverState


def fresh_game_state(level, again: bool = False) -> "GameState":
    """A new run of `level` from its start, with full lives and a fresh timer.

    A named map (str, app.py --map) is loaded by name; a campaign level is
    selected in the settings first, as the menu's Play does. `again`: one more
    try right away (R on the screens after a run), without the level card.
    """
    if isinstance(level, str):
        state = GameState(level=level)
    else:
        from scripts.settings import settings

        settings.selected_level = level
        state = GameState()
    if again:
        state.game.level_card = None
        state.game.transition = QUICK_RESTART_TRANSITION
    return state


class GameState(State):
    gpu_native = True
    name = "GameState"

    def __init__(self, level=None, game=None) -> None:
        """`game`: a Game to drive instead of a new one (the level editor's playtest)."""
        from game import Game

        # Underlying Game object (entities, systems, assets)
        self._game = game if game is not None else Game(fullscreen=False, level=level)
        # Death log (scripts/death_log.py): only when app.main() switched it on
        from scripts import death_log

        log = death_log.current()
        if log is not None:
            log.bind(self._game)
        # Allow renderer to query state flags (performance HUD toggle) without tight coupling
        try:
            self._game.state_ref = self  # type: ignore[attr-defined]
        except Exception:
            pass
        # The world as it stood at the flag (or the last death), without
        # HUD: the backdrop of the screen that follows (taken by render())
        self.level_complete_capture: pygame.Surface | None = None
        self._game.talks = True  # somebody is here to read them (scripts/story.py)
        self._coins_at_start = self._game.cm.coins
        self._deaths_in_run = 0
        self._accum = 0.0  # placeholder for future fixed timestep accumulator
        self._initialized_audio = False
        # Hit-stop (Game.hitstop): input that comes in while the picture
        # holds waits for the next step, and the held time is left out of
        # the run's timer
        self._held_actions: list[str] = []
        self._held_events: list[pygame.event.Event] = []
        self._hold_ticks: int | None = None
        # Input buffering (jump/dash buffer + wall-jump grace): GameState-level
        # only so Game.step() physics stay unchanged for routes and replays.
        from scripts.input_buffer import InputBuffer

        self._input_buffer = InputBuffer()
        # One death sound per death, one fanfare per cleared level
        self._death_heard = False
        self._clear_heard = False
        self._boss_playing = False  # the boss music (_boss_music)
        self.request_pause = False
        self.game_over = False  # the last life is gone: GameOverState took over
        # Performance HUD (timings + counts) toggle (F1) - start disabled to match legacy debug overlay test expectation
        self.perf_enabled = False
        # Backward-compatible alias for existing test referencing debug_overlay
        self.debug_overlay = self.perf_enabled

    @property
    def game(self):  # convenience
        return self._game

    @property
    def catch_up_key(self) -> object | None:
        """The world keeps real time below 60 FPS, but not through a level load."""
        if getattr(self._game, "_paused_freeze", False):
            return None
        return (self, getattr(self._game, "loads", 0))

    # ------------------------------------------------------------------
    # Lifecycle
    def on_enter(self, previous: "State | None") -> None:  # pragma: no cover - simple side-effect
        # Start background music / ambience (skip when under test to avoid mixer issues).
        import os

        # Initialize RNG service to ensure it's ready for gameplay
        from scripts.rng_service import RNGService

        RNGService.get()

        if os.environ.get("NINJA_GAME_TESTING") != "1" and not self._initialized_audio:
            try:  # Best-effort; audio is ancillary.
                # Each world + finale has its own 44.1 kHz stereo OGG track & ambient loop
                meta = getattr(getattr(self._game, "tilemap", None), "meta_data", {}) or {}
                has_water = bool(getattr(getattr(self._game, "tilemap", None), "water", None))
                self._game.audio.play_world(meta, getattr(self._game, "level", None), has_water)
                self._game.audio.set_underwater(False, immediate=True)
                if has_water and hasattr(self._game.audio, "preload_underwater_ambience"):
                    self._game.audio.preload_underwater_ambience()  # now, not on the first dive
                self._game.audio.set_wall_slide(False)
                self._game.audio.reset_combo()
                self._initialized_audio = True
            except Exception:  # pragma: no cover - audio optional in CI
                pass

    def on_exit(self, next_state: "State | None") -> None:  # pragma: no cover - simple persistence
        # Stop continuous gameplay sound loops cleanly when leaving the level
        try:
            audio = getattr(self._game, "audio", None)
            if audio is not None:
                if hasattr(audio, "set_wall_slide"):
                    audio.set_wall_slide(False)
                if hasattr(audio, "set_underwater"):
                    audio.set_underwater(False)
        except Exception:
            pass
        # Persist collectables & best times when leaving game state entirely (not just pausing).
        try:
            from scripts import death_log

            # (a game over already ended the attempt with its death line)
            if not self._game.endpoint and not self.game_over:
                death_log.record_quit(self._game)
        except Exception:  # pragma: no cover - logging never blocks leaving
            pass
        try:
            self._game.cm.save_collectables()
            # Commit any pending replay if we finished a level?
            # Actually, replay commit happens on level completion, which is inside update() usually.
            # But if we quit, we might want to abort.
            replay = getattr(self._game, "replay", None)
            if replay:
                replay.recording = None  # Abort on exit without finish
        except Exception:  # pragma: no cover
            pass

    def quick_restart(self) -> bool:
        """One-key instant restart (R): back at the start with full lives,
        clock at zero, fresh ghost, and a snappy ~133 ms transition.
        Returns whether it did: not at the flag, in a conversation or after a game over."""
        g = self._game
        if g.endpoint or g.talk is not None or self.game_over:
            return False
        from scripts import death_log

        death_log.record_restart(g)
        g.quick_restart()
        self._deaths_in_run = 0  # (the coins found stay found: _coins_at_start goes on)
        self._hold_ticks = None
        self._held_actions, self._held_events = [], []
        self._input_buffer.reset()
        self._death_heard = False
        self._clear_heard = False
        self.level_complete_capture = None
        try:
            audio = getattr(g, "audio", None)
            if audio is not None:
                if hasattr(audio, "set_wall_slide"):
                    audio.set_wall_slide(False)
                if hasattr(audio, "set_underwater"):
                    audio.set_underwater(False, immediate=True)
                if hasattr(audio, "reset_combo"):
                    audio.reset_combo()
                if self._boss_playing:
                    meta = getattr(getattr(g, "tilemap", None), "meta_data", {}) or {}
                    has_water = bool(getattr(getattr(g, "tilemap", None), "water", None))
                    audio.play_world(meta, getattr(g, "level", None), has_water)
        except Exception:
            pass
        self._boss_playing = False
        return True

    def continue_run(self) -> None:
        """Go on from the last checkpoint after a game over, with full lives.

        It counts as one more death of the same run: the clock and the coins
        go on, the level stays as the player left it (Game._load_level), and
        there is no no-death bonus. GameOverState sets this state again."""
        from scripts import death_log

        g = self._game
        self._deaths_in_run += 1
        g.load_level(g.level, g.start_lives, respawn=True)
        death_log.record_continue(g)
        g.movement = [False, False]  # (keys let go on the game over screen were not seen here)
        self.game_over = False
        self.level_complete_capture = None
        self._hold_ticks = None
        self._held_actions, self._held_events = [], []
        self._input_buffer.reset()
        self._death_heard = False
        self._initialized_audio = False  # the music comes back (on_enter)
        self._boss_playing = False

    def _holding(self) -> bool:
        return getattr(self._game, "hitstop", 0) > 0

    def handle_actions(self, actions: Sequence[str]) -> None:
        # Reset per-frame toggles
        self.request_pause = False
        for act in actions:
            if act == "pause_toggle" and self._game.talk is not None:
                self._game.talk.skip()
            elif act == "pause_toggle":
                self.request_pause = True
            elif act == "debug_toggle":
                self.perf_enabled = not self.perf_enabled
                self.debug_overlay = self.perf_enabled  # keep alias in sync

        if self._game.talk is not None:  # (`handle` turns its pages)
            return
        # After the flag the ninja takes no more input (the run is over)
        if self._game.endpoint:
            actions = []
        # During a hit-stop no tick runs, so the replay records nothing: the
        # actions wait for the next frame that steps
        if self._holding():
            self._held_actions.extend(a for a in actions if a not in ("pause_toggle", "debug_toggle"))
            return
        if self._held_actions:
            actions = self._held_actions + list(actions)
            self._held_actions = []

        # Pass actions to replay system
        replay = getattr(self._game, "replay", None)
        player = getattr(self._game, "player", None)
        # (the recorded run ends with the ninja at the flag, not with its somersault)
        cheered = getattr(getattr(self._game, "outro", None), "cheered", False)
        if replay and player and not cheered:
            replay.update(player, list(actions))

    def _on_jump_press(self) -> None:
        player = getattr(self._game, "player", None)
        if player is None:
            return
        if self._input_buffer.press_jump(player):
            self._game.audio.play(player.jump_kind)

    def _on_dash_press(self) -> None:
        player = getattr(self._game, "player", None)
        if player is None:
            return
        self._input_buffer.press_dash(player)

    def _record_buffered_action(self, action: str) -> None:
        replay = getattr(self._game, "replay", None)
        if replay is None:
            return
        recording = getattr(replay, "recording", None)
        if recording is None or not recording.data.inputs:
            return
        last = recording.data.inputs[-1]
        if last.get("tick") == replay.tick_counter - 1 and action not in last["inputs"]:
            last["inputs"].append(action)

    # Raw event handling (for continuous movement / jump / dash until migrated to action axes)
    def handle(self, events: Sequence[pygame.event.Event]) -> None:  # pragma: no cover - thin delegation
        # Delegate to legacy KeyboardManager in batch-processing mode to update movement flags
        if self._game.endpoint:  # the run is over: no jumps or dashes from the keys
            self._input_buffer.reset()
            outro = getattr(self._game, "outro", None)
            pressed = any(e.type in (pygame.KEYDOWN, pygame.MOUSEBUTTONDOWN) for e in events)
            if pressed and outro is not None and hasattr(outro, "hurry"):
                outro.hurry()
            return
        if self._game.talk is not None:
            self._talk_keys(events)
            return
        if self._holding():
            self._held_events.extend(events)
            return
        if self._held_events:
            events = self._held_events + list(events)
            self._held_events = []
        km = getattr(self._game, "km", None)
        if km and hasattr(km, "process_events"):
            try:
                km.process_events(
                    events,
                    on_jump=self._on_jump_press,
                    on_dash=self._on_dash_press,
                    on_restart=self.quick_restart,
                )
            except Exception:
                pass

    def _talk_keys(self, events) -> None:
        """Keys during a conversation: a menu or action key goes on, and the ninja
        keeps track of the run keys (held or let go for when it ends)."""
        from scripts.bindings import as_key, is_key

        g = self._game
        self._input_buffer.reset()
        for event in map(as_key, events):
            if event.type in (pygame.KEYDOWN, pygame.KEYUP):
                down = event.type == pygame.KEYDOWN
                for index, side in enumerate(("left", "right")):
                    if is_key(event.key, side):
                        g.movement[index] = down
                if not down:
                    continue
                go = event.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE)
                if not go and not any(is_key(event.key, act) for act in ("jump", "dash", "shoot")):
                    continue
            elif event.type != pygame.MOUSEBUTTONDOWN:
                continue
            if g.talk.next() or g.talk.done:
                g.audio.play("menu_move")

    def update(self, dt: float) -> None:
        """Full simulation step (logic-only; rendering handled in render()).

        Level flow, camera and death/respawn, then one `Game.step()`.
        Visual layering & HUD composition live in `Renderer`.
        """
        g = self._game
        # Update Audio Service (Ducking)
        g.audio.update()

        # If a PauseState render is freezing this frame, skip simulation changes.
        if getattr(g, "_paused_freeze", False):
            return

        # The level card and the end of a run (level end, game over) go on
        # through a hit-stop (scripts/transitions.py)
        if getattr(g, "level_card", None) is not None:
            g.level_card += 1
        if getattr(g, "outro", None) is not None:
            g.outro.tick()
            if g.endpoint:
                self._celebrate(g)

        # Hit-stop: hold the picture (no camera move, no tick) and take the
        # held frames out of the run's time
        if self._hold_frame(g):
            return

        replay_mgr = getattr(g, "replay", None)

        # --- Core time & housekeeping --- (the clock stops at the flag, or
        # when the last life goes)
        if not g.endpoint and getattr(g, "outro", None) is None:
            g.timer.update(g.level)

        # --- Level completion (endpoint is set by Game.step's flag check) ---
        from scripts import death_log
        from scripts.constants import (
            DEAD_ANIM_FADE_START,
            RESPAWN_DEAD_THRESHOLD,
            TRANSITION_MAX,
        )
        from scripts.level_cache import list_levels

        if g.endpoint:
            if getattr(g, "outro", None) is None:  # the flag was set from outside step()
                self._begin_clear(g)
            g.movement = [False, False]  # the ninja comes to a stop
            g.transition = min(TRANSITION_MAX, g.transition + 1)  # (tools wait for it)
            # (its last picture is drawn first: the next screen goes on from it)
            if g.outro.done and (self.level_complete_capture is not None or not hasattr(self, "_renderer")):
                # Level advance logic
                best_before = g.timer.best_time
                old_best_val = g.timer.update_best_time()
                is_new_best = old_best_val is not None

                if replay_mgr:
                    replay_mgr.commit_run(new_best=is_new_best)
                death_log.record_clear(g)

                # Award level-clear coin bonus (rebalanced economy)
                from scripts.collectableManager import level_clear_bonus

                no_death = self._deaths_in_run == 0 and getattr(g.player, "lives", 0) >= getattr(g, "start_lives", 3)
                clear_info = level_clear_bonus(g.level, no_death=no_death, new_best=is_new_best, cm=g.cm)
                g.cm.coins += clear_info["total"]
                from scripts import companions

                joined = companions.join(g.cm, companions.golds(g.timer.best_times))
                g.cm.save_collectables()

                # Identify next level
                levels = list_levels()
                try:
                    current_level_index = levels.index(g.level)
                except ValueError:
                    current_level_index = 0

                next_level = None
                if g.level not in levels:
                    pass  # a named map outside the campaign: nothing comes after it, nothing unlocks
                elif current_level_index < len(levels) - 1:
                    next_level = levels[current_level_index + 1]
                    # Unlock next level
                    from scripts.progress_tracker import get_progress_tracker

                    get_progress_tracker().unlock(next_level)
                    # settings.set_level_to_playable(next_level) # handled by tracker now

                # Transition to Level Complete State
                if self.manager:
                    old_best_str = g.timer.format_time(old_best_val) if is_new_best else None
                    self.manager.set(
                        LevelCompleteState(
                            current_level=g.level,
                            next_level=next_level,
                            time_str=g.timer.text,
                            best_time_str=g.timer.best_time_text,
                            new_best=is_new_best,
                            old_best_str=old_best_str,
                            time_ms=g.timer.elapsed_time,
                            old_best_ms=best_before,
                            coins=g.cm.coins - self._coins_at_start,
                            bonus=clear_info,
                            backdrop=self.level_complete_capture,
                            confetti=g.outro.confetti,
                            joined=joined,
                        )
                    )

        if g.transition < 0:
            g.transition += 1

        # --- Camera Update ---
        # Moved from Renderer.render so timers stay frozen while paused
        if hasattr(g, "player") and g.player:
            g.update_camera()

        # --- Death / respawn handling ---
        # Every death ends here, so the death log writes its line here, once
        # per death; the places where a death starts only name the cause.
        # (Note: legacy attribute 'lifes' renamed to 'lives' internally; we access both defensively.)
        # (A hit after the flag costs nothing: the level is cleared.)
        player_lives_attr = getattr(g.player, "lives", getattr(g.player, "lifes", 0))
        if player_lives_attr < 1 and not g.endpoint:
            g.dead += 1
            death_log.set_cause(g, "out_of_lives")  # unless R or a fall named one first
            if getattr(g, "outro", None) is None:
                self._begin_game_over(g)
        if g.dead and not g.endpoint:
            self._input_buffer.reset()
            g.dead += 1
            if g.dead >= DEAD_ANIM_FADE_START:
                g.transition = min(TRANSITION_MAX, g.transition + 1)
            if g.dead > RESPAWN_DEAD_THRESHOLD and player_lives_attr >= 1:
                # (load_level starts the replay recording over: nothing to abort here)
                self._deaths_in_run += 1
                death_log.record_death(g, restart=False)
                g.load_level(g.level, player_lives_attr, respawn=True)
            outro = getattr(g, "outro", None)
            if g.dead > RESPAWN_DEAD_THRESHOLD and player_lives_attr < 1 and (outro is None or outro.done):
                death_log.record_death(g, restart=True)
                if self.manager:
                    self.game_over = True
                    self.manager.set(
                        GameOverState(
                            level=g.level,
                            time_ms=g.timer.elapsed_time,
                            coins=g.cm.coins - self._coins_at_start,
                            best_time_str=g.timer.best_time_text,
                            backdrop=self.level_complete_capture,
                            progress=self._run_progress(g),
                            run=self if getattr(g.player, "checkpoints_reached", None) else None,
                        )
                    )
                    return
                # Without a state manager (tests, headless drivers) the level starts over
                g.load_level(g.level)

        # --- Input (legacy direct keyboard polling) ---
        # Retain existing KeyboardManager driven movement until action-based movement introduced.
        if hasattr(g, "km"):
            try:
                # Only mouse polling here; keyboard handled via handle(events)
                g.km.handle_mouse_input()
            except Exception:  # pragma: no cover - input optional in headless tests
                pass

        # --- Transition visual state (logic portion) ---
        if g.transition:
            # Only the numeric transition value is advanced here; actual
            # drawing of the transition effect occurs in Renderer.render.
            pass

        # --- World simulation (shared with TrainingEnv and prediction) ---
        was_wall_slide = False
        if g.dead or g.endpoint:
            self._input_buffer.reset()
        elif hasattr(g, "player") and g.player is not None:
            fired = self._input_buffer.consume_buffered(g.player)
            if "jump" in fired:
                g.audio.play(g.player.jump_kind)
                self._record_buffered_action("jump")
            if "dash" in fired:
                self._record_buffered_action("dash")
            was_wall_slide = bool(g.player.wall_slide)

        g.step()
        if replay_mgr:
            replay_mgr.step_ghost()

        if g.dead or g.endpoint:
            self._input_buffer.reset()
        elif hasattr(g, "player") and g.player is not None:
            self._input_buffer.after_step(g.player, was_wall_slide=was_wall_slide)

        if g.endpoint and getattr(g, "outro", None) is None:
            self._begin_clear(g)
        self._event_sounds(g)
        self._reactive_audio(g)
        self._boss_music(g)

    @staticmethod
    def _reactive_audio(g) -> None:
        """Drive underwater LPF crossfade and continuous wall-slide scrape from player state."""
        player = getattr(g, "player", None)
        audio = getattr(g, "audio", None)
        if player is None or audio is None:
            return
        set_uw = getattr(audio, "set_underwater", None)
        if callable(set_uw):
            submerged = bool(not g.dead and player.head_in_water(g.tilemap))
            set_uw(submerged)
        set_ws = getattr(audio, "set_wall_slide", None)
        if callable(set_ws):
            sliding = bool(
                not g.dead
                and not g.endpoint
                and player.wall_slide
                and player.water is None
                and player.velocity[1] > 0.15
            )
            if sliding:
                from scripts.constants import WALL_SLIDE_MAX_SPEED

                speed = min(1.0, max(0.25, player.velocity[1] / WALL_SLIDE_MAX_SPEED))
                set_ws(True, speed)
            else:
                set_ws(False, 0.0)

    def _boss_music(self, g) -> None:
        """A boss has his own track, from the moment he wakes to his last hit; before that, silence."""
        boss = getattr(g, "boss", None)
        if boss is None or g.dead or not self._initialized_audio:
            return
        if boss.fighting and not boss.awake:
            if g.audio.music_level > 0:  # (a pause turns it up again)
                g.audio.dim_music(0.0, 30)
            return
        if boss.awake != self._boss_playing:
            from scripts.audio_service import BOSS_MUSIC, music_for

            fighting = self._boss_playing = boss.awake
            g.audio.dim_music(1.0, 4)
            track = BOSS_MUSIC if fighting else music_for(g.tilemap.meta_data, level=g.level)
            g.audio.play_music(track, loops=-1, fade_ms=250 if fighting else 1500)

    def _begin_clear(self, g) -> None:
        """The flag is reached: the picture holds with a flash and the music
        steps back; `_celebrate` goes on from there (scripts/transitions.py)."""
        from scripts.transitions import LevelOutro

        body = g.player.rect()
        flag = next((f for f in g.flags if body.colliderect(f)), None)
        center = flag.center if flag is not None else body.center
        g.outro = LevelOutro(center)
        g.outro.focus = (center[0], center[1] - 16)  # the flag and the ninja beside it
        g.hitstop = max(getattr(g, "hitstop", 0), LevelOutro.HOLD)
        g.audio.dim_music(0.4, 40)

    @staticmethod
    def _run_progress(g) -> float | None:
        """How far the run got, 0 at the start to 1 at the flag (as the crow
        flies), or None for a level without a flag."""
        import math

        start = getattr(g, "level_start", None)
        flags = getattr(g, "flags", None)
        player = getattr(g, "player", None)
        if not start or not flags or player is None:
            return None
        here = player.rect().center
        flag = min(flags, key=lambda f: math.dist(f.center, here)).center
        whole = math.dist(start, flag)
        if whole < 1:
            return None
        return max(0.0, min(1.0, 1 - math.dist(here, flag) / whole))

    @staticmethod
    def _begin_game_over(g) -> None:
        """The last life is gone: the picture holds with a soft flash, the
        world drains to grey and the music falls silent (scripts/transitions.py)."""
        from scripts.transitions import GameOverOutro

        g.outro = GameOverOutro()
        g.hitstop = max(getattr(g, "hitstop", 0), GameOverOutro.HOLD)
        g.audio.dim_music(0.0, 70)

    def _celebrate(self, g) -> None:
        """What happens in the level after the flag was touched, by the level
        end's age: the ninja brakes and somersaults, sparks and confetti fly."""
        from scripts.banners import SNAP, finish_flags
        from scripts.transitions import LevelOutro, on_picture

        outro = g.outro
        if not isinstance(outro, LevelOutro) or getattr(g, "hitstop", 0) > 0:
            return
        player = g.player
        if not outro.cheered:
            player.dashing = 0  # a dash through the flag ends at it
            player.velocity[0] *= 0.8
            if outro.age >= outro.CHEER and player.collisions["down"] and player.water is None:
                outro.cheered = True
                player.flip = player.rect().centerx > outro.flag_center[0]  # it looks at its flag
                player.cheer()
        if not outro.burst and outro.age >= SNAP:
            outro.burst = True
            flag = next((f for f in finish_flags(g) if f.rect.center == tuple(outro.flag_center)), None)
            top = (outro.flag_center[0], flag.top if flag is not None else outro.flag_center[1] - 40)
            self._burst_sparks(g, top)
            at = on_picture(g, top)
            outro.confetti.burst(at, 90, speed=15, spread=70)

    @staticmethod
    def _burst_sparks(g, center) -> None:
        """Sparks fly from the pole's tip as the flag snaps tight up there."""
        import math

        from scripts.spark import Spark

        for k in range(14):
            g.sparks.append(Spark(center, k * math.pi / 7 + 0.2, 1.6 + (k % 3) * 0.8))

    def _hold_frame(self, g) -> bool:
        """True while a hit-stop (Game.hitstop counts down) or a conversation holds this frame."""
        now = pygame.time.get_ticks()
        if self._hold_ticks is not None:
            g.timer.adjust_for_pause(now - self._hold_ticks)
            self._hold_ticks = None
        if g.talk is not None:
            g.talk.update()
            if g.talk.done:
                g.talk = None
        elif getattr(g, "hitstop", 0) > 0:
            g.hitstop -= 1
        else:
            return False
        self._hold_ticks = now
        return True

    def _event_sounds(self, g) -> None:
        """A death sound when the ninja dies, a fanfare when the flag is reached."""
        if g.dead and not self._death_heard:
            g.audio.play("death")
            reset_combo = getattr(g.audio, "reset_combo", None)
            if callable(reset_combo):
                reset_combo()
            set_ws = getattr(g.audio, "set_wall_slide", None)
            if callable(set_ws):
                set_ws(False)
        self._death_heard = bool(g.dead)
        if g.endpoint and not self._clear_heard:
            g.audio.play("level_clear")
            g.audio.trigger_ducking(intensity=0.35)
        self._clear_heard = bool(g.endpoint)

    def render(self, surface: pygame.Surface) -> None:
        # Delegate full frame composition to Renderer.
        from scripts.renderer import Renderer

        self._game.clock.tick()  # drawn frames, for the FPS display

        if not hasattr(self, "_renderer"):
            # Lazy construct; avoids cost during test discovery when GameState unused.
            # Use renderer's own performance HUD (app-level HUD removed to avoid duplication).
            self._renderer = Renderer(show_perf=True)
        outro = getattr(self._game, "outro", None)
        if outro is not None and self.level_complete_capture is None:
            # The next screen's backdrop: the world as the run ended, or for
            # a cleared level as its celebration did
            if not self._game.endpoint or outro.done:
                if isinstance(surface, gpu_renderer.GPUSurface):
                    shot = surface.ctx.picture_surface("run_end")
                else:
                    shot = pygame.Surface(surface.get_size())
                self._renderer.render(self._game, shot, clean=True)
                self.level_complete_capture = shot
                if self._game.endpoint:  # that is this frame's picture, too
                    gpu_renderer.blit_picture(surface, shot)
                    outro.render_screen(surface)
                    return
        self._renderer.render(self._game, surface)


class PauseState(State):
    gpu_native = True
    name = "PauseState"

    # Visual language aligned with ResultScreen
    ACCENT = (68, 157, 209)
    BAR = (221, 110, 66)
    BAR_FILL = (68, 157, 209)
    BAR_ALPHA = 48
    PANEL = (8, 12, 24, 208)
    MUTED = (150, 175, 200)
    VEIL = (6, 8, 18)
    VEIL_ALPHA = (115, 65)

    def __init__(self) -> None:
        from scripts.localization import LocalizationService

        self.loc = LocalizationService.get()
        self._ticks = 0
        self.closed = False
        self.return_to_menu = False
        self.restart_requested = False  # app.py starts the level over (GameState.quick_restart)
        self.quit_requested = False
        self._underlying: State | None = None  # set in on_enter
        self._set_options(["menu.resume", "menu.restart", "level_complete.menu"])
        self.bg: pygame.Surface | None = None
        self._backdrop = None  # the darkened game frame (_render_backdrop)
        self._panel_cache: dict = {}
        self._bar_y: float | None = None

    def _set_options(self, keys: list[str]) -> None:
        from scripts.ui_widgets import ScrollableListWidget

        self.options_keys = keys
        self.widget = ScrollableListWidget(
            [self.loc.translate(k) for k in keys], visible_rows=3, spacing=52, font_size=30
        )

    @property
    def can_restart(self) -> bool:
        """Only a single-player level can start over (a multiplayer world is shared)."""
        return self._underlying is None or isinstance(self._underlying, GameState)

    def on_enter(self, previous: "State | None") -> None:  # capture underlying
        import os

        self._underlying = previous
        self.pause_start_ticks = pygame.time.get_ticks()
        self._bar_y = None
        if not self.can_restart:
            self._set_options([k for k in self.options_keys if k != "menu.restart"])
        if os.environ.get("NINJA_GAME_TESTING") != "1":
            try:
                from scripts.audio_service import AudioService

                audio = AudioService.get()
                audio.set_wall_slide(False)
                audio.dim_music(0.45, 12)
            except Exception:
                pass

    def on_exit(self, next_state: "State | None") -> None:
        import os

        # Calculate pause duration and offset the game timer so elapsed time remains correct
        if hasattr(self, "pause_start_ticks") and self._underlying and hasattr(self._underlying, "game"):
            duration = pygame.time.get_ticks() - self.pause_start_ticks
            if hasattr(self._underlying.game, "timer"):
                self._underlying.game.timer.adjust_for_pause(duration)
        if os.environ.get("NINJA_GAME_TESTING") != "1":
            try:
                from scripts.audio_service import AudioService

                AudioService.get().dim_music(1.0, 12)
            except Exception:
                pass

    def pointer_widgets(self):
        return (self.widget,)

    def handle_actions(self, actions: Sequence[str]) -> None:
        for act in actions:
            if act in ("menu_up",):
                self.widget.move_up()
            elif act in ("menu_down",):
                self.widget.move_down()
            elif act in ("pause_close",):  # ESC resume
                self.closed = True
            elif act == "pause_menu":  # legacy direct key -> menu
                self.return_to_menu = True
                self.closed = True
            elif act == "pause_restart" and self.can_restart:  # R
                self.restart_requested = True
                self.closed = True
            elif act == "menu_select":
                # Use index to match key logic
                idx = self.widget.selected_index
                key = self.options_keys[idx]
                if key == "menu.resume":
                    self.closed = True
                elif key == "menu.restart":
                    self.restart_requested = True
                    self.closed = True
                elif key == "level_complete.menu":
                    self.return_to_menu = True
                    self.closed = True

    def update(self, dt: float) -> None:
        import os

        self._ticks += 1
        if os.environ.get("NINJA_GAME_TESTING") != "1":
            try:
                from scripts.audio_service import AudioService

                AudioService.get().update()
            except Exception:
                pass
        # Keep network connections alive while paused (multiplayer): the
        # underlying state is frozen, but heartbeats/snapshots must continue
        # or the server drops the client after its timeout.
        if self._underlying and hasattr(self._underlying, "network_idle_update"):
            self._underlying.network_idle_update()

    def _panel(self, size: tuple[int, int]) -> tuple[pygame.Surface, pygame.Surface]:
        cached = self._panel_cache.get(size)
        if cached is None:
            card = pygame.Surface(size, pygame.SRCALPHA)
            card.fill(self.PANEL)
            pygame.draw.rect(card, (*self.ACCENT, 150), card.get_rect().inflate(-12, -12), 2)
            shadow = pygame.Surface(size, pygame.SRCALPHA)
            shadow.fill((0, 0, 0, 90))
            cached = self._panel_cache[size] = (card, shadow)
        return cached

    def render(self, surface: pygame.Surface) -> None:
        self._render_backdrop(surface)

        from scripts.ui import UI

        w, h = surface.get_size()
        cx, cy = w // 2, h // 2

        # Subtitle: chapter + level name when pausing an active level
        level_id = getattr(getattr(self._underlying, "game", None), "level", None)
        chapter_line = ""
        lvl_title = ""
        if level_id is not None:
            from scripts.transitions import card_lines

            chapter_line, lvl_title = card_lines(level_id)

        # Panel geometry
        spacing = self.widget.spacing
        n_opts = max(1, len(self.options_keys))
        panel_w = min(440, max(220, w - 60))
        panel_h = 84 + spacing * n_opts
        panel = pygame.Rect(0, 0, panel_w, panel_h)
        panel.center = (cx, cy + 28)

        # Header above the panel
        if chapter_line:
            UI.draw_text_with_outline(
                surface=surface,
                font=UI.get_font(15),
                text=chapter_line,
                x=cx,
                y=panel.top - 96,
                text_color=self.MUTED,
                center=True,
                scale=2,
            )
        UI.draw_text_with_outline(
            surface=surface,
            font=UI.get_font(50),
            text=self.loc.translate("menu.paused"),
            x=cx,
            y=panel.top - 52,
            text_color=(255, 255, 255),
            center=True,
            scale=3,
        )

        # Card + drop shadow
        card, shadow = self._panel(panel.size)
        surface.blit(shadow, panel.move(8, 8))
        surface.blit(card, panel)

        # Optional level title + accent rule at top of card
        inner_left = panel.left + 32
        inner_right = panel.right - 32
        if lvl_title:
            UI.draw_text_with_outline(
                surface=surface,
                font=UI.get_font(18),
                text=lvl_title,
                x=cx,
                y=panel.top + 30,
                text_color=self.MUTED,
                center=True,
                scale=2,
            )
            if gpu_renderer.is_gpu_surface(surface):
                surface.fill_blend((*self.ACCENT, 110), (inner_left, panel.top + 48, inner_right - inner_left, 2))  # type: ignore[attr-defined]
            else:
                rule = pygame.Surface((inner_right - inner_left, 2), pygame.SRCALPHA)
                rule.fill((*self.ACCENT, 110))
                surface.blit(rule, (inner_left, panel.top + 48))
            options_y = panel.top + 82
        else:
            options_y = panel.top + 60

        # Gliding selection highlight bar (same feel as ResultScreen)
        target_y = options_y + spacing * self.widget.visible_selected_local_index()
        self._bar_y = target_y if self._bar_y is None else self._bar_y + (target_y - self._bar_y) * 0.35
        bar_w = max(80, inner_right - inner_left + 12)
        if gpu_renderer.is_gpu_surface(surface):
            bar_rect = pygame.Rect(0, 0, bar_w, spacing - 8)
            bar_rect.center = (cx, round(self._bar_y))
            surface.fill_blend((*self.BAR_FILL, self.BAR_ALPHA), bar_rect)  # type: ignore[attr-defined]
            surface.fill_blend((*self.BAR, 210), (bar_rect.x, bar_rect.y, 4, bar_rect.h))  # type: ignore[attr-defined]
        else:
            bar = pygame.Surface((bar_w, spacing - 8), pygame.SRCALPHA)
            bar.fill((*self.BAR_FILL, self.BAR_ALPHA))
            bar.fill((*self.BAR, 210), (0, 0, 4, bar.get_height()))
            surface.blit(bar, bar.get_rect(center=(cx, round(self._bar_y))))

        # Options list (centered, keeps hit_rects clickable)
        self.widget.render(surface, cx, options_y)

        # Clean bottom-left footer hint
        from scripts import web_runtime

        _, _, safe_bottom, safe_left = web_runtime.safe_area_insets(w, h)
        hint = self.loc.translate("menu.enter_hint")
        if not DEVICES.touch:
            hint += f"  /  {prompt('back')} {self.loc.translate('menu.resume')}"
        restart = action_label("restart")
        if self.can_restart and restart != "-":
            hint += f"  /  {restart} {self.loc.translate('menu.restart')}"
        UI.render_menu_ui_element(surface, hint, 20 + safe_left, h - 40 - safe_bottom)

    def _render_backdrop(self, surface: pygame.Surface) -> None:
        """The darkened game frame. A paused level does not change, so it is
        composed once, softly blurred; a multiplayer world runs on underneath."""
        size = surface.get_size()
        gpu = isinstance(surface, gpu_renderer.GPUSurface)
        if hasattr(self._underlying, "network_idle_update"):
            # (On the software window, with per-pixel alpha 0 on macOS, the veil
            # would replace the game picture instead of darkening it)
            picture = surface if gpu else opaque_surface(size)
            self._render_underlying(picture)
            draw_veil(picture, self.VEIL, self.VEIL_ALPHA)
            if picture is not surface:
                surface.blit(picture, (0, 0))
            return
        if self._backdrop is None or self._backdrop.get_size() != size:
            if isinstance(surface, gpu_renderer.GPUSurface):
                picture = surface.ctx.target_surface("pause", size, smooth=True)
            else:
                picture = opaque_surface(size)
            self._render_underlying(picture)
            small = gpu_renderer.small_copy(picture, (max(1, size[0] // 6), max(1, size[1] // 6)))
            self._backdrop = soft_backdrop(surface, small, self.VEIL, self.VEIL_ALPHA)
            if isinstance(surface, gpu_renderer.GPUSurface):
                surface.ctx.release(("pause",))
        else:
            # The game is not drawn, but a frame is shown: keep the perf HUD's
            # frame intervals continuous (resuming is measured from here)
            renderer = getattr(self._underlying, "_renderer", None)
            if renderer is not None:
                renderer.perf_hud.note_frame()
        gpu_renderer.blit_picture(surface, self._backdrop)

    def _render_underlying(self, surface) -> None:
        underlying = self._underlying
        if not underlying or not hasattr(underlying, "render"):
            return
        game_obj = getattr(underlying, "game", None)
        if game_obj is not None:
            game_obj._paused_freeze = True
        underlying.render(surface)
        if game_obj is not None:
            game_obj._paused_freeze = False
