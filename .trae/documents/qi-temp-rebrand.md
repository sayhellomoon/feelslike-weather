# Qi温 品牌改名 + 图标改版方案

## Context

用户决定将 APP 从「体感温度计算器」更名为 **Qi温**，同时在图标云朵中央加入 **Qi** 字样：
- **Q**：正常大小的字母
- **i**：比 Q 矮一截，下半部分竖直 stem 做成**温度计**造型（细管 + 底部圆球，填充暖色水银渐变）

## 一、SVG 图标改动

### 1. 主版 `dist/iconset/source/app-icon-master.svg`

在云朵主体上方（clip-path 内）新增 Qi 元素：

**"Q" 字母**
- 用 `<text>` 元素，font-family Arial Bold，font-size 130，font-weight 800
- 位置：x=430, y=610（text-anchor middle），居中于云朵左半部
- 填色：`#3A7A75`（深青绿，与底板冷区呼应、在奶油白云上有足够对比）

**"i" 温度计**（三段式组合）
- **点（dot）**：circle cx=548, cy=505, r=13, fill=`url(#mercury)`
- **管（tube）**：rounded rect x=540, y=520, width=16, height=58, rx=8, fill=`url(#mercury)`
- **球（bulb）**：circle cx=548, cy=588, r=25, fill=`url(#mercury)`

**水银渐变** `mercury`（linearGradient，垂直 0→1）
- 顶部 `#F5A04D`（暖橙，offset 0）
- 底部 `#E8552D`（朱红，offset 1）

所有 Qi 元素放在 `<g clip-path="url(#cloudClip)">` 内，确保不溢出云朵轮廓。

### 2. 字形版 `dist/iconset/source/app-icon-glyph.svg`

小尺寸（16–64px）"Q"会糊成一团，仅保留**温度计 i** 简化版：
- tube: rect x=505, y=510, width=14, height=50, rx=7, fill=`#E8552D`
- bulb: circle cx=512, cy=568, r=20, fill=`#E8552D`
- dot: circle cx=512, cy=495, r=10, fill=`#E8552D`

放在 `clip-path="url(#cloudBoldClip)"` 内。

### 3. 重新生成全格式

运行 `python build_icons.py` 自动导出 8 尺寸 PNG / ICO / Android mipmap / favicon 注入。

## 二、APP 名称替换

| 文件 | 旧值 | 新值 |
|---|---|---|
| `index.html` title + h1 | 体感温度计算器 | Qi温 |
| `index.html` about 面板图标 data URI | glyph SVG | 更新后 glyph SVG |
| `apk/app/src/main/AndroidManifest.xml` label | 体感温度计算器 | Qi温 |
| `build.py` 输出文件名 | 体感温度计算器.html | Qi温.html |
| `build_icons.py` title 替换字符串 | 体感温度计算器 | Qi温 |
| `dist/安装说明.txt` | 体感温度计算器 | Qi温 |
| `dist/iconset/图标使用规范.md` | 体感温度计算器 | Qi温 |

> app.js 中的 "体感温度" 描述性文字（公式说明、仪表盘标题等）保留不变——是功能术语而非品牌名。

## 三、缓存版本号

index.html `style.css?v=22` / `app.js?v=22` → `?v=23`

## 四、验证

1. `python build_icons.py` 生成新图标
2. `python -m http.server 8765` 预览
3. 浏览器实测：标题显示「Qi温」、关于面板图标含温度计、favicon 更新
4. 控制台无报错
5. 按需重新生成 PDF 规范文档
