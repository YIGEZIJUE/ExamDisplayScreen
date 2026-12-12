"""生成 assets/app.ico / app.png（开发期工具，运行需要 Pillow）。

    python tools/make_icon.py
"""

import os

from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, "assets")

BG = "#0a1628"
SCREEN = "#10203a"
BORDER = "#1e3a5f"
ACCENT = "#22c8ff"
DIM = "#9db1cc"
HOT = "#ffb648"


def build(size=256):
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = size / 256.0

    def box(x0, y0, x1, y1, radius, fill=None, outline=None, width=1):
        d.rounded_rectangle(
            [x0 * s, y0 * s, x1 * s, y1 * s],
            radius=radius * s,
            fill=fill,
            outline=outline,
            width=max(1, int(width * s)),
        )

    # 底板
    box(8, 8, 248, 248, 46, fill=BG, outline=ACCENT, width=7)
    # 屏幕
    box(42, 62, 214, 196, 14, fill=SCREEN, outline=BORDER, width=3)
    # 三行考试安排（第一行高亮 = 进行中）
    box(60, 82, 196, 106, 7, fill=HOT)
    box(60, 120, 196, 140, 6, fill=BORDER)
    box(60, 154, 196, 174, 6, fill=BORDER)
    # 第一行的“正在进行”小圆点
    d.ellipse([176 * s, 88 * s, 190 * s, 100 * s], fill=BG)
    # 时钟
    d.ellipse([150 * s, 18 * s, 214 * s, 82 * s], fill=BG, outline=ACCENT, width=max(2, int(6 * s)))
    d.line([182 * s, 32 * s, 182 * s, 50 * s], fill=ACCENT, width=max(1, int(5 * s)))
    d.line([182 * s, 50 * s, 196 * s, 56 * s], fill=ACCENT, width=max(1, int(5 * s)))
    return img


def main():
    os.makedirs(ASSETS, exist_ok=True)
    base = build(256)
    png = os.path.join(ASSETS, "app.png")
    ico = os.path.join(ASSETS, "app.ico")
    base.save(png)
    base.save(ico, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("wrote", png)
    print("wrote", ico)


if __name__ == "__main__":
    main()
