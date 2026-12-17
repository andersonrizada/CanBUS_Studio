# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Gera app.ico multi-resolução e assets da UI a partir de Logos/Canbusstudio_logo.png.

Uso: .venv\\Scripts\\python scripts\\generate_icons.py
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
LOGO = ROOT / "Logos" / "Canbusstudio_logo.png"
RES = ROOT / "src" / "canbus_studio" / "resources"
ICO_SIZES = [(16, 16), (20, 20), (24, 24), (32, 32), (40, 40), (48, 48), (64, 64), (128, 128), (256, 256)]


def symbol_crop(img: Image.Image) -> Image.Image:
    """Recorta o símbolo (parte superior do logo, sem o texto)."""
    w, h = img.size
    top = img.crop((0, 0, w, int(h * 0.71)))
    bbox = top.getchannel("A").point(lambda a: 255 if a > 24 else 0).getbbox()
    sym = top.crop(bbox)
    side = max(sym.size)
    square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    square.paste(sym, ((side - sym.width) // 2, (side - sym.height) // 2))
    return square


def tile(symbol: Image.Image, size: int, bg=(255, 255, 255, 255), radius_ratio=0.22, pad_ratio=0.12) -> Image.Image:
    scale = 4
    big = size * scale
    canvas = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    ImageDraw.Draw(canvas).rounded_rectangle((0, 0, big - 1, big - 1), radius=int(big * radius_ratio), fill=bg)
    inner = int(big * (1 - 2 * pad_ratio))
    sym = symbol.resize((inner, inner), Image.LANCZOS)
    canvas.alpha_composite(sym, ((big - inner) // 2, (big - inner) // 2))
    return canvas.resize((size, size), Image.LANCZOS)


def main() -> None:
    logo = Image.open(LOGO).convert("RGBA")
    (RES / "icons").mkdir(parents=True, exist_ok=True)
    (RES / "images").mkdir(parents=True, exist_ok=True)
    sym = symbol_crop(logo)

    icon = tile(sym, 256)
    icon.save(RES / "icons" / "app.ico", sizes=ICO_SIZES)
    icon.save(RES / "icons" / "app_256.png")
    tile(sym, 64).save(RES / "icons" / "app_64.png")

    sym.resize((256, 256), Image.LANCZOS).save(RES / "images" / "logo_symbol.png")
    full = logo.copy()
    full.thumbnail((640, 640), Image.LANCZOS)
    full.save(RES / "images" / "logo_full.png")

    # Splash: logo completo em cartão claro com borda azul
    w, h = 560, 400
    splash = Image.new("RGBA", (w, h), (244, 247, 250, 255))
    d = ImageDraw.Draw(splash)
    d.rectangle((0, h - 6, w, h), fill=(46, 111, 242, 255))
    lg = logo.copy()
    lg.thumbnail((340, 340), Image.LANCZOS)
    splash.alpha_composite(lg, ((w - lg.width) // 2, 10))
    splash.convert("RGB").save(RES / "images" / "splash.png")
    print("Ícones e imagens gerados em", RES)


if __name__ == "__main__":
    main()
