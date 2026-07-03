# Bitmap Font Converter

[English](README.md) · 简体中文

检查并补全 **Paradox / 钢铁雄心 4（Hearts of Iron IV）的点阵字体图集**。纯 Python（Pillow + fontTools），无 GUI，以单文件模块 `fontbaker.py` 发布。

Paradox 游戏用**预先烘焙的点阵图集**渲染文字：一个 BMFont `.fnt` 描述文件，加一张或多张 `.dds` 材质页，在 `interface/*.gfx` 里注册。**没有烘进去的字形会显示成豆腐（□），且无法在运行时生成**。当本地化引入了某个字体没烘过的字符，那个字符就会在**该字体所在的界面**里坏掉。

本工具用你指定的 TrueType 字体渲染缺失字形，打包成一张新图集页（`<face>_fbpatch`），写出配套的 `.fnt` + `.dds`，并（可选）把这张页接进该字体的 `fontfiles` 列表。**覆盖范围刻意做到最小**：只补本次本地化真正用到、且该字体缺失的字符——**绝不塞入全部汉字**（点阵图集根本装不下，这也正是这类引擎采用点阵字体的原因）。

它是一条可复用的 *渲染 → 检查 → 补字 → 再验证* 链路：日后再引入新字符时，重跑扫描与补丁即可，不必手工逐字修图。

## 环境要求

- Python 3.8+
- `pip install -r requirements.txt`（Pillow + fontTools）
- 一个作字形来源的 TrueType 字体。**为无缝补字，请用图集当初烘焙所用的同一字体**（钢铁雄心 4 简体中文图集用的是思源黑体 Noto Sans SC——`NotoSansSC-VF.ttf`）。本工具不打包任何字体。

## 命令行

```bash
# 1) 某字体没烘进去的、但需要的字有哪些？
python fontbaker.py gap \
    --fonts-dir  ".../mod/gfx/fonts" \
    --face       hoi_mapfont4 \
    --corpus-file 地图会显示的字.txt

# 2) 把缺字渲染进一张新页（可顺带接进 .gfx）
python fontbaker.py patch \
    --ref-fnt      ".../gfx/fonts/chinese/hoi_mapfont4_4of11EX.fnt" \
    --template-dds ".../gfx/fonts/hoi_mapfont4.dds" \
    --source-ttf   "C:/Windows/Fonts/NotoSansSC-VF.ttf" \
    --chars-file   gap.txt \
    --out          ".../gfx/fonts/chinese" \
    --gfx          ".../interface/core_chinese.gfx" \
    --gfx-font     tahoma_60 \
    --inspect      patch_preview.png

# 3) 预览某字体的任意字符（深底对照图）
python fontbaker.py inspect --source-ttf NotoSansSC-VF.ttf --chars "..." --out sheet.png
```

## 四步流程（按界面/字体逐一处理）

1. **缺字扫描** — 对某个在 `.gfx` 里绑定到你语言的字体，算出 `{该界面会显示的字} − {该字体各页已烘的字}`。对地图字体来说，“会显示的字” = 国名 / 州名 / 战略区名 / 胜利点名等文件里的字；只用该界面**实际会显示**的语料，把覆盖压到最小。
2. **补字** — `patch` 用来源 TTF 渲染缺字，打包成一张新的 `<face>_fbpatch` 页，写出 `.fnt` + `.dds`。
3. **接线** — 把新页追加进该字体的 `fontfiles { }` 块。`gfx_append_page` 辅助函数（以及 `--gfx/--gfx-font`）会在**保留原文件换行符**的前提下完成——Paradox 的 `.gfx` 通常是 CRLF，换行不匹配会静默失效。
4. **再验证** — 离线：重跑 `gap`（应为 0）+ 看对照图；游戏内：进游戏看该界面。工具无法启动游戏，最终的“对不对”由你判断。

## 格式参考

### `.dds`
未压缩 **BGRA**（A8R8G8B8）：`dwFourCC = 0`，`RGBBitCount = 32`，掩码 `R=0x00FF0000 G=0x0000FF00 B=0x000000FF A=0xFF000000`，含 **4 级 mipmap**（`write_dds` 用降采样重新生成）。字形是**白色 RGB + alpha 覆盖度**，好让引擎通过 `.gfx` 的 `color` / `textcolors` 上色。

