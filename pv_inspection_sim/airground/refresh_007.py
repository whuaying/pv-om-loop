"""Refresh the two renderer functions in a packaged 007 without rerunning flights."""
from pathlib import Path
import subprocess

from .console import _HTML, _inspection_detail


def refresh():
    root = Path(__file__).resolve().parents[2]
    target = root / "deliverables/007_kubuqi_real_station_layout/m3_real_station_console_3d_dual.html"
    text = target.read_text(encoding="utf-8")
    for start, end in (("function interp(", "function rebuildDynamic3DFleet("),
                       ("function renderOrbitView(", "function spectrumForCard(")):
        i = text.index(start)
        j = text.index(end, i)
        engine = _HTML[_HTML.index(start):_HTML.index(end, _HTML.index(start))]
        text = text[:i] + engine.replace("__INSPECTION_DETAIL__", _inspection_detail()) + text[j:]
    target.write_text(text, encoding="utf-8", newline="\n")
    subprocess.run(["node", "command/build.cjs"], cwd=root, check=True)


if __name__ == "__main__":
    refresh()
