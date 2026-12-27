"""Qual save parece mais avançado/completo?

Não existe leitura universal do progresso dentro de um save binário, então
combinamos sinais observáveis, do mais forte para o mais fraco:

1. estrutura conhecida do jogo (ex.: Ren'Py — número de slots .save e o
   arquivo persistent, que guarda o que já foi visto/desbloqueado);
2. quantidade de arquivos de save e tamanho total (progresso maior tende
   a gerar save maior/mais arquivos);
3. data do arquivo mais novo (sinal fraco: relógio e cópias enganam).

O resultado é uma recomendação explicada para a pessoa decidir — nunca
uma decisão automática só pela data.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from pathlib import Path

SAVE_SUFFIXES = (".save", ".sav", ".bin", ".dat", ".json", ".xml",
                 ".sqlite", ".db")


@dataclass
class SaveProgress:
    score: float = 0.0
    reasons: list[str] = field(default_factory=list)
    newest: float = 0.0
    total_size: int = 0
    file_count: int = 0

    def describe(self) -> str:
        when = (time.strftime("%d/%m %H:%M", time.localtime(self.newest))
                if self.newest else "sem data")
        return "; ".join(self.reasons + [f"última alteração {when}"])


def analyze_save_folder(root: str | Path) -> SaveProgress:
    root = Path(root)
    progress = SaveProgress()
    if not root.is_dir():
        progress.reasons.append("pasta vazia ou inexistente")
        return progress
    files = [p for p in root.rglob("*") if p.is_file()
             and ".savebridge-" not in p.name]
    progress.file_count = len(files)
    progress.total_size = sum(p.stat().st_size for p in files)
    progress.newest = max((p.stat().st_mtime for p in files), default=0.0)

    renpy_slots = [p for p in files if p.suffix == ".save"]
    persistent = [p for p in files if p.name == "persistent"]
    if renpy_slots or persistent:
        manual = [p for p in renpy_slots
                  if not p.name.startswith(("auto-", "_reload"))]
        progress.score += 10 * len(manual) + 3 * len(renpy_slots)
        progress.reasons.append(
            f"{len(manual)} save(s) manual(is), "
            f"{len(renpy_slots)} slot(s) no total")
        if persistent:
            size = persistent[0].stat().st_size
            progress.score += math.log10(size + 1) * 4
            progress.reasons.append(
                f"progresso geral (persistent) de {size // 1024} KB")
    save_files = [p for p in files
                  if p.suffix.lower() in SAVE_SUFFIXES
                  or p.name.lower().startswith("save")]
    if save_files and not renpy_slots:
        progress.score += 5 * len(save_files)
        progress.reasons.append(f"{len(save_files)} arquivo(s) de save")
    progress.score += math.log10(progress.total_size + 1) * 2
    progress.reasons.append(
        f"{progress.file_count} arquivo(s), "
        f"{progress.total_size // 1024} KB no total")
    return progress


def compare_progress(android_dir: str | Path,
                     windows_dir: str | Path) -> tuple[SaveProgress,
                                                       SaveProgress, str]:
    """(celular, pc, recomendação em linguagem simples)."""
    phone = analyze_save_folder(android_dir)
    pc = analyze_save_folder(windows_dir)
    # Recência entra só como desempate fraco.
    if phone.newest and pc.newest:
        newer = phone if phone.newest > pc.newest else pc
        newer.score += 1.0
    diff = phone.score - pc.score
    if abs(diff) < 2:
        verdict = ("Os dois parecem parecidos em avanço; escolha pelo "
                   "progresso que você lembra de ter feito por último.")
    elif diff > 0:
        verdict = ("O save do CELULAR parece mais avançado/completo; "
                   "a recomendação é manter o do celular nos dois.")
    else:
        verdict = ("O save do PC parece mais avançado/completo; "
                   "a recomendação é manter o do PC nos dois.")
    return phone, pc, verdict