### `.fnt`（BMFont 文本）
`info … size padding=t,r,b,l spacing=h,v` · `common lineHeight base scaleW scaleH pages` · `page id=0 file="…dds"` · `char id=<码位> x y width height xoffset yoffset xadvance page chnl`。每张材质页一个 `.fnt`。

### `interface/*.gfx`
`bitmapfont_override = { name="X" fontfiles={ "gfx/fonts/…/pageA" "…pageB" } languages={ "l_xxx" } }`。引擎会加载列出的每一页并合并其字符，所以**加覆盖 = 往 `fontfiles` 追加一页**。钢铁雄心 4 里地图字体的内部名是 `tahoma_60`。

## API

| 函数 | 作用 |
|---|---|
| `parse_fnt(path)` | 解析 `.fnt` → info / common / chars / page |
| `face_charset(fonts_dir, face)` | 某字体各页已烘字符 id 的并集 |
| `dds_to_image(path)` / `read_dds_header(path)` | 读 `.dds` 主级 / 其 128 字节头 |
| `write_dds(path, rgba, template_header)` | 写未压缩 BGRA + 4 级 mipmap，克隆模板头 |
| `load_font` / `render_glyph` / `compute_metrics` | 渲染字形并推导其 BMFont 度量 |
| `calibrate(font, ref_fnt, pad, base, calib_cp)` | 求 `(dx, dy)` 使参考字与其图集条目对齐 |
| `pack_page(items)` / `write_page(...)` | shelf 打包 → 页；写 `.fnt` + `.dds` |
| `patch_font(...)` | 端到端：渲染 → 校准 → 打包 → 写一张 `<face>_fbpatch` 页 |
| `gfx_append_page(gfx, font_name, page_ref)` | 往字体的 `fontfiles` 追加一页（CRLF/BOM 安全） |
| `contact_sheet(chars, ttf, size, out)` | 把字符渲染成深底预览图 |

## 度量校准

为对齐既有图集，`patch_font` 读取目标字体自身的 `info/common`（size、padding、base），并从一个参考字（默认 U+4E2D「中」）推出 `(dx, dy)` 修正，使补进去的字形与邻居坐落在同一基线上。全宽字符的 advance 被强制为该字体的统一值（钢铁雄心 4 的 CJK 图集为 58），以免版面回流。对钢铁雄心 4 的地图字体，`NotoSansSC-VF` 在 size 56 / padding 10 / base 65 / 字重 400 下，误差约 1 像素。

## 限制与注意

- **工具不做游戏内测试** — 离线检查（格式往返、`gap` = 0、对照图）是必要但不充分的；最终的对齐判断由你在游戏里确认。
- **仅支持未压缩 `.dds`** — 与目标图集一致；DXT 压缩需要编解码器，目前用不上。
- **`.gfx` 是 CRLF、无 BOM** — 编辑须保留（`gfx_append_page` 已处理）。
- 新页方式是**只增不改** — 从不改写原版页，重跑也只覆盖 `<face>_fbpatch` 那一页。

## 致谢

本项目是基于公开规范的独立实现——[AngelCode BMFont 文件格式](https://www.angelcode.com/products/bmfont/doc/file_format.html)、微软 DDS 格式，以及[钢铁雄心 4 字体 mod 维基](https://hoi4.paradoxwikis.com/Font_modding)。**未复制任何第三方代码**。设计过程中研读了以下开源工具，在此向其作者与社群致谢：

- [fontbm](https://github.com/vladimirgamalyan/fontbm) — 跨平台 BMFont CLI（MIT）
- [bitmap-font-generator](https://github.com/aillieo/bitmap-font-generator) — Python shelf 打包 + `.fnt` 写出
- Colossus_LTSM — 字形基线 / 墨迹范围处理
- [HOI4-Font-Organizer](https://github.com/czxieddan/HOI4-Font-Oragnizer)（作者 CzXieDdan）及 QIUQI-LIBRARY 中文 mod 社群 — 钢铁雄心 4 多页拆分 + `.gfx` 生成
- [ReFreezed Bitmap Font Converter](https://github.com/ReFreezed/ReFreezedBitmapFontConverter) 与 [msdf-bmfont-xml](https://github.com/soimy/msdf-bmfont-xml) — BMFont 格式参考

## 许可

MIT — 见 [LICENSE](./LICENSE)。
