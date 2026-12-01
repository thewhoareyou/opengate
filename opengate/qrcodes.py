"""QR code generation as inline SVG (pure python, no Pillow needed)."""

import io

import qrcode
from qrcode.image.svg import SvgPathImage


def qr_svg(data: str, box_size: int = 8) -> str:
    # The rect-based SvgImage emits namespaced <svg:rect> elements in mm units with
    # no viewBox — browsers render that as blank when inlined in HTML. The path
    # variant is a single plain <path> with a viewBox, so it scales to any CSS size.
    img = qrcode.make(data, image_factory=SvgPathImage, box_size=box_size)
    buf = io.BytesIO()
    img.save(buf)
    svg = buf.getvalue().decode()
    return svg[svg.index("<svg"):]
