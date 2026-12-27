"""Log detalhado para diagnóstico: arquivo com hora, relatório do celular
e o motivo de cada jogo estar (ou não) pronto para sincronizar.

É este arquivo que o usuário manda quando algo não funciona. Nunca grava
token de pareamento nem conteúdo de save — só nomes, caminhos, tamanhos
e decisões do programa.
"""
from __future__ import annotations

import threading
import time
from collections import Counter
from pathlib import Path

from .profiles import match_confidence

MAX_LOG_BYTES = 2 * 1024 * 1024


class DetailLog:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        if self.path.exists() and self.path.stat().st_size > MAX_LOG_BYTES:
            self.path.replace(self.path.with_suffix(".log.old"))

    def write(self, text: str) -> None:
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        lines = str(text).splitlines() or [""]
        with self._lock:
            with open(self.path, "a", encoding="utf-8") as fh:
                for line in lines:
                    fh.write(f"[{stamp}] {line}\n")

    def read(self) -> str:
        return self.path.read_text(encoding="utf-8", errors="replace") \
            if self.path.exists() else ""


def format_android_report(report: dict, apps: list[dict]) -> str:
    lines = ["=== Relatório do celular ==="]
    lines.append(f"aparelho: {report.get('device_name', '?')} | "
                 f"Android: {report.get('android_version', '?')} "
                 f"(SDK {report.get('sdk', '?')}) | "
                 f"SaveBridge celular: {report.get('app_version', '?')}")
    access = report.get("all_files_access")
    lines.append(f"permissão 'acesso a todos os arquivos': "
                 f"{'SIM' if access else 'NÃO' if access is False else '?'}")
    if report.get("external_root"):
        lines.append(f"armazenamento externo: {report['external_root']}")
    with_candidates = [a for a in apps if a.get("save_candidates")]
    lines.append(f"apps reportados: {len(apps)} | com pasta de save "
                 f"acessível: {len(with_candidates)} | sem pasta acessível: "
                 f"{len(apps) - len(with_candidates)}")
    for app in with_candidates:
        lines.append(f"  [save] {app.get('name')} ({app.get('package')}) "
                     f"v{app.get('version', '?')}")
        for cand in app.get("save_candidates", []):
            files = cand.get("files", [])
            names = ", ".join(str(f.get("rel")) for f in files[:12])
            if len(files) > 12:
                names += f", … (+{len(files) - 12})"
            lines.append(f"      pasta: {cand.get('path')} "
                         f"(confiança {cand.get('confidence', 0):.0%}, "
                         f"{len(files)} arquivo(s): {names})")
    for folder in report.get("saf_folders", []):
        lines.append(f"  [pasta autorizada] {folder}")
    for error in report.get("scan_errors", [])[:40]:
        lines.append(f"  [erro de leitura] {error}")
    phone_log = report.get("phone_log") or []
    if phone_log:
        lines.append("--- registro do celular ---")
        lines.extend(f"  {line}" for line in phone_log[-60:])
    return "\n".join(lines)


def format_matches(matches, steam_games, android_apps) -> str:
    counts = Counter(m.status for m in matches)
    lines = ["=== Correspondência Steam × celular ===",
             f"jogos Steam: {len(steam_games)} | apps no celular: "
             f"{len(android_apps)} | por estado: "
             + ", ".join(f"{k}={v}" for k, v in sorted(counts.items()))]
    for match in matches:
        if match.status == "sem_correspondencia":
            continue
        lines.append(
            f"  [{match.status}] {match.title} (Steam {match.steam_app_id})"
            f" ↔ {match.android_name or '-'} ({match.android_package or '-'})"
            f" confiança {match.confidence:.0%} — {match.reason}")
        if match.android_path:
            lines.append(f"      celular: {match.android_path} "
                         f"({match.android_files} arquivo(s))")
        if match.windows_path:
            lines.append(f"      PC: {match.windows_path}")
        for cand in match.windows_candidates:
            lines.append(f"      candidato PC [{cand.confidence:.0%}] "
                         f"{cand.path} — {cand.reason}")
    # Quase-correspondências: onde a correção costuma estar quando dá 0.
    near = []
    matched_packages = {m.android_package for m in matches if m.android_package}
    for game in steam_games:
        for app in android_apps:
            if app.get("package") in matched_packages:
                continue
            confidence = match_confidence(app.get("name", ""), game.name)
            if 0.35 <= confidence < 0.85:
                near.append((confidence, game.name, app.get("name", ""),
                             app.get("package", ""),
                             bool(app.get("save_candidates"))))
    near.sort(reverse=True)
    if near:
        lines.append("--- nomes parecidos que NÃO foram aceitos "
                     "(confiança baixa demais) ---")
        for confidence, game, app_name, package, has_save in near[:25]:
            lines.append(f"  {confidence:.0%}  Steam '{game}' × celular "
                         f"'{app_name}' ({package})"
                         f"{' [tem pasta de save]' if has_save else ''}")
    if counts.get("pronto", 0) == 0:
        lines.append("--- por que deu 0 prontos (leitura automática) ---")
        if not android_apps:
            lines.append("  o celular ainda não reportou apps.")
        elif not any(a.get("save_candidates") for a in android_apps):
            lines.append("  nenhum app do celular tem pasta de save "
                         "acessível: ou a permissão de arquivos não foi "
                         "concedida, ou os saves estão na pasta privada "
                         "dos apps.")
        elif counts.get("sem_correspondencia", 0) == len(matches):
            lines.append("  nenhum nome do celular bateu com os jogos da "
                         "Steam; veja as quase-correspondências acima.")
        for status, hint in (
                ("sem_save_celular", "jogo achado no celular, mas sem pasta "
                                     "de save acessível nele"),
                ("sem_save_pc", "save achado no celular, mas a pasta do PC "
                                "não foi achada com certeza"),
                ("ambiguo", "correspondência ambígua ou fraca, o programa "
                            "não adivinha")):
            if counts.get(status):
                lines.append(f"  {counts[status]} jogo(s) em '{status}': "
                             f"{hint}.")
    return "\n".join(lines)
