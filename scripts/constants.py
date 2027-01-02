"""Gameplay and tuning constants.

Centralizes numeric tuning values to eliminate magic numbers and enable
consistent adjustments.
"""

# Physics / Movement
GRAVITY_ACCEL = 0.1  # acceleration per frame (positive down)
MAX_FALL_SPEED = 5  # vertical velocity clamp
HORIZONTAL_FRICTION = 0.1  # velocity reduction per frame when no input
WALL_SLIDE_MAX_SPEED = 0.5  # downward velocity cap when wall sliding
JUMP_VELOCITY = -3  # initial Y velocity for a jump
WALL_JUMP_HORIZONTAL_VEL = 3.5  # horizontal push from wall jump
WALL_JUMP_VERTICAL_VEL = -2.5  # vertical component of wall jump

# Water (water world): the water layer slows and carries everything in it
WATER_MOVE_SCALE = 0.7  # share of the run input that moves an entity in water
WATER_GRAVITY = 0.05  # sinking acceleration per frame in water
WATER_DRAG = 0.94  # share of vertical velocity kept per frame (sinks at most ~0.83 px/frame)
WATER_MAX_SINK = 1.5  # vertical speed cap in water: a fall into water slows at once
SWIM_STROKE_VELOCITY = -2.0  # upward velocity of a swim stroke (jump under water)
SWIM_STROKE_COOLDOWN = 12  # frames between two strokes
WATER_DASH_SPEED = 4  # dash speed in water (DASH_SPEED on land)
BREATH_FRAMES = 720  # frames a swimmer's head can stay under water (12 s)
BREATH_BUBBLE_FRAMES = 45  # a breathed-out bubble every this many frames under water
# Flow of a water tile -> push per frame (px): 0 still, 1 right, 2 left, 3 up, 4 down
WATER_CURRENTS = {0: (0, 0), 1: (0.5, 0), 2: (-0.5, 0), 3: (0, -1.5), 4: (0, 1.0)}

# Dash
DASH_DURATION_FRAMES = 60  # total dash frames magnitude (positive or negative)
DASH_DECEL_TRIGGER_FRAME = 51  # frame at which abrupt slow-down occurs
DASH_MIN_ACTIVE_ABS = 50  # absolute value threshold to consider in dash effects
DASH_SPEED = 8  # horizontal speed during primary dash frames

# Combat / Shooting
PROJECTILE_SPEED = 3.5  # base projectile horizontal speed
PROJECTILE_LIFETIME_FRAMES = 360  # frames before projectile expires (legacy hardcoded value)
GUN_COOLDOWN_FRAMES = 10  # frames between gun shots
GUN_MAX_RANGE = 130  # px (~8 tiles: safe mid-range, clearly visible end on screen)
GUN_PICKUP_AMMO = 8  # bullets granted per item-block pickup (base Lv 1)

# Rifle (store item): fast sniper shot, limited range & charges per pickup
RIFLE_PROJECTILE_SPEED = 6.5  # rifle bullet speed
RIFLE_COOLDOWN_FRAMES = 25  # frames between rifle shots
RIFLE_AMMO_COST = 2  # ammo consumed per rifle shot from the legacy wallet pool (tools/items_e2e_bot.py)
RIFLE_MAX_RANGE = 195  # px (~12 tiles: safe long-range, visibly ends inside viewport)
RIFLE_PICKUP_AMMO = 4  # shots granted per item-block pickup (base Lv 1)

# Ninja stars (store item): arcing, piercing, consumable
STAR_SPEED_X = 3.0  # shuriken horizontal speed
STAR_SPEED_Y = -1.5  # shuriken initial vertical (upward) speed
STAR_GRAVITY = 0.08  # shuriken gravity per frame (lighter than player gravity)
STAR_COOLDOWN_FRAMES = 15  # frames between star throws
STAR_PICKUP_COUNT = 8  # stars granted per item-block pickup (base Lv 1)

# Super Star (timed power-spike from item blocks)
SUPER_STAR_DURATION_FRAMES = 540  # 9 s base invulnerability + speed + contact kill
SUPER_STAR_UPGRADE_BONUS_FRAMES = 90  # +1.5 s per Armory upgrade level
SUPER_STAR_SPEED_MULT = 1.28  # horizontal speed multiplier while Star is active
SUPER_STAR_WARN_FRAMES = 120  # last 2 s blink warning

