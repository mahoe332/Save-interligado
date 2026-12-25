"""Os dois lados de uma sincronização. O lado Android está em net/hub.py."""
from __future__ import annotations

import hashlib
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

from ..paths import MAX_FILE_BYTES, MAX_FILES_PER_FOLDER, check_relpath, is_link, safe_join


@dataclass(frozen=True)
class FileInfo:
    sha256: str
    size: int
    modified: float = 0.0


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class LocalSide:
    def __init__(self, root: Path):
        self.root = Path(root)

    def list(self) -> dict[str, FileInfo]:
        if not self.root.is_dir():
            raise FileNotFoundError(f"a pasta não existe: {self.root}")
        found: dict[str, FileInfo] = {}
        stack = [self.root]
        while stack:
            for item in stack.pop().iterdir():
                if is_link(item):
                    continue
                if item.is_dir():
                    stack.append(item)
                    continue
                rel = item.relative_to(self.root).as_posix()
                if rel.endswith((".sbtmp", ".sbold")):
                    continue
                check_relpath(rel)
                info = item.stat()
                if info.st_size > MAX_FILE_BYTES:
                    raise ValueError(f"ficheiro demasiado grande: {rel}")
                with item.open("rb") as stream:
                    digest = hashlib.file_digest(stream, "sha256").hexdigest()
                found[rel] = FileInfo(digest, info.st_size, info.st_mtime)
                if len(found) > MAX_FILES_PER_FOLDER:
                    raise ValueError("demasiados ficheiros: escolha uma pasta mais específica")
        return found

    def read(self, relpath: str) -> bytes:
        return safe_join(self.root, relpath).read_bytes()

    def write(self, relpath: str, data: bytes) -> None:
        """Escreve num temporário na mesma pasta, verifica e só depois substitui (atómico)."""
        target = safe_join(self.root, relpath)
        target.parent.mkdir(parents=True, exist_ok=True)
        handle, temp = tempfile.mkstemp(dir=target.parent, suffix=".sbtmp")
        try:
            with os.fdopen(handle, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            if sha256(Path(temp).read_bytes()) != sha256(data):
                raise OSError(f"verificação falhou ao escrever {relpath}")
            os.replace(temp, target)
        finally:
            Path(temp).unlink(missing_ok=True)

    def delete(self, relpath: str) -> None:
        safe_join(self.root, relpath).unlink(missing_ok=True)
