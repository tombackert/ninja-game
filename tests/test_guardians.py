"""Chapter 2-6 guardians (scripts/guardians.py, data/maps/44..48.json).

Verifies every guardian against the lessons from Chapter 1 (PR #211, PR #215),
the policy-led boss trial (`docs/experiments/rl-boss.md`), `docs/story.md` and
`docs/vibe.md`.
"""

import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

import pygame  # noqa: E402
import pytest  # noqa: E402

from game import Game  # noqa: E402
from scripts import story  # noqa: E402
from scripts.audio_service import BASE_VOLUME, SFX_NAMES  # noqa: E402
from scripts.boss import FINISH, HITS, HITS_PER_PHASE, INTRO, THANKS  # noqa: E402
from scripts.guardian_base import DEFEAT_LEN, GUARDIAN_POSES, GUARDIAN_SOUNDS, OPENING_CADENCE  # noqa: E402
from scripts.level_cache import list_online_levels  # noqa: E402
from scripts.level_info import chapters, level_info  # noqa: E402
from scripts.localization import LocalizationService  # noqa: E402
from scripts.states.game import GameState  # noqa: E402
from scripts.training_env import _SilentAudio, _SilentReplay  # noqa: E402

GUARDIAN_LEVELS = (
    (44, "rock_warden", "step_stone"),
    (45, "fire_warden", "step_stone"),
    (46, "tide_warden", "step_stone"),
    (47, "king_warden", "step_sand"),
    (48, "beacon_warden", "step_stone"),
)


class _Sounds(_SilentAudio):
    def __init__(self):
        self.played = []

    def play(self, name, *args, **kwargs):
        self.played.append(name)


def _make_game(level: int) -> Game:
    pygame.init()
    g = Game(fullscreen=False, audio=_Sounds(), replay=_SilentReplay(), level=level)
    g.load_level(level, lives=3)
    return g


def _enter(g: Game) -> None:
    b = g.boss
    g.player.pos[:] = [b.arena.left + 14.0, b.arena.bottom - 15.0]
    g.step()


def _hold(g: Game, frames: int) -> None:
    for _ in range(frames):
        g.movement = [False, False]
        g.step()


def _start_fight(g: Game) -> None:
    _enter(g)
    _hold(g, INTRO + 2)
    assert g.boss.state == "rest" and g.boss_met


@pytest.mark.parametrize("level,kind,step_sfx", GUARDIAN_LEVELS)
def test_gate_shuts_opens_and_footsteps_match_world(level, kind, step_sfx):
    g = _make_game(level)
    b = g.boss
    assert b.kind == kind and b.state == "wait" and not b.fighting and b.camera is None
    assert not g.tilemap.solid_check(b.way_in.rect.center)
    assert g.tilemap.solid_check(b.way_out.rect.center)
    _enter(g)
    assert g.tilemap.solid_check(b.way_in.rect.center)
    assert b.camera == b.arena.center

    # Footsteps inside the chamber match the world's floor material
    g.audio.played.clear()
    for _ in range(40):
        g.movement = [False, True]
        g.step()
    assert step_sfx in g.audio.played

    # Defeating the guardian frees it, opens both gates, and stops the fight cleanly
    _hold(g, INTRO)
    b.hp = 1
    assert b.strike(direction=1)
    assert b.state == "defeat" and g.boss_beaten and b.way_out.shut
    assert g.hitstop == FINISH
    g.hitstop = 0
    _hold(g, DEFEAT_LEN + THANKS + 10)
    assert b.state == "gone"
    assert not g.tilemap.solid_check(b.way_out.rect.center)
    assert not g.tilemap.solid_check(b.way_in.rect.center)


@pytest.mark.parametrize("level,kind,_sfx", GUARDIAN_LEVELS)
def test_same_inputs_play_identically(level, kind, _sfx):
    def run():
        g = _make_game(level)
        g.player.lives = 9
        _start_fight(g)
        trace = []
        for t in range(360):
            g.movement = [t % 80 > 50, t % 80 <= 50]
            if t % 45 == 0:
                g.player.jump()
            g.step()
            trace.append(
                (
                    g.boss.state,
                    g.boss.current_attack,
                    round(g.boss.x, 3),
                    round(g.boss.y, 3),
                    g.boss.hp,
                    len(g.boss.hazards),
                    len(g.boss.orbs),
                    len(g.boss.beams),
                )
            )
        return trace

    assert run() == run()


@pytest.mark.parametrize("level,kind,_sfx", GUARDIAN_LEVELS)
def test_every_hit_counts_and_blinking_hop_stops_chaining(level, kind, _sfx):
    """PR #211 (no blocking) + PR #215 (blinking retreat anti-stunlock)."""
    g = _make_game(level)
    _start_fight(g)
    b = g.boss
    # Start an attack and verify a hit counts immediately during windup (PR #211)
    move = b._pick_attack(g.player)
    b.start_attack(move, g.player)
    assert b.state == "windup"
    assert b.strike(direction=1) is True
    assert b.hp == HITS - 1 and b.state == "hurt"
    # While hurt, no extra hit counts
    assert b.strike(direction=1) is False
    # After hurt finishes, guardian hops away blinking (PR #215)
    _hold(g, 45)
    assert b.state == "hop" and b.blinking is True
    assert b.strike(direction=1) is False
    # Once it lands, blinking clears and the next hit counts again
    _hold(g, 45)
    assert b.blinking is False
    assert b.strike(direction=1) is True


