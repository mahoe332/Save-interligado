"""Ponto de entrada: sem argumentos abre a interface; com subcomandos funciona na linha de comandos."""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from savebridge import __version__
from savebridge.discovery import discover
from savebridge.steam.library import export_library, scan_steam, steam_accounts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="savebridge", description=f"SaveBridge {__version__}")
    sub = parser.add_subparsers(dest="command")
    for name, help_text, default in (("scan", "listar jogos Steam", "savebridge-steam-library.json"),
                                     ("discover", "procurar possíveis saves (só leitura)",
                                      "savebridge-scan-results.json")):
        cmd = sub.add_parser(name, help=help_text)
        cmd.add_argument("--out", default=default)
        cmd.add_argument("--steam", type=Path, help="pasta da Steam, se não for detetada")
    compare = sub.add_parser("compare", help="comparar duas amostras de save")
    compare.add_argument("a", type=Path)
    compare.add_argument("b", type=Path)
    selftest = sub.add_parser("selftest", help="verificar o executável")
    selftest.add_argument("--out", default="")
    args = parser.parse_args(argv)

    if args.command is None:
        from savebridge.gui.main_window import run
        return run()
    if args.command == "selftest":
        from savebridge.selftest import run
        return run(args.out)
    if args.command == "compare":
        from savebridge.analysis import compare as compare_files
        print(json.dumps(compare_files(args.a, args.b), ensure_ascii=False, indent=2))
        return 0

    scan = scan_steam([args.steam] if args.steam else None)
    if not scan.roots:
        print("Não encontrei a Steam. Indique a pasta com --steam.", file=sys.stderr)
        return 2
    if args.command == "scan":
        json_path, csv_path = export_library(scan, Path(args.out))
        print(f"{len(scan.games)} jogo(s). Exportado para {json_path} e {csv_path}")
    else:
        found = discover(scan.games, steam_accounts(scan.roots))
        Path(args.out).write_text(json.dumps(
            {k: [asdict(c) for c in v] for k, v in found.items() if v}, ensure_ascii=False, indent=2),
            encoding="utf-8")
        print(f"{sum(map(len, found.values()))} pasta(s) candidata(s), nenhuma confirmada. Relatório: {args.out}")
    for error in scan.errors:
        print("Aviso:", error, file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
