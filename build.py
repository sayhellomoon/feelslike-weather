# 打包脚本：把 index.html / style.css / app.js 内联成单文件成品
# 用法：python build.py   （每次微调源码后重新运行即可）
# 产物：dist/Qi温.html （双击即可打开，可直接分发）
import re
import pathlib

root = pathlib.Path(__file__).parent
html = (root / "index.html").read_text(encoding="utf-8")
css = (root / "style.css").read_text(encoding="utf-8")
js = (root / "app.js").read_text(encoding="utf-8")

html, n_css = re.subn(
    r'<link rel="stylesheet" href="style\.css[^"]*"\s*/>',
    lambda m: "<style>\n" + css + "\n</style>",
    html,
)
html, n_js = re.subn(
    r'<script src="app\.js[^"]*"></script>',
    lambda m: "<script>\n" + js + "\n</script>",
    html,
)
if n_css != 1 or n_js != 1:
    raise SystemExit(f"打包失败：link 替换 {n_css} 处，script 替换 {n_js} 处（应各 1 处），请检查 index.html")

out_dir = root / "dist"
out_dir.mkdir(exist_ok=True)
out = out_dir / "Qi温.html"
out.write_text(html, encoding="utf-8")
print(f"OK -> {out}（{out.stat().st_size / 1024:.1f} KB）")

# 同步到 APK 资产目录（WebView 壳加载的单文件页）
apk_asset = root / "apk" / "app" / "src" / "main" / "assets" / "index.html"
if apk_asset.parent.exists():
    apk_asset.write_text(html, encoding="utf-8")
    print(f"OK -> {apk_asset}")
