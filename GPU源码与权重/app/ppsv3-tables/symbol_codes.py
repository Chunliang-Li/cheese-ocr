"""Read and generate local barcodes. Never follow, execute or open their contents."""
from pathlib import Path
import re

from PIL import Image, ImageOps
import zxingcpp as zx


KINDS = ("QRCode", "Code128", "Code39", "Code93", "EAN13", "EAN8", "UPCA",
         "ITF", "Codabar", "DataMatrix", "PDF417", "Aztec")
LEVELS = ("L", "M", "Q", "H")
_MATRIX = ("QRCode", "DataMatrix", "PDF417", "Aztec")
_DIGITS = {"EAN13": 13, "EAN8": 8, "UPCA": 12}


def decode(path: Path) -> list[dict]:
    """Return every valid symbol on the first frame; corners refer to EXIF-upright pixels."""
    with Image.open(path, formats=["PNG", "JPEG", "BMP", "TIFF", "WEBP", "GIF"]) as source:
        if source.width * source.height > 32_000_000:
            raise ValueError("读码图片不能超过 3200 万像素")
        image = ImageOps.exif_transpose(source)
        if "A" in image.getbands() or "transparency" in image.info:
            rgba = image.convert("RGBA")
            image = Image.new("L", rgba.size, 255)
            image.paste(rgba.convert("L"), mask=rgba.getchannel("A"))
        else:
            image = image.convert("L")

    results = []
    # Plain preserves the payload (including line breaks) rather than the display form.
    for code in zx.read_barcodes(image, text_mode=zx.TextMode.Plain):
        pos = code.position
        corners = (pos.top_left, pos.top_right, pos.bottom_right, pos.bottom_left)
        results.append({
            "text": code.text, "format": code.format.name,
            "points": [[p.x, p.y] for p in corners],
            "orientation": code.rotation, "ec_level": code.ec_level,
        })
    return results


def _validate_linear(text: str, kind: str) -> None:
    if len(text) > 80 or not text.isascii() or not text.isprintable():
        raise ValueError("一维条码限 80 个可打印 ASCII 字符；中文请用二维码")
    if kind in _DIGITS:
        digits = _DIGITS[kind]
        if not text.isdigit() or len(text) not in (digits - 1, digits):
            raise ValueError(f"{kind} 需要 {digits - 1} 或 {digits} 位数字（末位为校验位）")
    if kind == "ITF" and (not text.isdigit() or len(text) < 6 or len(text) % 2):
        raise ValueError("ITF 需要至少 6 位、偶数位数字")
    if kind == "Code39" and not re.fullmatch(r"[A-Z0-9 .$/+%-]+", text):
        raise ValueError("Code39 仅支持大写英文、数字、空格及 -.$/+%")
    if kind == "Codabar" and not re.fullmatch(r"[A-D][0-9$:/.+-]+[A-D]", text):
        raise ValueError("Codabar 首尾均需 A–D，中间为数字或 -$:/.+")


def generate(text: str, dest: Path, level="M", kind="QRCode") -> Path:
    """Write a new PNG with quiet zones. QR levels L/M/Q/H; matrix text is UTF-8."""
    if not isinstance(text, str) or not text or len(text.encode("utf-8")) > 8192:
        raise ValueError("内容不能为空或超过 8192 字节；容量还取决于码制和纠错级别")
    if not isinstance(kind, str) or not isinstance(level, str):
        raise ValueError("码制和纠错级别必须是字符串")
    name = re.sub(r"[ _-]", "", kind).lower()
    kind = next((k for k in KINDS if k.lower() == name), "QRCode" if name == "qr" else None)
    if not kind or level.upper() not in LEVELS:
        raise ValueError("不支持的码制或二维码纠错级别（L/M/Q/H）")
    opts = {}
    if kind == "QRCode":
        opts["ec_level"] = level.upper()
    if kind in _MATRIX:
        if not text.isascii():
            opts["eci"] = 26  # UTF-8, not platform-dependent byte guessing
    else:
        _validate_linear(text, kind)
    try:
        barcode = zx.create_barcode(text, getattr(zx.BarcodeFormat, kind), **opts)
        pixels = memoryview(zx.write_barcode_to_image(
            barcode, scale=6 if kind in _MATRIX else 3, add_quiet_zones=True))
    except (ValueError, RuntimeError) as exc:
        raise ValueError(f"无法生成 {kind}，请检查容量、字符或校验位") from exc
    image = Image.frombytes("L", pixels.shape[::-1], pixels.tobytes())
    # Retail formats may append a check digit. Code39 escape pairs and short
    # Codabar sequences can otherwise produce unreadable or different payloads.
    expected = barcode.text if kind in _DIGITS else text
    decoded = zx.read_barcodes(image, text_mode=zx.TextMode.Plain)
    if not any(item.text == expected for item in decoded):
        raise ValueError(f"{kind} 回读校验未通过，请调整内容或改用二维码")
    dest = Path(dest)
    with dest.open("xb") as output:
        image.save(output, format="PNG")
    return dest
