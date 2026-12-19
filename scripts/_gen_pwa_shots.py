from PIL import Image, ImageDraw


def mock_shot(path, w, h, mobile):
    im = Image.new('RGB', (w, h), '#f4f6f9')
    d = ImageDraw.Draw(im)
    # top header bar
    d.rectangle([0, 0, w, int(h * 0.09)], fill='#0d6efd')
    d.text((16, int(h * 0.028)), 'LabMS - Laboratory Management', fill='white')
    # sidebar
    sw = int(w * 0.18) if mobile else int(w * 0.13)
    d.rectangle([0, int(h * 0.09), sw, h], fill='#1f2937')
    items = ['Dashboard', 'Patients', 'Tests', 'Orders', 'Results',
             'Reports', 'Settings']
    y = int(h * 0.14)
    for it in items:
        d.text((14, y), it, fill='#9ca3af')
        y += int(h * 0.055)
    # content cards
    cx = sw + 16
    cw = w - sw - 32
    titles = ["Today's Orders", 'Pending Results', 'Reports']
    for i, title in enumerate(titles):
        cy = int(h * 0.14) + i * int(h * 0.22)
        d.rectangle([cx, cy, cx + cw, cy + int(h * 0.18)],
                    fill='white', outline='#d1d5db')
        d.text((cx + 12, cy + 10), title, fill='#111827')
        ry = cy + int(h * 0.06)
        for _ in range(3):
            d.rectangle([cx + 10, ry, cx + cw - 10, ry + 8],
                        fill='#e5e7eb')
            ry += 16
    im.save(path)
    print(path, im.size)


mock_shot('static/images/screenshot-mobile.png', 540, 720, True)
mock_shot('static/images/screenshot-desktop.png', 1280, 720, False)
