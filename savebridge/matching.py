"""Sugere associações entre aplicações Android e jogos Steam. A decisão é sempre do utilizador."""
from __future__ import annotations

from difflib import SequenceMatcher

from .discovery import norm
from .steam.library import SteamGame

_NOISE = ("recompiled", "recomp", "port", "android", "mobile", "apk")


def _clean(label: str) -> str:
    words = [w for w in label.casefold().split() if w.strip("()[]-") not in _NOISE]
    return norm(" ".join(words))


def suggest(label: str, package: str, games: list[SteamGame], aliases: dict[str, list[str]] | None = None,
            limit: int = 3) -> list[tuple[SteamGame, float]]:
    """Confiança entre 0 e 1. Nunca chega a 1: o título igual não prova compatibilidade."""
    scored = []
    keys = {_clean(label), norm(package.rsplit(".", 1)[-1])} - {""}
    for game in games:
        names = [game.name, *(aliases or {}).get(game.appid, [])]
        best = max((SequenceMatcher(None, k, norm(n)).ratio() for k in keys for n in names), default=0.0)
        if best >= 0.6:
            scored.append((game, round(min(best, 0.95), 2)))
    scored.sort(key=lambda item: -item[1])
    return scored[:limit]


def is_ambiguous(suggestions: list[tuple[SteamGame, float]]) -> bool:
    return (not suggestions or suggestions[0][1] < 0.85
            or (len(suggestions) > 1 and suggestions[0][1] - suggestions[1][1] < 0.1))
