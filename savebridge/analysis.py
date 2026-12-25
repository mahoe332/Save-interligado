"""Comparação local de duas amostras de save, para investigar formatos. Não envia nada."""
from __future__ import annotations

import gzip
import hashlib
import math
import zlib
from collections import Counter
from pathlib import Path

from .paths import MAX_FILE_BYTES

_MAGIC = {b"SQLite format 3\x00": "SQLite", b"PK\x03\x04": "ZIP", b"\x1f\x8b": "gzip",
          b"GVAS": "Unreal GVAS", b"<?xml": "XML", b"\x28\xb5\x2f\xfd": "Zstandard"}


def inspect(data: bytes) -> dict:
    kind = next((name for magic, name in _MAGIC.items() if data.startswith(magic)), None)
    if kind is None and data[:2] in (b"\x78\x01", b"\x78\x9c", b"\x78\xda"):
        kind = "zlib"
    if kind is None and data.lstrip()[:1] in (b"{", b"["):
        kind = "possível JSON"
    counts = Counter(data)
    entropy = -sum(c / len(data) * math.log2(c / len(data)) for c in counts.values()) if data else 0.0
    checksums = []
    if len(data) > 8:
        for order in ("little", "big"):
            if int.from_bytes(data[-4:], order) == zlib.crc32(data[:-4]):
                checksums.append(f"CRC32 no fim ({order})")
            if int.from_bytes(data[:4], order) == zlib.crc32(data[4:]):
                checksums.append(f"CRC32 no início ({order})")
    decompressed = None
    if kind == "gzip":
        try:
            with gzip.GzipFile(fileobj=__import__("io").BytesIO(data)) as stream:
                decompressed = len(stream.read(MAX_FILE_BYTES))
        except (OSError, EOFError, zlib.error):
            pass
    return {"size": len(data), "sha256": hashlib.sha256(data).hexdigest(), "type": kind or "desconhecido",
            "header_hex": data[:16].hex(" "), "entropy": round(entropy, 2), "checksums": checksums,
            "decompressed_size": decompressed}


def compare(a: Path, b: Path) -> dict:
    for path in (a, b):
        if path.stat().st_size > MAX_FILE_BYTES:
            raise ValueError("ficheiro demasiado grande")
    da, db = a.read_bytes(), b.read_bytes()
    common = next((i for i, (x, y) in enumerate(zip(da, db)) if x != y), min(len(da), len(db)))
    info_a, info_b = inspect(da), inspect(db)
    notes = []
    if da == db:
        notes.append("Conteúdo idêntico.")
    elif info_a["type"] != info_b["type"]:
        notes.append("Tipos diferentes: é provável que seja preciso um adaptador.")
    else:
        notes.append("Conteúdo diferente. Isto não prova compatibilidade nem incompatibilidade.")
    if max(info_a["entropy"], info_b["entropy"]) > 7.5:
        notes.append("Entropia alta: possível compressão ou encriptação. Não se tenta contornar encriptação.")
    return {"a": info_a, "b": info_b, "identical": da == db, "common_prefix": common, "notes": notes}
