"""Discrete action space for Shadow Duel (shared by RL training, scripted bots, and live play)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple


@dataclass(frozen=True)
class DuelAction:
    move: int = 0  # -1 left, 0 none, +1 right
    jump: bool = False
    dash: bool = False
    slash: bool = False
    star: bool = False
    roll: bool = False
    face: int = 0  # -1 force left, +1 force right, 0 keep current / follow move


# 15 expressive ninja combat actions
ACT_IDLE = 0
ACT_LEFT = 1
ACT_RIGHT = 2
ACT_JUMP = 3
ACT_LEFT_JUMP = 4
ACT_RIGHT_JUMP = 5
ACT_DASH_LEFT = 6
ACT_DASH_RIGHT = 7
ACT_SLASH_LEFT = 8
ACT_SLASH_RIGHT = 9
ACT_STAR_LEFT = 10
ACT_STAR_RIGHT = 11
ACT_JUMP_SLASH = 12
ACT_ROLL_LEFT = 13
ACT_ROLL_RIGHT = 14

ACTIONS: Tuple[DuelAction, ...] = (
    DuelAction(move=0),  # 0: idle
    DuelAction(move=-1),  # 1: left
    DuelAction(move=1),  # 2: right
    DuelAction(move=0, jump=True),  # 3: jump
    DuelAction(move=-1, jump=True),  # 4: left + jump
    DuelAction(move=1, jump=True),  # 5: right + jump
    DuelAction(move=0, dash=True, face=-1),  # 6: dash left (move=0 prevents cooldown-spam free-run exploit)
    DuelAction(move=0, dash=True, face=1),  # 7: dash right
    DuelAction(move=0, slash=True, face=-1),  # 8: katana slash / parry left
    DuelAction(move=0, slash=True, face=1),  # 9: katana slash / parry right
    DuelAction(move=0, star=True, face=-1),  # 10: shuriken left
    DuelAction(move=0, star=True, face=1),  # 11: shuriken right
    DuelAction(move=0, jump=True, slash=True),  # 12: jump + slash (aerial strike / high parry)
    DuelAction(move=-1, roll=True, face=-1),  # 13: left + roll
    DuelAction(move=1, roll=True, face=1),  # 14: right + roll
)

N_ACTIONS = len(ACTIONS)

ACTION_NAMES: Tuple[str, ...] = (
    "IDLE",
    "LEFT",
    "RIGHT",
    "JUMP",
    "L+JUMP",
    "R+JUMP",
    "DASH_L",
    "DASH_R",
    "SLASH_L",
    "SLASH_R",
    "STAR_L",
    "STAR_R",
    "AIR_SLASH",
    "ROLL_L",
    "ROLL_R",
)

# Horizontal mirror permutation (for left<->right symmetry data augmentation)
MIRROR_ACTION: Tuple[int, ...] = (
    ACT_IDLE,
    ACT_RIGHT,
    ACT_LEFT,
    ACT_JUMP,
    ACT_RIGHT_JUMP,
    ACT_LEFT_JUMP,
    ACT_DASH_RIGHT,
    ACT_DASH_LEFT,
    ACT_SLASH_RIGHT,
    ACT_SLASH_LEFT,
    ACT_STAR_RIGHT,
    ACT_STAR_LEFT,
    ACT_JUMP_SLASH,
    ACT_ROLL_RIGHT,
    ACT_ROLL_LEFT,
)

# Compact 3-float action embedding (move_dir, combat_type, mobility) for action-history obs
ACTION_EMBED: Tuple[Tuple[float, float, float], ...] = (
    (0.0, 0.0, 0.0),  # idle
    (-1.0, 0.0, 0.0),  # left
    (1.0, 0.0, 0.0),  # right
    (0.0, 0.0, 1.0),  # jump
    (-1.0, 0.0, 1.0),  # left+jump
    (1.0, 0.0, 1.0),  # right+jump
    (-1.0, 0.5, -1.0),  # dash left
    (1.0, 0.5, -1.0),  # dash right
    (-1.0, 1.0, 0.0),  # slash left
    (1.0, 1.0, 0.0),  # slash right
    (-1.0, -1.0, 0.0),  # star left
    (1.0, -1.0, 0.0),  # star right
    (0.0, 1.0, 1.0),  # jump+slash
    (-1.0, 0.0, -0.5),  # roll left
    (1.0, 0.0, -0.5),  # roll right
)
