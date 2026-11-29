import os
from pathlib import Path

APP_DATA = Path(os.environ["LOCALAPPDATA"]) / "TickLab"
UI_DIST = Path(__file__).resolve().parents[1] / "ui" / "dist"