# Item Blocks (Mario-style in-level powerup crates)
ITEM_BLOCK_BUMP_FRAMES = 10  # upward bounce duration when hit
ITEM_PICKUP_RISE_FRAMES = 18  # frames a spawned item rises out of the block
ITEM_PICKUP_GRAB_DELAY = 10  # frames before the rising item can be grabbed
POWERUP_LOST_FX_FRAMES = 18  # visual shatter ring when a hit knocks off a powerup

# Level-clear economy bonuses (rebalanced progression)
LEVEL_CLEAR_BASE_COINS = 40
LEVEL_CLEAR_CHAPTER_BONUS = 20  # +20 coins per chapter (Ch 1: +60, Ch 7: +180)
LEVEL_CLEAR_NO_DEATH_BONUS = 30
LEVEL_CLEAR_NEW_BEST_BONUS = 20

# Sword (store item): melee slash, no ammo
SWORD_COOLDOWN_FRAMES = 18  # frames between sword swings
SWORD_REACH = 22  # slash hitbox width in facing direction
SWORD_HITBOX_HEIGHT = 18  # slash hitbox height (centered on player)
SWORD_SLASH_VFX_FRAMES = 6  # frames the slash effect is rendered

# Grapple hook (store item): pure mobility
GRAPPLE_RANGE = 140  # max hook distance in px
GRAPPLE_RAY_STEP = 4  # ray sampling step (< tile size 16, cannot skip tiles)
GRAPPLE_PULL_SPEED = 4.0  # player pull speed toward anchor
GRAPPLE_COOLDOWN_FRAMES = 45  # frames between grapple shots
GRAPPLE_WHIFF_COOLDOWN_FRAMES = 15  # shorter cooldown when hook misses
GRAPPLE_MAX_FRAMES = 60  # safety timeout for a pull
GRAPPLE_ARRIVE_DIST = 6  # release distance to anchor

# Gear (passive items)
SHIELD_REARM_FRAMES = 600  # ~10 s until next shield charge arms
# A hit (bullet, star, spikes, flame, an enemy that hurts on touch) costs a
# life, then the player blinks this long and nothing hits them
HIT_INVULNERABLE_FRAMES = 90  # 1.5 s
HIT_KNOCKBACK_X = 2.5  # touch hits throw the player away from what hit them ...
HIT_KNOCKBACK_Y = -2.5  # ... and up
# Landing on an enemy from above kills it (any kind) and bounces the player up
STOMP_BOUNCE_VELOCITY = -2.2  # a little lower than a jump (JUMP_VELOCITY)
STOMP_MARGIN = 4  # px the feet may already be inside the enemy's head last frame
AIR_JUMP_VELOCITY = -2.7  # moon boots double jump (weaker than ground jump)
MAGNET_RADIUS = 48  # coin magnet attraction radius
MAGNET_PULL_SPEED = 1.8  # coin movement toward player per frame
# Hearts (placed along the route by tools/worlds/hearts.py): one life back, up
# to the lives the level started with; with full lives a heart pays coins
HEART_COINS = 10
SPARK_PARTICLE_SPEED_MAX = 5  # random() * this for spark speed
SPARK_COUNT_ENEMY_HIT = 30  # sparks spawned when enemy killed or hit
SPARK_COUNT_DASH_COLLIDE = 30  # sparks spawned when dash collision occurs
SPARK_COUNT_PROJECTILE = 4  # sparks spawned on projectile spawn or impact

# Timers / Transitions
DEAD_ANIM_FADE_START = 10  # frame at which transition fade begins after death
RESPAWN_DEAD_THRESHOLD = 40  # frames until respawn when dead animation
TRANSITION_MAX = 30  # max positive transition value
TRANSITION_START = -30  # starting negative transition value
QUICK_RESTART_TRANSITION = -8  # snappy ~133 ms iris open for one-key instant restart
AIR_TIME_FATAL = 420  # frames in air before considered 'dead'
FALL_KILL_DEPTH = 4  # a fall kills once the player is this many tiles below the level's lowest solid tile

