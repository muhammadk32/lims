"""Generate PWA icons from the lab's current logo.

Prefers the uploaded branding logo (static/uploads/branding/logo_*.jpg|png)
so icons always match what the lab configured in Settings. Falls back to
static/images/logo.png.

Run with any Python that has Pillow installed:
    python scripts/generate_pwa_icons.py
"""
import glob
import os
from PIL import Image

BASE = os.path.join(os.path.dirname(__file__), '..', 'static')
OUT_DIR = os.path.join(BASE, 'images')
BRANDING_DIR = os.path.join(BASE, 'uploads', 'branding')


def find_source_logo():
    candidates = [
        p for p in glob.glob(os.path.join(BRANDING_DIR, 'logo_*.*'))
        if not p.endswith('.gitkeep')
    ]
    if candidates:
        # Newest upload wins
        return max(candidates, key=os.path.getmtime)
    return os.path.join(OUT_DIR, 'logo.png')


# White background keeps the logo readable inside any mask shape.
BG = (255, 255, 255, 255)


def make_icon(logo, size, logo_frac, filename):
    canvas = Image.new('RGBA', (size, size), BG)

    target_w = int(size * logo_frac)
    target_h = max(1, int(target_w * logo.height / logo.width))
    if target_h > int(size * 0.9):
        target_h = int(size * 0.9)
        target_w = max(1, int(target_h * logo.width / logo.height))

    lg = logo.resize((target_w, target_h), Image.LANCZOS)
    x = (size - target_w) // 2
    y = (size - target_h) // 2
    canvas.alpha_composite(lg, (x, y))
    canvas.convert('RGB').save(os.path.join(OUT_DIR, filename), optimize=True)
    print(f'wrote {filename} ({size}x{size})')


if __name__ == '__main__':
    source = find_source_logo()
    print(f'using logo: {source}')
    logo = Image.open(source).convert('RGBA')

    make_icon(logo, 192, 0.78, 'icon-192.png')
    make_icon(logo, 512, 0.78, 'icon-512.png')
    # Maskable: keep content inside the ~60% safe zone
    make_icon(logo, 512, 0.50, 'icon-maskable-512.png')
    # Apple touch icon (iOS ignores transparency, needs opaque 180x180)
    make_icon(logo, 180, 0.80, 'apple-touch-icon.png')
