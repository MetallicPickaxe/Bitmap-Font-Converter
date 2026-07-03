# Bitmap Font Converter

[English](README.md) · 繁體中文

檢查並補全 **Paradox / 鋼鐵雄心 4（Hearts of Iron IV）的點陣字體圖集**。純 Python（Pillow + fontTools），無 GUI，以單文件模塊 `fontbaker.py` 發布。

![補丁前：地圖字體沒烘過的字形顯示成豆腐；補丁後：從來源字體渲染缺字並烘入圖集。](docs/before-after.png)

![104 個缺字從思源黑體 Noto Sans SC 渲染出來，打包進一張新圖集頁。](docs/patched-glyphs.png)

Paradox 游戲用**預先烘焙的點陣圖集**渲染文字：一個 BMFont `.fnt` 描述文件，加一張或多張 `.dds` 材質頁，在 `interface/*.gfx` 里註冊。**沒有烘進去的字形會顯示成豆腐（□），且無法在運行時生成**。當本地化引入了某個字體沒烘過的字符，那個字符就會在**該字體所在的界面**里壞掉。

本工具用你指定的 TrueType 字體渲染缺失字形，打包成一張新圖集頁（`<face>_fbpatch`），寫出配套的 `.fnt` + `.dds`，並（可選）把這張頁接進該字體的 `fontfiles` 列表。**覆蓋範圍刻意做到最小**：只補本次本地化真正用到、且該字體缺失的字符 —— **絕不塞入全部漢字**（點陣圖集根本裝不下，這也正是這類引擎採用點陣字體的原因）。

它是一條可復用的 *渲染 → 檢查 → 補字 → 再驗證* 鏈路：日後再引入新字符時，重跑掃描與補丁即可，不必手工逐字修圖。

## 環境要求

- Python 3.8+
- `pip install -r requirements.txt`（Pillow + fontTools）
- 一個作字形來源的 TrueType 字體。**為無縫補字，請用圖集當初烘焙所用的同一字體**（鋼鐵雄心 4 簡體中文圖集用的是思源黑體 Noto Sans SC —— `NotoSansSC-VF.ttf`）。本工具不打包任何字體。

## 命令行

```bash
# 1）某字體沒烘進去的、但需要的字有哪些？
python fontbaker.py gap \
    --fonts-dir  ".../mod/gfx/fonts" \
    --face       hoi_mapfont4 \
    --corpus-file chars_the_map_shows.txt

# 2）把缺字渲染進一張新頁（可順帶接進 .gfx）
python fontbaker.py patch \
    --ref-fnt      ".../gfx/fonts/chinese/hoi_mapfont4_4of11EX.fnt" \
    --template-dds ".../gfx/fonts/hoi_mapfont4.dds" \
    --source-ttf   "C:/Windows/Fonts/NotoSansSC-VF.ttf" \
    --chars-file   gap.txt \
    --out          ".../gfx/fonts/chinese" \
    --gfx          ".../interface/core_chinese.gfx" \
    --gfx-font     tahoma_60 \
    --inspect      patch_preview.png

# 3）預覽某字體的任意字符（深底對照圖）
python fontbaker.py inspect --source-ttf NotoSansSC-VF.ttf --chars "..." --out sheet.png
```

## 四步流程（按界面/字體逐一處理）

1. **缺字掃描** —— 對某個在 `.gfx` 里綁定到你語言的字體，算出 `{該界面會顯示的字} − {該字體各頁已烘的字}`。對地圖字體來說，「會顯示的字」= 國名 / 州名 / 戰略區名 / 勝利點名等文件里的字；只用該界面**實際會顯示**的語料，把覆蓋壓到最小。
2. **補字** —— `patch` 用來源 TTF 渲染缺字，打包成一張新的 `<face>_fbpatch` 頁，寫出 `.fnt` + `.dds`。
3. **接線** —— 把新頁追加進該字體的 `fontfiles { }` 塊。`gfx_append_page` 輔助函數（以及 `--gfx/--gfx-font`）會在**保留原文件換行符**的前提下完成 —— Paradox 的 `.gfx` 通常是 CRLF，換行不匹配會靜默失效。
4. **再驗證** —— 離線：重跑 `gap`（應為 0）+ 看對照圖；游戲內：進游戲看該界面。工具無法啟動游戲，最終的「對不對」由你判斷。

## 格式參考

### `.dds`
未壓縮 **BGRA**（A8R8G8B8）：`dwFourCC = 0`，`RGBBitCount = 32`，掩碼 `R=0x00FF0000 G=0x0000FF00 B=0x000000FF A=0xFF000000`，含 **4 級 mipmap**（`write_dds` 用降采樣重新生成）。字形是**白色 RGB + alpha 覆蓋度**，好讓引擎通過 `.gfx` 的 `color` / `textcolors` 上色。

