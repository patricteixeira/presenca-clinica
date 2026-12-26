"""Fotos de teste geradas em memória, sem dados de pessoas."""

import base64

import numpy as np
import simplejpeg


def jpeg_url(width: int = 16, *, comment: bytes = b"") -> str:
    """Gera uma imagem plana e permite testar a remoção de metadados."""
    pixels = np.full((16, width, 3), 255, dtype=np.uint8)
    jpeg = simplejpeg.encode_jpeg(pixels, quality=85, colorspace="RGB")
    if comment:
        marker = b"\xff\xfe" + (len(comment) + 2).to_bytes(2, "big") + comment
        jpeg = jpeg[:2] + marker + jpeg[2:]
    return "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")


PHOTO_DATA_URL = jpeg_url()