@pytest.mark.parametrize("level,kind,_sfx", GUARDIAN_LEVELS)
def test_adaptive_mixed_rules_prevent_spam_and_guarantee_openings(level, kind, _sfx):
    """Tom's `rl-boss.md` `mixed` decision: no duplicate consecutive moves, opening at least every 4th turn."""
    g = _make_game(level)
    _start_fight(g)
    b = g.boss
    picks = [b._pick_attack(g.player) for _ in range(16)]
    for prev, nxt in zip(picks, picks[1:]):
        assert prev != nxt, f"{kind} repeated {prev!r} twice in a row: {picks}"
    # Every sliding window of OPENING_CADENCE moves contains the opening attack
    for i in range(len(picks) - OPENING_CADENCE + 1):
        window = picks[i : i + OPENING_CADENCE]
        assert b.opening_attack in window, f"{kind} lacked opening {b.opening_attack!r} in window {window}"


@pytest.mark.parametrize("level,kind,_sfx", GUARDIAN_LEVELS)
def test_doing_nothing_loses(level, kind, _sfx):
    g = _make_game(level)
    _start_fight(g)
    g.player.pos[:] = [g.boss.arena.centerx - 20.0, g.boss.floor - 15.0]
    for _ in range(60 * 50):
        _hold(g, 1)
        if g.dead or g.player.lives <= 0:
            return
    raise AssertionError(f"{kind} never defeated a ninja who stood still")


@pytest.mark.parametrize("level,kind,_sfx", GUARDIAN_LEVELS)
def test_beatable_bare_handed_across_all_three_phases(level, kind, _sfx):
    g = _make_game(level)
    _start_fight(g)
    b, p = g.boss, g.player
    p.lives = 6
    hits = 0
    saw_phase_3 = False
    for _ in range(60 * 65):
        if b.state == "gone" or g.boss_beaten:
            break
        if b.phase == 3:
            saw_phase_3 = True
        dx = b.x - p.rect().centerx
        if b.state in ("rest", "windup", "recover", "dazed") and not b.blinking:
            g.movement = [dx < -14, dx > 14]
            if abs(dx) < 56 and p.dashing == 0:
                p.flip = dx < 0
                p.dash()
        else:
            g.movement = [False, False]
        prev = b.hp
        g.step()
        if b.hp < prev:
            hits += 1
        p.lives = max(p.lives, 1)
    assert g.boss_beaten and hits == HITS and saw_phase_3


@pytest.mark.parametrize("level,kind,_sfx", GUARDIAN_LEVELS)
def test_phase_three_drops_heart_and_switches_chamber_to_rage(level, kind, _sfx):
    g = _make_game(level)
    _start_fight(g)
    b = g.boss
    hearts_before = len(g.cm.hearts)
    b.hp = HITS_PER_PHASE + 1
    assert b.strike(direction=1)
    _hold(g, 50)
    assert b.phase == 3
    assert b.hall.mode == "rage"
    assert len(g.cm.hearts) == hearts_before + 1


@pytest.mark.parametrize("level,kind,_sfx", GUARDIAN_LEVELS)
def test_assets_portraits_calligraphy_dialogue_and_render_purity(level, kind, _sfx):
    g = _make_game(level)
    b = g.boss
    # 1x + 2x HD sprites, hall art, portraits, brush signs, and accepted sounds
    for root in ("data/images", "data/images_hd"):
        for look in (kind, f"{kind}_rage"):
            for pose in GUARDIAN_POSES:
                assert os.path.isfile(f"{root}/entities/boss/{look}/{pose}/0.png")
        for part in ("back", "front"):
            assert os.path.isfile(f"{root}/entities/boss/{kind}_hall/{part}.png")
        assert os.path.isfile(f"{root}/entities/boss/{kind}_gate/0.png")
        for i in range(3):
            assert os.path.isfile(f"{root}/entities/boss/{kind}_lantern/{i}.png")
        for face in (kind, f"{kind}_free"):
            assert os.path.isfile(f"{root}/story/face/{face}.png")
        for sign in b.title_signs:
            assert os.path.isfile(f"{root}/brush/{sign}.png")
    assert set(GUARDIAN_SOUNDS) <= set(SFX_NAMES)
    assert set(GUARDIAN_SOUNDS) <= set(BASE_VOLUME)

    # Talk lines exist and wrap cleanly within the 2-line talk box
    loc = LocalizationService.get()
    max_w = story.BOX[0] - story.FACE - 40
    for scene in (f"{kind}_before", f"{kind}_after"):
        for idx, speaker in enumerate(story.SCENES[scene], 1):
            who = loc.translate(f"talk.{speaker}")
            line = loc.translate(f"talk.{scene}.{idx}")
            assert who != f"talk.{speaker}" and line != f"talk.{scene}.{idx}"
            assert len(story.wrap(line, 8, max_w)) <= 2, f"{scene}.{idx} too long: {line!r}"

    # Render purity: normal combat + finishing freeze-frame do not mutate boss state
    gs = GameState(game=g)
    _start_fight(g)
    snap = (b.state, b.x, b.y, b.hp, b.phase, b.t, b.tick)
    surf = pygame.Surface((640, 360))
    gs.render(surf)
    assert (b.state, b.x, b.y, b.hp, b.phase, b.t, b.tick) == snap
    b.hp = 1
    b.strike(direction=1)
    g.hitstop = FINISH // 2
    gs.render(surf)


def test_every_campaign_chapter_ends_with_a_solo_guardian_finale():
    online = set(list_online_levels())
    assert len(chapters()) == 7
    for ch in chapters():
        last = ch.level_ids[-1]
        info = level_info(last)
        assert info.solo is True, f"Chapter {ch.number} finale {last} should be solo"
        assert last not in online, f"Solo boss level {last} must be excluded from online list"
        assert "(finale)" in info.setting.lower()