### `.fnt`（BMFont 文本）
`info … size padding=t,r,b,l spacing=h,v` · `common lineHeight base scaleW scaleH pages` · `page id=0 file="…dds"` · `char id=<碼位> x y width height xoffset yoffset xadvance page chnl`。每張材質頁一個 `.fnt`。

### `interface/*.gfx`
`bitmapfont_override = { name="X" fontfiles={ "gfx/fonts/…/pageA" "…pageB" } languages={ "l_xxx" } }`。引擎會加載列出的每一頁並合並其字符，所以**加覆蓋 = 往 `fontfiles` 追加一頁**。鋼鐵雄心 4 里地圖字體的內部名是 `tahoma_60`。

## API

| 函數 | 作用 |
|---|---|
| `parse_fnt(path)` | 解析 `.fnt` → info / common / chars / page |
| `face_charset(fonts_dir, face)` | 某字體各頁已烘字符 id 的並集 |
| `dds_to_image(path)` / `read_dds_header(path)` | 讀 `.dds` 主級 / 其 128 字節頭 |
| `write_dds(path, rgba, template_header)` | 寫未壓縮 BGRA + 4 級 mipmap，克隆模板頭 |
| `load_font` / `render_glyph` / `compute_metrics` | 渲染字形並推導其 BMFont 度量 |
| `calibrate(font, ref_fnt, pad, base, calib_cp)` | 求 `(dx, dy)` 使參考字與其圖集條目對齊 |
| `pack_page(items)` / `write_page(...)` | shelf 打包 → 頁；寫 `.fnt` + `.dds` |
| `patch_font(...)` | 端到端：渲染 → 校準 → 打包 → 寫一張 `<face>_fbpatch` 頁 |
| `gfx_append_page(gfx, font_name, page_ref)` | 往字體的 `fontfiles` 追加一頁（CRLF/BOM 安全） |
| `contact_sheet(chars, ttf, size, out)` | 把字符渲染成深底預覽圖 |

## 度量校準

為對齊既有圖集，`patch_font` 讀取目標字體自身的 `info/common`（size、padding、base），並從一個參考字（默認 U+4E2D「中」）推出 `(dx, dy)` 修正，使補進去的字形與鄰居坐落在同一基線上。全寬字符的 advance 被強制為該字體的統一值（鋼鐵雄心 4 的 CJK 圖集為 58），以免版面回流。對鋼鐵雄心 4 的地圖字體，`NotoSansSC-VF` 在 size 56 / padding 10 / base 65 / 字重 400 下，誤差約 1 像素。

## 限制與注意

- **工具不做游戲內測試** —— 離線檢查（格式往返、`gap` = 0、對照圖）是必要但不充分的；最終的對齊判斷由你在游戲里確認。
- **僅支持未壓縮 `.dds`** —— 與目標圖集一致；DXT 壓縮需要編解碼器，目前用不上。
- **`.gfx` 是 CRLF、無 BOM** —— 編輯須保留（`gfx_append_page` 已處理）。
- 新頁方式是**只增不改** —— 從不改寫原版頁，重跑也只覆蓋 `<face>_fbpatch` 那一頁。

## 致謝

本項目是基於公開規範的獨立實現 —— [AngelCode BMFont 文件格式](https://www.angelcode.com/products/bmfont/doc/file_format.html)、微軟 DDS 格式，以及[鋼鐵雄心 4 字體 mod 維基](https://hoi4.paradoxwikis.com/Font_modding)。**未複製任何第三方代碼**。設計過程中研讀了以下開源工具，在此向其作者與社群致謝：

- [fontbm](https://github.com/vladimirgamalyan/fontbm) —— 跨平臺 BMFont CLI（MIT）
- [bitmap-font-generator](https://github.com/aillieo/bitmap-font-generator) —— Python shelf 打包 + `.fnt` 寫出
- Colossus_LTSM —— 字形基線 / 墨跡範圍處理
- [HOI4-Font-Organizer](https://github.com/czxieddan/HOI4-Font-Oragnizer)（作者 CzXieDdan）及 QIUQI-LIBRARY 中文 mod 社群 —— 鋼鐵雄心 4 多頁拆分 + `.gfx` 生成
- [ReFreezed Bitmap Font Converter](https://github.com/ReFreezed/ReFreezedBitmapFontConverter) 與 [msdf-bmfont-xml](https://github.com/soimy/msdf-bmfont-xml) —— BMFont 格式參考

## 許可

MIT —— 見 [LICENSE](./LICENSE)。
