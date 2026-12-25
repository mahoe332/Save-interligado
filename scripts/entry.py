import os
import sys

# No .exe sem consola não há stdout/stderr.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

from savebridge.__main__ import main

raise SystemExit(main())
