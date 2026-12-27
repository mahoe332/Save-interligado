"""Adaptadores de conversão por jogo + análise de amostras de save.

Regra de ouro: sem evidência e sem teste, não há conversão. Um adaptador só
entra no registro quando declara jogo/versões/formatos e valida a saída.
Nada aqui contorna DRM, anti-cheat ou criptografia vinculada a conta.
"""
from __future__ import annotations

import hashlib
import json
import math
import shutil
import sqlite3
import zipfile
import zlib
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class AdapterInfo:
    name: str
    title: str
    steam_app_id: str
    android_packages: list[str]
    android_version: str = ""
    windows_version: str = ""
    source_format: str = ""
    target_format: str = ""
    file_patterns: list[str] = field(default_factory=list)
    transformations: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    confidence: str = "experimental"   # experimental | validated
    validated: bool = False


class Adapter:
    info: AdapterInfo

    def convert(self, src_dir: Path, dst_dir: Path, direction: str) -> list[str]:
        """direction: 'android_to_windows' | 'windows_to_android'. Retorna logs."""
        raise NotImplementedError

    def validate(self, folder: Path) -> list[str]:
        """Lista de problemas; vazia = válido."""
        return []


class DirectCopyAdapter(Adapter):
    """Cópia direta para jogos cujo save é byte a byte igual nos dois lados.

    Só deve ser marcado como validado num perfil depois de teste real
    (jogar, salvar, sincronizar, abrir do outro lado e conferir).
    """

    def __init__(self, title: str, steam_app_id: str, packages: list[str],
                 patterns: list[str] | None = None, validated: bool = False):
        self.info = AdapterInfo(
            name="direct-copy", title=title, steam_app_id=steam_app_id,
            android_packages=packages, source_format="idêntico",
            target_format="idêntico", file_patterns=patterns or ["*"],
            transformations=["nenhuma — cópia direta"],
            limitations=["só é seguro se o formato for realmente idêntico"],
            confidence="validated" if validated else "experimental",
            validated=validated)

    def convert(self, src_dir: Path, dst_dir: Path, direction: str) -> list[str]:
        from .sync import atomic_copy

        logs = []
        for pattern in self.info.file_patterns:
            for src in sorted(Path(src_dir).rglob(pattern)):
                if src.is_file():
                    dst = Path(dst_dir) / src.relative_to(src_dir)
                    atomic_copy(src, dst)
                    logs.append(f"copiado: {src.relative_to(src_dir)}")
        return logs


_REGISTRY: dict[str, Adapter] = {}


def register(adapter: Adapter) -> None:
    _REGISTRY[adapter.info.name] = adapter


def get_adapter(name: str | None) -> Adapter | None:
    return _REGISTRY.get(name or "")


def list_adapters() -> list[AdapterInfo]:
    return [a.info for a in _REGISTRY.values()]


# ---------------------------------------------------------------------------
# Análise de amostra (local, sem enviar nada para fora)
# ---------------------------------------------------------------------------
@dataclass
class SampleReport:
    path: str
    size: int
    sha256: str
    detected: str
    entropy: float
    printable_ratio: float
    notes: list[str] = field(default_factory=list)

    def describe(self) -> str:
        lines = [f"{self.path}", f"  tamanho: {self.size} bytes",
                 f"  sha256: {self.sha256}", f"  formato provável: {self.detected}",
                 f"  entropia: {self.entropy:.2f} bits/byte",
                 f"  texto imprimível: {self.printable_ratio:.0%}"]
        lines += [f"  - {n}" for n in self.notes]
        return "\n".join(lines)


def _entropy(data: bytes) -> float:
    if not data:
        return 0.0
    counts = Counter(data)
    return -sum((c / len(data)) * math.log2(c / len(data)) for c in counts.values())


def analyze_sample(path: str | Path) -> SampleReport:
    path = Path(path)
    data = path.read_bytes()
    notes: list[str] = []
    detected = "binário desconhecido"
    head = data[:16]
    if head.startswith(b"PK\x03\x04"):
        detected = "ZIP (contêiner)"
        try:
            with zipfile.ZipFile(path) as zf:
                names = zf.namelist()
            notes.append(f"entradas no ZIP: {', '.join(names[:20])}")
        except Exception as exc:
            notes.append(f"ZIP ilegível: {exc}")
    elif head.startswith(b"\x1f\x8b"):
        detected = "gzip"
    elif head.startswith(b"SQLite format 3"):
        detected = "SQLite"
        try:
            conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            tables = [r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")]
            conn.close()
            notes.append(f"tabelas: {', '.join(tables)}")
        except Exception as exc:
            notes.append(f"SQLite ilegível: {exc}")
    elif head[:1] in (b"{", b"["):
        try:
            json.loads(data.decode("utf-8"))
            detected = "JSON"
        except Exception:
            detected = "texto começando como JSON (inválido/truncado)"
    else:
        # zlib cru costuma começar com 0x78
        if head[:1] == b"\x78":
            try:
                zlib.decompress(data)
                detected = "zlib"
            except Exception:
                pass
    printable = sum(1 for byte in data if 32 <= byte < 127 or byte in (9, 10, 13))
    ratio = printable / len(data) if data else 0.0
    if ratio > 0.9 and detected == "binário desconhecido":
        detected = "texto puro"
    entropy = _entropy(data)
    if entropy > 7.5 and detected == "binário desconhecido":
        notes.append("entropia alta: pode estar comprimido ou criptografado — "
                     "conversão automática não é segura sem documentação")
    if len(data) >= 4:
        notes.append(f"primeiros bytes: {data[:16].hex(' ')}")
        notes.append(f"últimos bytes: {data[-16:].hex(' ')} "
                     "(checksum costuma ficar no fim)")
    return SampleReport(str(path), len(data), hashlib.sha256(data).hexdigest(),
                        detected, entropy, ratio, notes)


def compare_samples(path_a: str | Path, path_b: str | Path) -> list[str]:
    """Compara duas amostras do mesmo jogo (Android vs Windows)."""
    a, b = Path(path_a).read_bytes(), Path(path_b).read_bytes()
    lines = []
    if a == b:
        return ["arquivos idênticos byte a byte — cópia direta é viável"]
    lines.append(f"tamanhos: {len(a)} vs {len(b)} bytes")
    common = 0
    for x, y in zip(a, b):
        if x != y:
            break
        common += 1
    lines.append(f"prefixo idêntico: {common} bytes")
    suffix = 0
    for x, y in zip(reversed(a), reversed(b)):
        if x != y:
            break
        suffix += 1
    lines.append(f"sufixo idêntico: {suffix} bytes")
    ra, rb = analyze_sample(path_a), analyze_sample(path_b)
    lines.append(f"formatos: {ra.detected} vs {rb.detected}")
    if common == 0 and ra.detected == rb.detected == "binário desconhecido":
        lines.append("sem estrutura comum visível — não converter sem "
                     "documentação do formato ou ferramenta comunitária legítima")
    return lines
