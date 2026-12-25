"""Deteta se o jogo está aberto no Windows."""
from __future__ import annotations

import os
import sys


def game_running(appid: str, game_dir: str) -> bool:
    if sys.platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"Software\Valve\Steam\Apps\{int(appid)}") as key:
                if winreg.QueryValueEx(key, "Running")[0]:
                    return True
        except (OSError, ValueError):
            pass
    if not game_dir:
        return False
    import psutil

    prefix = os.path.normcase(os.path.normpath(game_dir)) + os.sep
    for process in psutil.process_iter(["exe"]):
        exe = process.info.get("exe")
        if exe and os.path.normcase(exe).startswith(prefix):
            return True
    return False
