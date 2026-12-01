"""QR code generation as inline SVG (pure python, no Pillow needed)."""

import io

import qrcode
from qrcode.image.svg import SvgImage


def qr_svg(data: str, box_size: int = 8) -> str:
    img = qrcode.make(data, image_factory=SvgImage, box_size=box_size)
    buf = io.BytesIO()
    img.save(buf)
    return buf.getvalue().decode()
