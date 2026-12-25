"""Contrato dos adaptadores de conversão.

Só existe o adaptador de cópia direta. Um conversor real só deve ser registado aqui quando houver
amostras de saves dos dois lados, testes de ida e volta e validação do resultado.
"""
from __future__ import annotations

from dataclasses import dataclass

TO_WINDOWS = "android_to_windows"
TO_ANDROID = "windows_to_android"


@dataclass(frozen=True)
class Adapter:
    id: str
    version: str
    steam_app_id: str  # "*" = qualquer
    android_packages: tuple[str, ...]
    android_game_version: str
    pc_game_version: str
    android_format: str
    windows_format: str
    file_patterns: tuple[str, ...]
    transformations: str
    limitations: str
    validated: bool

    def convert(self, data: bytes, direction: str, destination: bytes | None) -> bytes:
        """Converte um ficheiro. ``destination`` é o conteúdo atual do destino (se existir)."""
        raise NotImplementedError

    def validate(self, data: bytes, direction: str) -> None:
        """Lança ValueError se o resultado não for um save íntegro."""
        raise NotImplementedError


class DirectAdapter(Adapter):
    def __init__(self):
        super().__init__("direct", "1", "*", ("*",), "*", "*", "igual", "igual", ("*",),
                         "nenhuma (cópia byte a byte)",
                         "Só serve se os dois jogos usarem exatamente o mesmo formato.", False)

    def convert(self, data, direction, destination):
        return data

    def validate(self, data, direction):
        if not data:
            raise ValueError("ficheiro vazio")


_REGISTRY: dict[str, Adapter] = {}


def register(adapter: Adapter) -> None:
    if adapter.id in _REGISTRY:
        raise ValueError(f"adaptador duplicado: {adapter.id}")
    _REGISTRY[adapter.id] = adapter


def get_adapter(adapter_id: str | None) -> Adapter:
    key = adapter_id or "direct"
    if key not in _REGISTRY:
        raise ValueError(f"adaptador desconhecido: {key}")
    return _REGISTRY[key]


def list_adapters() -> list[Adapter]:
    return list(_REGISTRY.values())


register(DirectAdapter())
