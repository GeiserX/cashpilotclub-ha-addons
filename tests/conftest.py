import sys
from pathlib import Path

LIB = Path(__file__).resolve().parent.parent / "cashpilotclub" / "rootfs" / "usr" / "local" / "lib" / "cashpilotclub"
sys.path.insert(0, str(LIB))
