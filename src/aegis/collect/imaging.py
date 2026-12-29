"""Recorte de evidencia visual.

Recortar a regiao do elemento na captura de pagina e o que permite ao modelo
multimodal ver *aquele* elemento - e nao a pagina inteira. E a diferenca entre
"o modelo viu uma imagem" e "o modelo viu a evidencia do achado".
"""

from __future__ import annotations

import io
from pathlib import Path

from aegis.logging import get_logger

log = get_logger(__name__)

MIN_CROP_SIZE = 24
MAX_CROP_SIZE = 1600


def crop_region(
    image_path: str | Path,
    box: list[float] | None,
    *,
    padding: int = 12,
) -> bytes | None:
    """Recorta a regiao ``box`` da imagem e devolve PNG em bytes.

    ``box`` e ``[x, y, width, height]`` em pixels do documento. Devolve ``None``
    quando nao e possivel recortar (imagem ausente, regiao invalida, Pillow
    ausente).
    """
    if not box or len(box) != 4:
        return None
    path = Path(image_path)
    if not path.exists():
        return None

    try:
        from PIL import Image
    except ImportError:  # pragma: no cover - Pillow e dependencia de projeto
        log.warning("imaging.pillow_missing")
        return None

    try:
        with Image.open(path) as image:
            x, y, width, height = (float(value) for value in box)
            left = max(0, int(x) - padding)
            top = max(0, int(y) - padding)
            right = min(image.width, int(x + width) + padding)
            bottom = min(image.height, int(y + height) + padding)
            if right - left < MIN_CROP_SIZE or bottom - top < MIN_CROP_SIZE:
                return None
            if right - left > MAX_CROP_SIZE:
                right = left + MAX_CROP_SIZE
            if bottom - top > MAX_CROP_SIZE:
                bottom = top + MAX_CROP_SIZE
            cropped = image.crop((left, top, right, bottom)).convert("RGB")
            buffer = io.BytesIO()
            cropped.save(buffer, format="PNG", optimize=True)
            return buffer.getvalue()
    except Exception as exc:  # pragma: no cover - imagem corrompida
        log.warning("imaging.crop_failed", error=str(exc))
        return None


def read_image_bytes(image_path: str | Path) -> bytes | None:
    """Le os bytes de uma imagem em disco."""
    path = Path(image_path)
    if not path.exists():
        return None
    try:
        return path.read_bytes()
    except OSError:  # pragma: no cover
        return None
