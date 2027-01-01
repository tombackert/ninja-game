"""Application entry point for Ninja Game.

Runs the async main loop shared by desktop and HTML5/WASM builds, driving
centralized input routing, state transitions via ``StateManager``, and
frame pacing.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import time

import pygame

from scripts import crash_report, gpu_renderer, perf_hud, web_runtime
from scripts.controller_input import ControllerInput
from scripts.frame_pacer import VSYNC_LEAD, CatchUp, FramePacer
from scripts.input_router import InputRouter
from scripts.state_manager import (
    ArmoryState,
    ControlsState,
    GameState,
    LevelsState,
    MenuState,
    OptionsState,
    PauseState,
    StateManager,
    WebMultiplayerInfoState,
    fresh_game_state,
)
from scripts.states.story import story_first
from scripts.touch_controls import TouchControls


def _dispatch_state_transitions(
    sm: StateManager,
    caps: web_runtime.RuntimeCapabilities,
    start_hosting,
) -> bool:
    """Process transition flags set by the active state.

    Returns ``True`` when the application should exit.
    """
    cur = sm.current
    if isinstance(cur, MenuState):
        if getattr(cur, "start_game", False):
            sm.set(story_first(GameState))
            cur = sm.current
        elif getattr(cur, "quit_requested", False):
            if caps.can_quit:
                return True
            cur.quit_requested = False
        elif getattr(cur, "next_state", None):
            nxt = cur.next_state
            cur.next_state = None
            if nxt == "Levels":
                sm.set(LevelsState())
            elif nxt in ("Armory", "Store", "Accessories"):
                sm.set(ArmoryState())
            elif nxt == "Options":
                sm.set(OptionsState())
            elif nxt == "Multiplayer":
                if caps.supports_udp_multiplayer:
                    from scripts.multiplayer_menu import MultiplayerMenuState

                    sm.set(MultiplayerMenuState())
                else:
                    sm.set(WebMultiplayerInfoState())
            elif nxt == "Update":
                from scripts.states.update import UpdateState

                sm.set(UpdateState())
            elif nxt == "Duel":
                from scripts.duel.duel_state import DuelSetupState

                sm.set(DuelSetupState())
            cur = sm.current

    # Shadow Duel state transitions (setup -> live arena -> setup/menu)
    cur_name = getattr(cur, "name", None)
    if cur_name == "DuelSetupState":
        if getattr(cur, "ready", None) is not None:
            sm.set(cur.ready)
            cur = sm.current
            cur_name = getattr(cur, "name", None)
        elif getattr(cur, "start_request", None):
            profile, arena_id, showcase = cur.start_request
            cur.start_request = None
            from scripts.duel.duel_state import DuelGameState

            # Shown from the next frame on: building it and uploading its art
            # to the GPU in one frame would stutter
            cur.ready = DuelGameState(profile=profile, arena_id=arena_id, showcase=showcase)
        elif getattr(cur, "request_back", False):
            sm.set(MenuState())
            cur = sm.current
            cur_name = getattr(cur, "name", None)
    if cur_name == "DuelGameState":
        if getattr(cur, "request_setup", False):
            from scripts.duel.duel_state import DuelSetupState

            sm.set(DuelSetupState(initial_arena=getattr(cur, "arena_id", 0)))
            cur = sm.current
            cur_name = getattr(cur, "name", None)
        elif getattr(cur, "request_menu", False):
            sm.set(MenuState())
            cur = sm.current
            cur_name = getattr(cur, "name", None)

    # Multiplayer menu transitions (host/join/friends/back)
    if cur_name == "MultiplayerMenuState":
        next_action = getattr(cur, "next_action", None)
        if next_action == "host":
            cur.next_action = None
            from scripts.multiplayer_menu import HostSetupState

            sm.set(HostSetupState())
            cur = sm.current
            cur_name = getattr(cur, "name", None)
        elif next_action == "friends":
            cur.next_action = None
            from scripts.multiplayer_menu import FriendsState

            sm.set(FriendsState())
            cur = sm.current
            cur_name = getattr(cur, "name", None)
        elif next_action == "join":
            cur.next_action = None
            from scripts.multiplayer_menu import JoinGameState
            from scripts.network.online import Identity

            sm.set(JoinGameState(Identity.load().last_address))
            cur = sm.current
            cur_name = getattr(cur, "name", None)
        elif getattr(cur, "request_back", False):
            sm.set(MenuState())
            cur = sm.current
            cur_name = getattr(cur, "name", None)
    if cur_name == "HostSetupState":
        if getattr(cur, "host_request", None):
            host_level, host_mode = cur.host_request
            cur.host_request = None
            start_hosting(level=host_level, mode=host_mode)
            cur = sm.current
            cur_name = getattr(cur, "name", None)
        elif getattr(cur, "request_back", False):
            from scripts.multiplayer_menu import MultiplayerMenuState

            sm.set(MultiplayerMenuState())
            cur = sm.current
            cur_name = getattr(cur, "name", None)
    if cur_name == "JoinGameState":
        if getattr(cur, "join_request", None):
            host, port = cur.join_request
            cur.join_request = None
            from scripts.multiplayer_menu import default_player_name
            from scripts.multiplayer_state import MultiplayerGameState
            from scripts.network.online import Identity

            identity = Identity.load()
            identity.last_address = cur.text.strip()
            identity.save()
            sm.set(MultiplayerGameState(host, port, default_player_name()))
            cur = sm.current
            cur_name = getattr(cur, "name", None)
        elif getattr(cur, "request_back", False):
            from scripts.multiplayer_menu import MultiplayerMenuState

            sm.set(MultiplayerMenuState())
            cur = sm.current
            cur_name = getattr(cur, "name", None)
    if cur_name == "FriendsState":
        if getattr(cur, "join_request", None):
            code, friend = cur.join_request
            cur.join_request = None
            from scripts.multiplayer_menu import JoiningState

            sm.set(JoiningState(code, friend))
            cur = sm.current
            cur_name = getattr(cur, "name", None)
        elif getattr(cur, "request_back", False):
            from scripts.multiplayer_menu import MultiplayerMenuState

            sm.set(MultiplayerMenuState())
            cur = sm.current
            cur_name = getattr(cur, "name", None)
    if cur_name == "JoiningState":
        if getattr(cur, "result", None):
            transport, (host, port), via = cur.result
            cur.result = None
            from scripts.multiplayer_menu import default_player_name
            from scripts.multiplayer_state import MultiplayerGameState

            sm.set(MultiplayerGameState(host, port, default_player_name(), transport=transport, via=via))
            cur = sm.current
            cur_name = getattr(cur, "name", None)
        elif getattr(cur, "request_back", False):
            from scripts.multiplayer_menu import FriendsState

            sm.set(FriendsState())
            cur = sm.current
            cur_name = getattr(cur, "name", None)

    if cur_name == "UpdateState":
        if getattr(cur, "quit_requested", False):
            return True  # the update helper takes over
        if getattr(cur, "request_back", False):
            sm.set(MenuState())
            cur = sm.current
            cur_name = getattr(cur, "name", None)

    # Controls opens on top of Options, which keeps its place in the list
    if isinstance(cur, OptionsState) and cur.request_controls:
        cur.request_controls = False
        sm.push(ControlsState())
        cur = sm.current
    elif isinstance(cur, ControlsState) and cur.request_back:
        sm.pop()
        cur = sm.current

    # Generic back handling for submenu states
    if isinstance(cur, (LevelsState, ArmoryState, OptionsState, WebMultiplayerInfoState)):
        if getattr(cur, "request_back", False):
            sm.set(MenuState())
            cur = sm.current
            cur_name = getattr(cur, "name", None)
    if (isinstance(cur, GameState) or cur_name == "MultiplayerGameState") and getattr(cur, "request_pause", False):
        sm.push(PauseState())
        cur = sm.current
    if isinstance(cur, PauseState) and cur.closed:
        return_to_menu = cur.return_to_menu
        restart = cur.restart_requested
        sm.pop()  # resume underlying state (GameState)
        if return_to_menu:
            sm.set(MenuState())
        elif restart and isinstance(sm.current, GameState):
            state = sm.current
            state.game.movement = [False, False]  # (keys let go in the menu were not seen by the level)
            if not state.quick_restart():
                state.game.cm.save_collectables()  # the new run starts with the coins found so far
                sm.set(fresh_game_state(state.game.level))
    return False


def _update(sm: StateManager, catch_up: CatchUp, dt: float) -> int:
    """One frame's simulation: one tick, more when frames take too long.

    An extra tick is a frame without new input: the frame's events went to the
    first one, so a key press acts once and the replay records every tick.
    Returns the number of ticks.
    """

    def key():
        return sm.current.catch_up_key if sm.current else None

    running = key()
    due = catch_up.begin(running)
    sm.update(dt)
    ticks = 1
    while ticks < due and catch_up.time_left() and key() == running:
        sm.handle_actions([])
        sm.handle([])
        sm.update(dt)
        ticks += 1
    catch_up.end(ticks)
    return ticks


async def run_async(argv: list[str] | None = None) -> None:
    """The whole game, on the desktop and in the browser; a crash leaves a report."""
    with crash_report.watch():
        await _run(argv)


async def _run(argv: list[str] | None) -> None:
    caps = web_runtime.capabilities()
    web_runtime.restore_web_storage()

    parser = argparse.ArgumentParser(description="Ninja Game")
    parser.add_argument("--multiplayer", action="store_true", help="Connect to multiplayer server")
    parser.add_argument("--host", default="127.0.0.1", help="Server host for multiplayer")
    parser.add_argument("--port", type=int, default=7777, help="Server port for multiplayer")
    parser.add_argument("--name", default="Player", help="Player name for multiplayer")
    parser.add_argument("--map", default=None, help="Start a named map outside the campaign (data/maps/<name>.json)")
    parser.add_argument("--duel", action="store_true", help="Launch directly into Shadow Duel (1v1 RL Ninja Arena)")
    parser.add_argument(
        "--duel-showcase",
        action="store_true",
        help="Launch Shadow Duel live AI showcase (RL vs Scripted Boss)",
    )
    args = parser.parse_args([] if (not caps.accepts_cli_args and argv is None) else argv)

    os.environ.setdefault("NINJA_GAME_TESTING", "0")
    if caps.supports_death_log:
        # A human plays: log deaths for the difficulty calibration (NINJA_DEATH_LOG=0 switches it off)
        from scripts import death_log

        death_log.enable()
    pygame.init()
    from scripts.displayManager import apply_window_mode, vsync_enabled
    from scripts.settings import settings

    window_fullscreen = settings.fullscreen if caps.can_toggle_fullscreen else False
    screen = apply_window_mode(window_fullscreen)  # 1280x720 window, or fullscreen (F11, Options)
    pacer = FramePacer(60, vsync_lead=VSYNC_LEAD if vsync_enabled() else 0.0)
    async_pacer = web_runtime.AsyncFramePacer(60)
    catch_up = CatchUp(60)
    latency = web_runtime.latency_probe()  # None unless the page asks for it

    update_error = None  # why the last update was undone, if it was
    if caps.supports_self_update:
        from scripts import updater

        update_error = updater.begin()

    sm = StateManager()
    router = InputRouter()
    pads = ControllerInput.start()  # Switch / Xbox / PlayStation pads act as keys
    touch = TouchControls() if caps.touch_controls else None

    if args.multiplayer:
        from scripts.multiplayer_state import MultiplayerGameState

        sm.set(MultiplayerGameState(args.host, args.port, args.name))
    elif args.duel_showcase:
        from scripts.duel.duel_state import DuelGameState

        sm.set(DuelGameState(showcase=True))
    elif args.duel:
        from scripts.duel.duel_state import DuelSetupState

        sm.set(DuelSetupState())
    elif args.map:
        sm.set(GameState(level=args.map))
    elif update_error is not None:
        from scripts.states.update import UpdateState

        sm.set(UpdateState(update_error))
    else:
        sm.set(MenuState(intro=True))

    def _start_hosting(level: int | None = None, mode: str = "race") -> None:
        """Spawn the dedicated server and enter the game as host."""
        import secrets

        from scripts.multiplayer_menu import (
            DEFAULT_PORT,
            default_player_name,
            get_lan_ip,
            start_host_server,
        )
        from scripts.multiplayer_state import MultiplayerGameState
        from scripts.network.online import Identity
        from scripts.settings import settings

        chosen_level = settings.selected_level if level is None else level
        if mode != "duel":  # a duel's "level" is its arena
            settings.selected_level = chosen_level
        name = default_player_name()
        host_token = secrets.token_hex(12)
        proc = start_host_server(
            level=chosen_level,
            port=DEFAULT_PORT,
            name=name,
            mode=mode,
            host_token=host_token,
        )
        sm.set(
            MultiplayerGameState(
                "127.0.0.1",
                DEFAULT_PORT,
                name,
                host_process=proc,
                host_ip=get_lan_ip(),
                host_code=Identity.load().code,
                host_token=host_token,
            )
        )

    dt = 0.0
    running = True
    page_hidden = False
    first_frame = True
    loading_screen = caps.async_frame_pacing  # the browser page covers the canvas until the first frame
    while running:
        if web_runtime.is_page_closing():
            running = False
            break
        if web_runtime.is_page_hidden():
            if not page_hidden:
                page_hidden = True
                from scripts.audio_service import AudioService

                audio = AudioService._instance
                if audio is not None:
                    audio.set_paused(True)
            await asyncio.sleep(0.25)
            async_pacer.reset()
            catch_up.reset()
            continue
        if page_hidden:
            page_hidden = False
            from scripts.audio_service import AudioService

            audio = AudioService._instance
            if audio is not None:
                audio.set_paused(False)
            async_pacer.reset()
        # --- Single central event poll ---
        events = pygame.event.get()
        if latency is not None:
            latency.poll(sum(1 for e in events if e.type == pygame.KEYDOWN))
        events = web_runtime.normalize_web_key_events(events)
        # Controller buttons and sticks become the keys a keyboard player presses
        events = pads.translate(events, sm.current.name if sm.current else "")
        for e in events:
            if e.type == pygame.QUIT and caps.can_quit:
                running = False
            elif e.type == pygame.KEYDOWN and e.key == pygame.K_F11 and caps.can_toggle_fullscreen:
                settings.fullscreen = not settings.fullscreen
        # F11 or the Options entry changed the setting: switch the window
        if caps.can_toggle_fullscreen and settings.fullscreen != window_fullscreen:
            screen = apply_window_mode(settings.fullscreen)
            # A failed switch leaves the window: the setting says so too
            settings.fullscreen = window_fullscreen = bool(screen.get_flags() & pygame.FULLSCREEN)
            pacer.set_vsync_lead(VSYNC_LEAD if vsync_enabled() else 0.0)
            pacer.reset()
            catch_up.reset()

        # Input routing -> actions -> state handling
        current_name = sm.current.name if sm.current else ""
        actions = router.process(events, current_name)
        sm.handle_actions(actions)
        # Provide raw events to current state (GameState uses this to update movement flags)
        sm.handle(events)

        if _dispatch_state_transitions(sm, caps, _start_hosting):
            running = False
        crash_report.note(sm)
        if touch is not None:
            touch.follow(sm.current)

        # --- Update & Render cycle ---
        t_update = time.perf_counter()
        ticks = _update(sm, catch_up, dt)
        if ticks > 1:
            pacer.skip(ticks - 1)
        t_render = time.perf_counter()
        perf_hud.record_update_ms((t_render - t_update) * 1000.0)
        # Mark end of work segment just after state update & render prep but before present
        sm.render(screen)
        if caps.async_frame_pacing:
            t_flip = time.perf_counter()
            if gpu_renderer.active():
                gpu_renderer.present()
            else:
                pygame.display.flip()
            t_done = time.perf_counter()
            if loading_screen:
                loading_screen = False
                web_runtime.hide_loading_screen()
            perf_hud.record_flip_ms((t_done - t_flip) * 1000.0, is_cpu=True)
            if latency is not None:
                latency.flip(
                    (t_render - t_update) * 1000.0,
                    (t_flip - t_render) * 1000.0,
                    (t_done - t_flip) * 1000.0,
                )
            dt = await async_pacer.tick()
        else:
            dt = pacer.tick()  # pace to 60 Hz right before present (VSync-safe on 60 & 120 Hz)
            t_flip = time.perf_counter()
            if gpu_renderer.active():
                gpu_renderer.present()
            else:
                pygame.display.flip()
            vsync = vsync_enabled()
            perf_hud.record_flip_ms((time.perf_counter() - t_flip) * 1000.0, is_cpu=not vsync)
            if vsync:
                pacer.after_present()
            if first_frame and caps.supports_self_update:
                updater.first_frame_shown()
            first_frame = False

    # Graceful shutdown. Closing the window skips the states' on_exit, but a
    # multiplayer session still has to leave the server, stop the server it
    # hosts and close its session log.
    if caps.supports_udp_multiplayer:
        from scripts.duel.net_state import DuelNetGameState
        from scripts.multiplayer_state import MultiplayerGameState

        for state_type in (MultiplayerGameState, DuelNetGameState):
            mp_state = sm.find(state_type)
            if mp_state is not None:
                mp_state.on_exit(None)
    from scripts.audio_service import AudioService

    audio = AudioService._instance
    if audio is not None:
        audio.shutdown()
    gpu_renderer.shutdown()
    pygame.quit()


def main() -> None:
    asyncio.run(run_async())


if __name__ == "__main__":  # pragma: no cover
    main()