# Game feel (looks and sound only: none of these change a simulated tick)
# Hit-stop: a kill or a hit holds the picture this many frames; the run's
# timer leaves them out (GameState.update)
# (felt more than seen: longer holds, or a white flash, read as stutter in playtests)
HITSTOP_KILL_FRAMES = 4  # a dash, stomp or sword kill
HITSTOP_HIT_FRAMES = 6  # the player takes a hit
# Squash & stretch: the ninja's sprite goes wide and flat on landing, tall
# and thin on take-off, and springs back over SQUASH_FRAMES
SQUASH_FRAMES = 9
LAND_FX_MIN_SPEED = 0.8  # slower touchdowns (standing still, a ledge at the apex) make none
LAND_SQUASH_MIN = 0.12  # a soft landing
LAND_SQUASH_MAX = 0.3  # a landing at MAX_FALL_SPEED
JUMP_STRETCH = 0.22
# In the air the sprite follows the arc: a touch wide at the apex, thinner
# while it rises and thinnest falling at MAX_FALL_SPEED (Player.air_stretch)
AIR_APEX_WIDE = 0.05
AIR_RISE_THIN = 0.06
AIR_FALL_THIN = 0.12
# An air jump (moon boots, letting go of the grapple) flips the ninja once,
# slow enough to follow; wall jumps do not (chimneys would chain flips)
SPIN_FRAMES = 26
CHEER_VELOCITY = -2.3  # the somersault at the flag: ~26 px up, 46 frames
# Roll (down key, looks only): the tucked ninja turns over once. On the
# ground one full turn per this many pixels rolled, about the girth of the
# tuck (pi x 11 px), so it rolls, not slides; in the air a tucked flip
ROLL_TURN_PX = 34
ROLL_AIR_FRAMES = 28  # the flip's length in the air (it rolls on if it lands first)
ROLL_END_SQUASH = 0.15  # coming up out of a roll on the ground
# Dash: the ninja stays visible, stretched along the dash, and leaves
# fading half-transparent afterimages of the ticks it dashed through
DASH_STRETCH = (1.1, 0.92)  # on top of the lunge pose (the dash animation)
DASH_TRAIL_TICKS = 8  # an afterimage fades out over this many ticks
DASH_TRAIL_EVERY = 2  # one afterimage per this many ticks (a dash covers 8 px a tick)
DASH_TRAIL_LEN = 3  # afterimages drawn at most
DASH_TRAIL_ALPHA = 150  # the newest afterimage; older ones fade linearly
# Breath warning beeps when the meter drops to 2 of 6 bubbles, then 1
BREATH_WARN_FRAMES = (BREATH_FRAMES // 3, BREATH_FRAMES // 6)

# Input feel (GameState / Input-level only: never changes game.step() physics)
JUMP_BUFFER_FRAMES = 6  # frames a jump press waits for landing or wall contact
DASH_BUFFER_FRAMES = 5  # frames a dash press waits for the dash cooldown to finish
WALL_JUMP_GRACE_FRAMES = 5  # frames after leaving a wall slide where a wall jump still fires

# Moving elements (deterministic from hazards.clock; scripts/hazards.py)
PLATFORM_HEIGHT = 10  # px thickness of a moving platform (one-way top-solid)
PLATFORM_PERIOD = 360  # default round-trip frames (6.0 s at 60 FPS)
PLATFORM_DEFAULT_WIDTH = 3  # default width in tiles (48 px)
SAW_PERIOD = 260  # default patrol round-trip frames (4.3 s at 60 FPS)
SAW_HIT_RADIUS = 7  # fair inset lethal circle radius in px (20 px visual blade)
SPRING_VELOCITY = -4.65  # upward bounce velocity (vs JUMP_VELOCITY = -3.0; ~6.6 tiles high)
SPRING_SIDE_VX = 4.6  # horizontal launch speed for wall-mounted springs
SPRING_SIDE_VY = -2.8  # upward lift for wall-mounted springs
SPRING_DOWN_VY = 3.5  # downward bounce for ceiling-mounted springs
SPRING_ANIM_FRAMES = 18  # visual coil boing oscillation duration (cosmetic)

# Camera
CAMERA_EASE_FRAMES = 30  # each frame covers 1/N of the remaining distance ("classic")
CALM_CAMERA_EASE_FRAMES = 15  # same for the "calm" style
CALM_CAMERA_DEADZONE_X = 32  # px the player can move off center before the camera follows
CALM_CAMERA_BAND_Y = 48  # mid-air, the camera follows vertically only beyond this many px
CALM_CAMERA_SNAP = 0.1  # px; closer than this, the camera stops on its target
# Faster up or down than a jump, the camera goes along (Game._camera_fall)
FALL_CAMERA_PACE_FRAMES = 5  # it takes up the speed, and gives with a landing, over this many frames
FALL_CAMERA_EASE_FRAMES = 12  # in a fall at full speed: as CAMERA_EASE_FRAMES, in both styles
FALL_CAMERA_LEAD = 0  # px a fall at full speed looks ahead

# Misc
LEAF_SPAWNER_CLOUD_COUNT = 16  # number of clouds (also used for initial cloud count)
SAVE_DEFAULT_LIVES = 3

__all__ = [name for name in globals().keys() if name.isupper()]
