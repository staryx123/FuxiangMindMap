"""Render ten original vector landscapes into 2560 x 1440 PNG wallpapers."""
from pathlib import Path
import math
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtGui import QImage, QPainter

DEST = Path(__file__).resolve().parents[1] / "图库"
THEMES = [
    ("01_青岚远山", "#7caaa6", "#3e6666", ["#688b86", "#527b73", "#3b615c", "#294b48"], "mountain"),
    ("02_薄雾松岭", "#96a89c", "#4d7066", ["#7e9687", "#688675", "#507365", "#385a50"], "mountain"),
    ("03_静湖暮蓝", "#94acb6", "#395d70", ["#77939f", "#617f8e", "#496c7c", "#345465"], "lake"),
    ("04_薰衣草暮色", "#a09fb4", "#5b627f", ["#8b8b9f", "#767e95", "#626d85", "#4c5772"], "mountain"),
    ("05_鼠尾草沙丘", "#acb09b", "#737d69", ["#969d84", "#858f75", "#728264", "#586d53"], "dune"),
    ("06_海盐潮汐", "#95b5b6", "#396c78", ["#7b9fa3", "#628c96", "#4b7b86", "#356575"], "sea"),
    ("07_雨后茶山", "#9fae95", "#526e59", ["#899c78", "#748d68", "#5c7954", "#43643f"], "dune"),
    ("08_蓝紫丘陵", "#9ca7bd", "#536285", ["#8595af", "#7385a4", "#627394", "#4e5d80"], "dune"),
    ("09_月下碧湾", "#7e9eaa", "#304f65", ["#698a96", "#567780", "#40636b", "#305158"], "lake"),
    ("10_暖灰天际", "#b0a999", "#786e69", ["#9d9484", "#8c8777", "#787866", "#5e6858"], "mountain"),
]


def landscape(index, top, bottom, colors, kind):
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="2560" height="1440" viewBox="0 0 1600 900"><defs><linearGradient id="sky" x2="0" y2="1"><stop stop-color="{top}"/><stop offset="1" stop-color="{bottom}"/></linearGradient><radialGradient id="light"><stop stop-color="#e6eadc" stop-opacity=".18"/><stop offset="1" stop-color="#e6eadc" stop-opacity="0"/></radialGradient></defs><rect width="1600" height="900" fill="url(#sky)"/><ellipse cx="{350 + index * 71}" cy="190" rx="680" ry="410" fill="url(#light)"/>']
    for layer, color in enumerate(colors):
        baseline = 415 + layer * 102
        amplitude = (62 if kind == "mountain" else 40) + layer * 10
        points = []
        for n in range(17):
            x = n * 100
            y = baseline + amplitude * math.sin(n * .48 + index * .7 + layer) + amplitude * .28 * math.sin(n * 1.1 + layer * 2)
            points.append((x, y))
        path = f'M -50 950 L -50 {points[0][1]:.1f}'
        for n, (x, y) in enumerate(points):
            prev = points[max(n - 1, 0)]
            path += f' C {prev[0]+35:.1f} {prev[1]:.1f} {x-35:.1f} {y:.1f} {x:.1f} {y:.1f}'
        path += ' L 1650 950 Z'
        parts.append(f'<path d="{path}" fill="{color}"/>')
    if kind in ("lake", "sea"):
        parts.append(f'<path d="M 0 655 Q 800 623 1600 655 L 1600 900 L 0 900Z" fill="{bottom}"/>')
        for n in range(13):
            y = 668 + n * 19
            x = 100 + (n * 197 + index * 89) % 600
            parts.append(f'<path d="M {x} {y} Q {x+270} {y-5} {x+670} {y+1}" fill="none" stroke="{top}" stroke-opacity=".17" stroke-width="{1+n*.09}"/>')
    parts.append('</svg>')
    return ''.join(parts).encode()


if __name__ == "__main__":
    app = QApplication([])
    DEST.mkdir(exist_ok=True)
    for i, (name, top, bottom, colors, kind) in enumerate(THEMES):
        target = DEST / f"{name}.png"
        if target.exists():
            raise FileExistsError(f"Refusing to overwrite {target}")
        renderer = QSvgRenderer(landscape(i, top, bottom, colors, kind))
        assert renderer.isValid(), name
        image = QImage(2560, 1440, QImage.Format_RGB32)
        image.fill(0)
        painter = QPainter(image)
        renderer.render(painter)
        painter.end()
        assert image.save(str(target)), name
        print(f"{name}.png  2560x1440  {target.stat().st_size // 1024} KB")
