"""Gera os tamanhos do ícone hicolor a partir de ``icon.png``."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

SIZES = (128, 256, 512)


def main(argv: list[str]) -> int:
    source = Path(argv[1])
    icons_root = Path(argv[2])
    image = QImage(str(source))
    if image.isNull():
        print(f"erro: não foi possível ler {source}", file=sys.stderr)
        return 1
    for size in SIZES:
        target_dir = icons_root / f"{size}x{size}" / "apps"
        target_dir.mkdir(parents=True, exist_ok=True)
        scaled = image.scaled(
            size,
            size,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        target = target_dir / "git-graph-visualizer.png"
        if not scaled.save(str(target), "PNG"):
            print(f"erro: não foi possível gravar {target}", file=sys.stderr)
            return 1
        print(f"ícone: {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
