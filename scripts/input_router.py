"""Centralized input routing.

Transforms raw pygame events into high-level *actions* depending on the
active state. This decouples states from direct event parsing. The rules
follow settings.key_bindings: a key changed in the Controls screen works at once.

Design (minimal iteration):
- Stateless mapping: a dict from state name -> list of predicate/action
  rules processed in declaration order.
- Each rule is a function(event) -> action|None. First matching rule
  adds its action to the output list (multiple actions per frame
  possible). Duplicate actions in one frame are collapsed preserving
  order of first occurrence.
- Future iterations can evolve this into continuous axes (e.g., movement)
  or throttled repeat behavior.
"""

from __future__ import annotations

from typing import Callable, Dict, Iterable, List

import pygame

from scripts.bindings import MOUSE, VIRTUAL_KEYS, as_key

Action = str
Rule = Callable[[pygame.event.Event], Action | None]


def _key_rule(key: int, action: Action, event_type=pygame.KEYDOWN) -> Rule:
    def _r(e: pygame.event.Event):  # type: ignore[override]
        if e.type == event_type and getattr(e, "key", None) == key:
            return action
        return None

    return _r


class InputRouter:
    """Maps pygame events to semantic actions for the active state."""

    def __init__(self) -> None:
        self._rules: Dict[str, List[Rule]] = {}
        self._revision = 0  # settings.bindings_revision the rules were made from
        self._register_default_rules()

    def _register_default_rules(self) -> None:
        from scripts.settings import settings

        self._revision = settings.bindings_revision

        # Helper to generate rules for a list of keys
        def bind(keys, action, event_type=pygame.KEYDOWN):
            rules = []
            for k in keys:
                rules.append(_key_rule(k, action, event_type))
            return rules

        # MenuState (simple press)
        menu_binds = settings.key_bindings.get("MenuState", {})
        menu_rules: List[Rule] = []
        for act, keys in menu_binds.items():
            menu_rules.extend(bind(keys, act))
        # Mouse clicks are not routed to the menus: a click must hit a row,
        # which only the state knows (ui_widgets.PointerRouter)

        # GameState (complex)
        # An action without a key still has the virtual one its controller button presses
        game_binds = {
            act: [*keys, VIRTUAL_KEYS[act]] if act in VIRTUAL_KEYS else keys
            for act, keys in settings.key_bindings.get("GameState", {}).items()
        }
        game_rules: List[Rule] = []

        # Simple press actions
        for act in ["pause_toggle", "debug_toggle", "dash", "shoot", "jump", "roll"]:
            if act in game_binds:
                game_rules.extend(bind(game_binds[act], act))

        # Movement (press/release)
        if "left" in game_binds:
            game_rules.extend(bind(game_binds["left"], "left", pygame.KEYDOWN))
            game_rules.extend(bind(game_binds["left"], "stop_left", pygame.KEYUP))

        if "right" in game_binds:
            game_rules.extend(bind(game_binds["right"], "right", pygame.KEYDOWN))
            game_rules.extend(bind(game_binds["right"], "stop_right", pygame.KEYUP))

        # MultiplayerGameState: the same keys as single player, plus the net HUD
        mp_game_rules: List[Rule] = []
        for act in ["pause_toggle", "debug_toggle", "net_hud_toggle", "shoot", "roll", "jump", "dash", "bubble"]:
            if act in game_binds:
                mp_game_rules.extend(bind(game_binds[act], act))
        if "left" in game_binds:
            mp_game_rules.extend(bind(game_binds["left"], "left", pygame.KEYDOWN))
            mp_game_rules.extend(bind(game_binds["left"], "stop_left", pygame.KEYUP))
        if "right" in game_binds:
            mp_game_rules.extend(bind(game_binds["right"], "right", pygame.KEYDOWN))
            mp_game_rules.extend(bind(game_binds["right"], "stop_right", pygame.KEYUP))

        # PauseState
        pause_binds = settings.key_bindings.get("PauseState", {})
        pause_rules: List[Rule] = []
        for act, keys in pause_binds.items():
            pause_rules.extend(bind(keys, act))
        # The key that paused resumes, unless it moves or chooses in the pause menu (as the mouse does)
        pause_keys = [key for key in game_binds.get("pause_toggle", []) if key not in MOUSE.values()]
        pause_rules.extend(bind(pause_keys, "pause_close"))
        # The key that starts the level over does so here and on the screens after a run, too
        restart_keys = [key for key in game_binds.get("restart", []) if key not in MOUSE.values()]
        pause_rules.extend(bind(restart_keys, "pause_restart"))
        result_rules = menu_rules + bind(restart_keys, "retry")

        # JoinGameState types free text; only Enter (confirm) and Escape
        # (back) act as menu actions — Backspace etc. edit the text field.
        join_rules: List[Rule] = []
        join_rules.extend(bind(menu_binds.get("menu_select", []), "menu_select"))
        join_rules.extend(bind(menu_binds.get("menu_quit", []), "menu_quit"))

        # FriendsState types friend codes (letters), so only the arrow keys move
        friends_rules: List[Rule] = list(join_rules)
        friends_rules.extend(bind([pygame.K_UP], "menu_up"))
        friends_rules.extend(bind([pygame.K_DOWN], "menu_down"))

        self._rules.update(
            {
                "MenuState": menu_rules,
                "GameState": game_rules,
                "PauseState": pause_rules,
                "LevelsState": menu_rules,
                "ArmoryState": menu_rules,
                "StoreState": menu_rules,
                "AccessoriesState": menu_rules,
                "OptionsState": menu_rules,
                "ControlsState": menu_rules,
                "LevelCompleteState": result_rules,
                "GameOverState": result_rules,
                "MultiplayerGameState": mp_game_rules,
                "MultiplayerMenuState": menu_rules,
                "WebMultiplayerInfoState": menu_rules,
                "UpdateState": menu_rules,
                "StoryState": menu_rules,
                "DuelSetupState": menu_rules,
                "HostSetupState": menu_rules,
                "JoinGameState": join_rules,
                "FriendsState": friends_rules,
                "JoiningState": join_rules,
            }
        )

    def register_rules(self, state_name: str, rules: Iterable[Rule], append: bool = True) -> None:
        lst = self._rules.setdefault(state_name, [])
        if append:
            lst.extend(rules)
        else:
            self._rules[state_name] = list(rules)

    def process(self, events: Iterable[pygame.event.Event], state_name: str) -> List[Action]:
        from scripts.settings import settings

        if self._revision != settings.bindings_revision:
            self._register_default_rules()
        rules = self._rules.get(state_name, [])
        actions: List[Action] = []
        if state_name == "GameState":  # elsewhere a click may mean a button on the screen: the state's to know
            events = map(as_key, events)
        for e in events:
            for rule in rules:
                a = rule(e)
                if a:
                    if a not in actions:  # de-duplicate per frame
                        actions.append(a)
                    break  # stop at first rule match for this event
        return actions

    # Convenience hook for tests / introspection
    def actions_for(self, key: int, state_name: str) -> List[Action]:  # pragma: no cover - helper
        evt = pygame.event.Event(pygame.KEYDOWN, {"key": key})
        return self.process([evt], state_name)


__all__ = ["InputRouter", "Action"]
