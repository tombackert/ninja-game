"""The guardians of the gates after the Gatekeeper (scripts/boss.py), by the `kind` a map names."""

from scripts.guardians.shadow import RedShadow

GUARDIANS = {cls.KIND: cls for cls in (RedShadow,)}

__all__ = ["GUARDIANS", "RedShadow"]
