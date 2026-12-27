"""Linha de comando do SaveBridge (o núcleo não depende da interface gráfica)."""
from __future__ import annotations

import argparse
import json
import sys
import threading
from pathlib import Path

from . import __version__
from .adapters import analyze_sample, compare_samples
from .db import Database, backup_base_dir, default_data_dir
from .discovery import discover_windows_saves
from .lan import DEFAULT_PORT, SaveBridgeServer
from .profiles import GameProfile
from .steam import games_to_csv, games_to_json, scan_steam
from .sync import execute_sync


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="savebridge", description=__doc__)
    parser.add_argument("--version", action="version", version=f"SaveBridge {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("scan", help="detectar Steam e listar jogos instalados")
    p.add_argument("--steam-path", default=None)
    p.add_argument("--export", choices=("json", "csv"), default=None)
    p.add_argument("--out", default=None)

    p = sub.add_parser("discover", help="procurar pastas de save candidatas de um jogo")
    p.add_argument("app_id")
    p.add_argument("--steam-path", default=None)

    p = sub.add_parser("profile", help="validar/mostrar um perfil JSON")
    p.add_argument("path")

    p = sub.add_parser("analyze", help="analisar amostra(s) de save (local)")
    p.add_argument("files", nargs="+")

    p = sub.add_parser("sync", help="sincronizar duas pastas (Android espelho ↔ Windows)")
    p.add_argument("android_dir")
    p.add_argument("windows_dir")
    p.add_argument("--direction", default="bidirectional",
                   choices=("bidirectional", "android_to_windows", "windows_to_android"))
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--resolve", choices=("android", "windows"), default=None,
                   help="qual lado vence em caso de conflito")

    p = sub.add_parser("serve", help="servidor LAN para o companion Android")
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--mirror", default=None, help="pasta espelho do Android")

    args = parser.parse_args(argv)

    if args.command == "scan":
        install = scan_steam(args.steam_path)
        for error in install.errors:
            print(f"aviso: {error}", file=sys.stderr)
        if not install.root:
            return 1
        print(f"Steam: {install.root}")
        print(f"Bibliotecas: {len(install.libraries)} | Jogos instalados: {len(install.games)}")
        for game in install.games:
            print(f"  {game.app_id:>8}  {game.name}  ({game.install_dir})")
        if args.export:
            content = games_to_json(install.games) if args.export == "json" \
                else games_to_csv(install.games)
            if args.out:
                Path(args.out).write_text(content, encoding="utf-8")
                print(f"exportado para {args.out}")
            else:
                print(content)
        Database().upsert_games(install.games)
        return 0

    if args.command == "discover":
        install = scan_steam(args.steam_path)
        game = next((g for g in install.games if g.app_id == args.app_id), None)
        if game is None:
            print(f"App ID {args.app_id} não está instalado.", file=sys.stderr)
            return 1
        candidates = discover_windows_saves(game, install.root)
        if not candidates:
            print("Nenhuma pasta candidata encontrada — configure manualmente no perfil.")
        for cand in candidates:
            print(f"[{cand.confidence:.0%}] {cand.path}\n      {cand.reason}")
        return 0

    if args.command == "profile":
        profile = GameProfile.load(args.path)
        errors = profile.validate()
        print(json.dumps(profile.to_json_dict(), ensure_ascii=False, indent=2))
        print(f"estado: {profile.status}")
        for error in errors:
            print(f"erro: {error}", file=sys.stderr)
        return 1 if errors else 0

    if args.command == "analyze":
        for path in args.files:
            print(analyze_sample(path).describe())
            print()
        if len(args.files) == 2:
            print("Comparação:")
            for line in compare_samples(args.files[0], args.files[1]):
                print(f"  {line}")
        return 0

    if args.command == "sync":
        backup_base = backup_base_dir()
        result = execute_sync(args.android_dir, args.windows_dir, backup_base,
                              direction=args.direction, dry_run=args.dry_run,
                              resolve_conflicts=args.resolve)
        for line in result.plan.describe():
            print(line)
        if result.dry_run:
            print("(simulação — nada foi alterado)")
            return 0
        for backup in result.backups:
            print(f"backup: {backup}")
        for applied in result.applied:
            print(f"aplicado: {applied}")
        for error in result.errors:
            print(f"erro: {error}", file=sys.stderr)
        return 1 if result.errors else 0

    if args.command == "serve":
        mirror = args.mirror or str(default_data_dir() / "android-mirror")
        server = SaveBridgeServer(Database(), mirror, port=args.port)
        port = server.start()
        code = server.pairing.new_code()
        print(f"SaveBridge ouvindo na porta {port} (pasta espelho: {mirror})")
        print(f"Código de pareamento (5 min, uso único): {code}")
        print("Ctrl+C para parar.")
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            server.stop()
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
