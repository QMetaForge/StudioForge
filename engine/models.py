"""Model registry: short aliases -> real model ids.

Used by both backends: claude-code (headless CLI) and api (SDK).
Full model ids pass through unchanged, so new models work without code edits.
"""
from __future__ import annotations

from enum import Enum


class ModelAlias(str, Enum):
    FABLE = "fable"        # максимальный интеллект, дороже/медленнее
    OPUS = "opus"          # основной рабочий флагман
    SONNET = "sonnet"      # баланс скорость/качество
    HAIKU = "haiku"        # быстрый и дешёвый (ревью, простые роли)


ALIAS_TO_MODEL = {
    ModelAlias.FABLE: "claude-fable-5",
    ModelAlias.OPUS: "claude-opus-5",
    ModelAlias.SONNET: "claude-sonnet-5",
    ModelAlias.HAIKU: "claude-haiku-4-5",
}

ALIASES = [a.value for a in ModelAlias]


def resolve_model(name: "str | None") -> "str | None":
    """Alias -> model id; full ids pass through; None stays None."""
    if not name:
        return None
    key = name.strip().lower()
    for alias, model_id in ALIAS_TO_MODEL.items():
        if key == alias.value:
            return model_id
    if key.startswith("claude-"):
        return name
    raise ValueError(
        f"unknown model '{name}'; use one of {ALIASES} or a full claude-* id")
