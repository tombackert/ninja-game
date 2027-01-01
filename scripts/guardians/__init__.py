"""The guardians of the gates after the Gatekeeper (scripts/boss.py), by the `kind` a map names."""

from scripts.guardians.shadow import RedShadow
from scripts.guardians.stone import Stonebound

GUARDIANS = {cls.KIND: cls for cls in (Stonebound, RedShadow)}

__all__ = ["GUARDIANS", "RedShadow", "Stonebound"]
