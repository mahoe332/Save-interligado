"""Correspondência automática: jogos Steam × apps Android × pastas de save.

O objetivo é o usuário só apertar "Sincronizar": o programa acha a pasta
no PC e no celular sozinho. Só entra como "pronto" o que tiver confiança
alta e sem ambiguidade; o resto aparece na lista com o motivo, sem tocar
em nenhum arquivo.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .discovery import discover_windows_saves
from .profiles import match_confidence, normalize_title

READY_CONFIDENCE = 0.85
# Utilitários da Steam que não são jogos (não têm save para sincronizar).
UTILITY_APP_IDS = {"228980", "431960", "993090"}


@dataclass
class MatchedGame:
    title: str
    steam_app_id: str
    android_package: str = ""
    android_name: str = ""
    windows_path: str = ""
    android_path: str = ""
    confidence: float = 0.0
    status: str = "sem_correspondencia"  # pronto | ambiguo | sem_save_pc |
    #                                      sem_save_celular | sem_correspondencia
    reason: str = ""
    android_files: int = 0
    windows_candidates: list = field(default_factory=list)

    @property
    def ready(self) -> bool:
        return self.status == "pronto"

    def describe(self) -> str:
        icons = {"pronto": "✓", "ambiguo": "?", "sem_save_pc": "!",
                 "sem_save_celular": "!", "sem_correspondencia": "·"}
        line = f"{icons.get(self.status, '·')} {self.title}"
        if self.android_package:
            line += f"  ↔  {self.android_name or self.android_package}"
        if self.reason:
            line += f"  — {self.reason}"
        return line


def _package_confidence(package: str, steam_title: str) -> float:
    """O nome do app pode vir abreviado, mas o package costuma trazer o
    título colado (ex.: com.empresa.nomedoJogo). Só vale como reforço."""
    title = normalize_title(steam_title).replace(" ", "")
    if len(title) < 5:
        return 0.0
    parts = [normalize_title(part).replace(" ", "")
             for part in package.split(".")]
    if title in parts:
        return 0.92
    # Contenção só vale se o pedaço cobre a maior parte do título:
    # "shadow" dentro de "Shadow of the Tomb Raider" não é o jogo.
    if any((title in part or part in title) and len(part) >= 5
           and len(part) >= 0.6 * len(title) for part in parts):
        return 0.86
    return 0.0


def _best_android_candidate(app: dict) -> dict | None:
    candidates = [c for c in app.get("save_candidates", []) if c.get("files")]
    if not candidates:
        return None
    return max(candidates, key=lambda c: c.get("confidence", 0))


def _slug(text: str) -> str:
    slug = "".join(c if c.isalnum() else "-" for c in text.lower())
    return "-".join(part for part in slug.split("-") if part) or "jogo"


def phone_only_matches(android_apps, used_packages: set,
                       pc_saves_root) -> list[MatchedGame]:
    """Jogos que só existem no celular (PC sem o jogo instalado):
    sincronizam com uma pasta do programa no PC (pc-saves/<jogo>),
    para o save ficar guardado e entrar quando o jogo for instalado.
    Recompilado costuma ser a versão de PC compilada: mesmos arquivos,
    então o save guardado é o mesmo formato do PC."""
    out = []
    for app in android_apps:
        package = app.get("package", "")
        if not package or package in used_packages:
            continue
        if not app.get("is_game"):
            continue
        candidate = _best_android_candidate(app)
        if candidate is None:
            continue
        title = app.get("name") or package
        # Mesmo sem o jogo instalado, o save do PC pode existir nas
        # pastas comuns (Documents/Saved Games/Hades): procura pelo
        # nome limpo antes de cair na pasta do programa.
        clean = title
        for label in ("(PC nativo)", "(pc nativo)", "(Port)", "(port)"):
            clean = clean.replace(label, "").strip()
        windows_path = str(pc_saves_root / _slug(title))
        reason = ("jogo do celular sem versão instalada no PC: "
                  "save sincroniza com a pasta do programa "
                  "(pc-saves), pronto para quando instalar")
        try:
            from types import SimpleNamespace
            found = discover_windows_saves(
                SimpleNamespace(name=clean, app_id=""))
            strong = [c for c in found if c.confidence >= 0.8]
            if strong:
                windows_path = strong[0].path
                reason = ("jogo não instalado no PC, mas achei o "
                          "save dele nas pastas do Windows: "
                          "sincroniza direto com ele")
        except Exception:
            pass
        out.append(MatchedGame(
            title=title, steam_app_id=f"celular-{package}",
            android_package=package, android_name=title,
            windows_path=windows_path,
            android_path=candidate.get("path", ""),
            confidence=0.9, status="pronto",
            reason=reason,
            android_files=len(candidate.get("files", []))))
    return out


def build_matches(steam_games, android_apps, steam_root=None,
                  discover=discover_windows_saves,
                  known: dict | None = None,
                  pc_saves_root=None) -> list[MatchedGame]:
    """android_apps: relatório do companion (package, name, save_candidates).
    known: {steam_app_id: {"android_package":..., "windows_path":...}} com
    decisões manuais já salvas (inclusive perfis importados da v0.3); elas
    vencem a heurística e nunca são descartadas numa nova análise."""
    matches: list[MatchedGame] = []
    used_packages: set[str] = set()
    for game in steam_games:
        if str(game.app_id) in UTILITY_APP_IDS:
            continue
        known_game = (known or {}).get(str(game.app_id), {})
        scored = []
        for app in android_apps:
            if known_game.get("android_package") and \
                    app.get("package") == known_game["android_package"]:
                scored.append((1.0, app))
                continue
            confidence = max(
                match_confidence(app.get("name", ""), game.name),
                _package_confidence(app.get("package", ""), game.name))
            if confidence >= 0.65:
                scored.append((confidence, app))
        scored.sort(key=lambda item: -item[0])
        if not scored:
            matches.append(MatchedGame(
                title=game.name, steam_app_id=game.app_id,
                reason="não achei esse jogo no celular"))
            continue
        best_confidence, best_app = scored[0]
        ambiguous = len(scored) > 1 and scored[1][0] >= best_confidence - 0.05 \
            and scored[1][1].get("package") != best_app.get("package")
        match = MatchedGame(
            title=game.name, steam_app_id=game.app_id,
            android_package=best_app.get("package", ""),
            android_name=best_app.get("name", ""),
            confidence=best_confidence)
        if ambiguous:
            match.status = "ambiguo"
            match.reason = ("dois apps no celular parecem ser esse jogo; "
                            "não vou adivinhar")
            matches.append(match)
            continue
        if best_confidence < READY_CONFIDENCE:
            match.status = "ambiguo"
            match.reason = (f"correspondência fraca ({best_confidence:.0%}); "
                            "confirme na aba Jogos associados")
            matches.append(match)
            continue
        used_packages.add(match.android_package)
        android_candidate = _best_android_candidate(best_app)
        if android_candidate is None:
            match.status = "sem_save_celular"
            state = best_app.get("data_dir_state", "")
            if state == "bloqueado":
                match.reason = ("achei o jogo no celular e a pasta dele "
                                "existe, mas o Android bloqueia a leitura "
                                "direta dela. No PC, aperte “Ligar celular "
                                "(QR uma vez ou cabo)” — depois ele "
                                "reconecta sozinho")
            elif state == "vazio":
                match.reason = ("achei o jogo no celular, mas a pasta dele "
                                "está vazia: o save fica guardado dentro "
                                "do próprio app (ou na nuvem dele)")
            else:
                match.reason = ("achei o jogo no celular, mas nenhuma pasta "
                                "de save acessível (pode estar guardada "
                                "dentro do próprio app)")
            matches.append(match)
            continue
        match.android_path = android_candidate.get("path", "")
        match.android_files = len(android_candidate.get("files", []))
        if known_game.get("windows_path"):
            match.windows_path = known_game["windows_path"]
            match.status = "pronto"
            match.reason = ("save achado no celular e pasta do PC "
                            "confirmada por você antes")
            matches.append(match)
            continue
        windows_candidates = discover(game, steam_root)
        match.windows_candidates = windows_candidates
        strong = [c for c in windows_candidates if c.confidence >= 0.8]
        # userdata/<appid> e userdata/<appid>/remote são a mesma pasta;
        # fica só a mais funda. Duas pastas fortes sem relação entre si
        # é ambiguidade: não adivinhar qual é o save.
        strong = [c for c in strong if not any(
            other is not c and other.path.lower().startswith(
                c.path.lower().rstrip("\\/") + "\\")
            or other is not c and other.path.lower().startswith(
                c.path.lower().rstrip("/") + "/")
            for other in strong)]
        if len(strong) > 1 and strong[1].confidence >= strong[0].confidence - 0.05:
            match.status = "ambiguo"
            match.reason = ("achei duas pastas de save prováveis no PC "
                            f"({strong[0].path} e {strong[1].path}); "
                            "confirme na aba Descoberta de saves")
            matches.append(match)
            continue
        if not strong:
            if pc_saves_root is not None:
                # Jogo sem pasta de save no PC ainda (não jogou ou não
                # instalado): sincroniza com a pasta do programa.
                match.windows_path = str(pc_saves_root / _slug(game.name))
                match.status = "pronto"
                match.reason = ("save achado no celular; no PC fica na "
                                "pasta do programa (pc-saves) até o jogo "
                                "criar a pasta dele")
            else:
                match.status = "sem_save_pc"
                match.reason = ("achei o save no celular, mas não a pasta "
                                "de save no PC")
            matches.append(match)
            continue
        match.windows_path = strong[0].path
        match.status = "pronto"
        match.reason = (f"save achado nos dois lados "
                        f"({match.android_files} arquivo(s) no celular)")
        matches.append(match)
    # Um app do celular não é dois jogos da Steam: fica com a
    # correspondência mais forte (Hades, não Hades II, para o mesmo
    # com.hades.port); o outro volta a "não achei".
    by_package: dict[str, list[MatchedGame]] = {}
    for m in matches:
        if m.android_package:
            by_package.setdefault(m.android_package, []).append(m)
    for package, group in by_package.items():
        if len(group) < 2:
            continue
        group.sort(key=lambda m: -m.confidence)
        for loser in group[1:]:
            if loser.confidence >= group[0].confidence - 0.01:
                loser.status = "ambiguo"
                loser.reason = ("o mesmo app do celular parece ser "
                                f"{group[0].title} e {loser.title}; "
                                "não vou adivinhar")
            else:
                loser.status = "sem_correspondencia"
                loser.reason = (f"o app do celular é do "
                                f"{group[0].title}, não deste jogo")
                loser.android_package = ""
                loser.android_name = ""
    # Prontos primeiro, depois os que têm correspondência, resto no fim.
    order = {"pronto": 0, "sem_save_pc": 1, "sem_save_celular": 1,
             "ambiguo": 2, "sem_correspondencia": 3}
    return sorted(matches, key=lambda m: (order.get(m.status, 9), m.title.lower()))
