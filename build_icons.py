# 图标构建管线：SVG 源文件 -> 全尺寸 PNG / ICO / Android 图标 / favicon
# 用法：python build_icons.py
# 依赖：Edge(无头渲染 SVG) + Pillow(pip install pillow)
import os
import subprocess
import urllib.parse
from PIL import Image

ROOT = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(ROOT, "dist", "iconset", "source")
OUT = os.path.join(ROOT, "dist", "iconset")
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
MASTER_SVG = os.path.join(SRC, "app-icon-master.svg")
GLYPH_SVG = os.path.join(SRC, "app-icon-glyph.svg")

PNG_SIZES = [16, 32, 48, 64, 128, 256, 512, 1024]  # 8 种标准尺寸
GLYPH_BELOW = 64          # <64 用加粗字形版（像素对齐、小尺寸可读）
ICO_SIZES = [16, 32, 48, 64, 128, 256]
DPI_PX = {"mdpi": 48, "hdpi": 72, "xhdpi": 96, "xxhdpi": 144, "xxxhdpi": 192}


def render_via_edge(svg_path, out_png, render_px=2048):
    """无头 Edge 超采样渲染 SVG（透明背景），返回 PIL.Image"""
    svg = open(svg_path, encoding="utf-8").read()
    html = (
        "<!doctype html><meta charset='utf-8'>"
        "<style>html,body{margin:0;padding:0;background:transparent}"
        f"svg{{display:block;width:{render_px // 2}px;height:{render_px // 2}px}}</style>"
        + svg
    )
    html_path = out_png + ".html"
    open(html_path, "w", encoding="utf-8").write(html)
    profile = out_png + ".edgeprofile"
    cmd = [
        EDGE, "--headless=new", "--disable-gpu", "--hide-scrollbars",
        "--default-background-color=00000000",
        f"--screenshot={out_png}",
        f"--window-size={render_px // 2},{render_px // 2}",
        "--force-device-scale-factor=2",
        f"--user-data-dir={profile}",
        "file:///" + urllib.parse.quote(html_path.replace("\\", "/")),
    ]
    subprocess.run(cmd, check=True, capture_output=True, timeout=120)
    img = Image.open(out_png).convert("RGBA")
    if img.size != (render_px, render_px):
        # 个别 Edge 版本不跟随 scale-factor，则对返回图做一次高质量放大
        img = img.resize((render_px, render_px), Image.LANCZOS)
    return img


def save_png(img, px, path):
    img.resize((px, px), Image.LANCZOS).save(path, format="PNG", optimize=True)


def main():
    for sub in ("png", "ico", "favicon", "android", "tmp"):
        os.makedirs(os.path.join(OUT, sub), exist_ok=True)
    tmp = os.path.join(OUT, "tmp")

    print("[1/5] Edge 超采样渲染主版/字形版 ...")
    master = render_via_edge(MASTER_SVG, os.path.join(tmp, "master.png"))
    glyph = render_via_edge(GLYPH_SVG, os.path.join(tmp, "glyph.png"))

    print("[2/5] 导出 8 种尺寸 PNG（小尺寸走字形版）...")
    for px in PNG_SIZES:
        src = glyph if px < GLYPH_BELOW else master
        save_png(src, px, os.path.join(OUT, "png", f"icon-{px}.png"))

    print("[3/5] 生成多尺寸 ICO（小尺寸字形 + 大尺寸主版）...")
    import struct
    import io as _io
    ico_path = os.path.join(OUT, "ico", "icon.ico")
    entries, blobs = [], []
    for px in ICO_SIZES:
        src = glyph if px < GLYPH_BELOW else master
        frame = src.resize((px, px), Image.LANCZOS)
        buf = _io.BytesIO()
        frame.save(buf, format="PNG", optimize=True)  # PNG-in-ICO（Windows Vista+）
        blobs.append(buf.getvalue())
        wh = 0 if px >= 256 else px
        entries.append(struct.pack("<BBBBHHII", wh, wh, 0, 0, 1, 32, len(blobs[-1]), 0))
    header = struct.pack("<HHH", 0, 1, len(ICO_SIZES))
    offset = 6 + 16 * len(ICO_SIZES)
    for i, (e, b) in enumerate(zip(entries, blobs)):
        entries[i] = e[:12] + struct.pack("<I", offset)
        offset += len(b)
    with open(ico_path, "wb") as f:
        f.write(header + b"".join(entries) + b"".join(blobs))
    ico_check = Image.open(ico_path)
    print("       ICO entries:", sorted(ico_check.ico.sizes()))

    print("[4/5] favicon / apple-touch-icon ...")
    save_png(glyph, 32, os.path.join(OUT, "favicon", "favicon-32.png"))
    save_png(glyph, 16, os.path.join(OUT, "favicon", "favicon-16.png"))
    # apple-touch-icon 不允许透明：四角用中性底色铺满（iOS 会再裁圆角）
    apple = master.resize((180, 180), Image.LANCZOS)
    flat = Image.new("RGBA", (180, 180), (233, 188, 158, 255))
    flat.alpha_composite(apple)
    flat.convert("RGB").save(
        os.path.join(OUT, "favicon", "apple-touch-icon-180.png"),
        format="PNG", optimize=True)

    print("[5/5] Android 旧版启动器位图（mipmap 五密度，API24/25 兜底）...")
    for dpi, px in DPI_PX.items():
        d = os.path.join(OUT, "android", f"mipmap-{dpi}")
        os.makedirs(d, exist_ok=True)
        save_png(master, px, os.path.join(d, "ic_launcher.png"))
        save_png(master, px, os.path.join(d, "ic_launcher_round.png"))

    print("DONE ->", OUT)

    # 6) 网页 favicon：字形版 SVG 以 data URI 内联进 index.html（单文件构建也带图标）
    print("[6/6] 注入内联 SVG favicon 到 index.html ...")
    svg = open(GLYPH_SVG, encoding="utf-8").read()
    # 去掉注释与换行，再 URL 编码
    import re
    svg = re.sub(r"<!--.*?-->", "", svg, flags=re.S)
    svg = re.sub(r"\s+", " ", svg).replace("> <", "><").strip()
    data_uri = "data:image/svg+xml," + urllib.parse.quote(svg, safe="")
    link = f'<link rel="icon" type="image/svg+xml" href="{data_uri}" />'
    html_path = os.path.join(ROOT, "index.html")
    html = open(html_path, encoding="utf-8").read()
    html = re.sub(r'\s*<link rel="icon"[^>]*>', "", html)
    html = html.replace("<title>Qi温</title>",
                        "<title>Qi温</title>\n  " + link)
    open(html_path, "w", encoding="utf-8").write(html)
    print("FAVICON_INJECTED", len(data_uri), "bytes")


if __name__ == "__main__":
    main()
