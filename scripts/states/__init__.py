"""Application state modules for Ninja Game."""

from scripts.states.armory import AccessoriesState, ArmoryState, StoreState
from scripts.states.base import MENU_SOUNDS, State, StateManager, opaque_surface
from scripts.states.controls import ControlsState
from scripts.states.game import GameState, PauseState, fresh_game_state
from scripts.states.level_complete import LevelCompleteState
from scripts.states.levels import LevelsState
from scripts.states.menu import MenuState, WebMultiplayerInfoState
from scripts.states.options import OptionsState
from scripts.states.results import GameOverState, ResultScreen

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
