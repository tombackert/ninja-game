"""The guardians of the gates after the Gatekeeper (scripts/boss.py), by the `kind` a map names."""

from scripts.guardians.ember import EmberKeeper
from scripts.guardians.shadow import RedShadow
from scripts.guardians.stone import Stonebound
from scripts.guardians.tide import Tidebound

GUARDIANS = {cls.KIND: cls for cls in (Stonebound, EmberKeeper, Tidebound, RedShadow)}

__all__ = ["EmberKeeper", "GUARDIANS", "RedShadow", "Stonebound", "Tidebound"]
