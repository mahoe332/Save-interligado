"""Ponto de entrada: sem argumentos abre a interface; com subcomando, CLI."""
import sys

CLI_COMMANDS = {"scan", "discover", "profile", "analyze", "sync", "serve",
                "--help", "-h", "--version"}


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] in CLI_COMMANDS:
        from .cli import main as cli_main

        return cli_main(sys.argv[1:])
    from .gui import run_gui

    return run_gui()


if __name__ == "__main__":
    raise SystemExit(main())
