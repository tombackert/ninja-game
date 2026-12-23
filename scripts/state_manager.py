"""State management facade re-exporting all application states.

Concrete state implementations live in cohesive modules under ``scripts/states/``:
- ``scripts.states.base``: ``State``, ``StateManager``, ``MENU_SOUNDS``, ``opaque_surface``
- ``scripts.states.menu``: ``MenuState``, ``WebMultiplayerInfoState``
- ``scripts.states.game``: ``GameState``, ``PauseState``, ``fresh_game_state``
- ``scripts.states.levels``: ``LevelsState``
- ``scripts.states.armory``: ``ArmoryState`` (``StoreState``, ``AccessoriesState``)
- ``scripts.states.options``: ``OptionsState``
- ``scripts.states.controls``: ``ControlsState``
- ``scripts.states.results``: ``ResultScreen``, ``GameOverState``
- ``scripts.states.level_complete``: ``LevelCompleteState``
"""

from __future__ import annotations

from scripts.states import (
    MENU_SOUNDS,
    AccessoriesState,
    ArmoryState,
    ControlsState,
    GameOverState,
    GameState,
    LevelCompleteState,
    LevelsState,
    MenuState,
    OptionsState,
    PauseState,
    ResultScreen,
    State,
    StateManager,
    StoreState,
    WebMultiplayerInfoState,
    fresh_game_state,
    opaque_surface,
)

__all__ = [
    "MENU_SOUNDS",
    "State",
    "StateManager",
    "opaque_surface",
    "fresh_game_state",
    "MenuState",
    "WebMultiplayerInfoState",
    "GameState",
    "PauseState",
    "LevelsState",
    "ArmoryState",
    "StoreState",
    "AccessoriesState",
    "OptionsState",
    "ControlsState",
    "ResultScreen",
    "LevelCompleteState",
    "GameOverState",
]
