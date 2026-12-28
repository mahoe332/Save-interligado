"""Abre o SaveBridge: python run.py"""
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from savebridge.gui import main
except Exception:
    Path(__file__).with_name("erro-abertura.log").write_text(
        traceback.format_exc(), encoding="utf-8")
    raise

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        Path(__file__).with_name("erro-abertura.log").write_text(
            traceback.format_exc(), encoding="utf-8")
        raise
