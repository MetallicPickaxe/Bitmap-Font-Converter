# Bitmap Font Converter

English · [繁體中文](README.zh-Hant.md)

Inspect & patch **Paradox / Hearts of Iron IV bitmap-font atlases**. Pure Python (Pillow + fontTools), no GUI. Ships as a single module, `fontbaker.py`.

![Before: a country name whose glyph the map font never baked shows as tofu. After: the missing glyph is rendered from the source font and baked into the atlas.](docs/before-after.png)

![104 missing glyphs rendered from Noto Sans SC and packed into one new atlas page.](docs/patched-glyphs.png)

Paradox games render text from *pre-baked bitmap atlases*: a BMFont `.fnt` descriptor plus one or more `.dds` texture pages, registered in an `interface/*.gfx` file. A glyph that was never baked in shows as tofu and cannot be generated at run time. When a translation introduces a character a given font is missing, that character breaks — in that font's UI surface only.

This tool renders the missing glyphs from a chosen TrueType font, packs them into a new atlas page (`<face>_fbpatch`), writes the matching `.fnt` + `.dds`, and (optionally) wires the page into the font's `fontfiles` list. Coverage is **minimum by design**: only the characters a translation actually uses that a font lacks — never the full CJK set (a bitmap atlas cannot hold it, which is why these engines ship bitmap fonts in the first place).

It is the reusable *render → inspect → patch → re-verify* chain: when new characters are introduced later, re-run the scan and the patch instead of hand-editing glyphs.

## Requirements

- Python 3.8+
- `pip install -r requirements.txt` (Pillow + fontTools)
- A TrueType source font for the glyphs. For a seamless patch, use the **same font the atlas was baked from** (for the HoI IV Simplified-Chinese atlas that is Noto Sans SC — `NotoSansSC-VF.ttf`). This tool does not bundle any font.

## CLI

```bash
# 1) Which required chars has a font not baked?
python fontbaker.py gap \
    --fonts-dir  ".../mod/gfx/fonts" \
    --face       hoi_mapfont4 \
    --corpus-file chars_the_map_shows.txt

# 2) Render the missing chars into a new page (optionally wire it into the .gfx)
python fontbaker.py patch \
    --ref-fnt      ".../gfx/fonts/chinese/hoi_mapfont4_4of11EX.fnt" \
    --template-dds ".../gfx/fonts/hoi_mapfont4.dds" \
    --source-ttf   "C:/Windows/Fonts/NotoSansSC-VF.ttf" \
    --chars-file   gap.txt \
    --out          ".../gfx/fonts/chinese" \
    --gfx          ".../interface/core_chinese.gfx" \
    --gfx-font     tahoma_60 \
    --inspect      patch_preview.png

# 3) Preview any chars from a TTF (dark contact sheet)
python fontbaker.py inspect --source-ttf NotoSansSC-VF.ttf --chars "..." --out sheet.png
```

## The four-step workflow (per font surface)

1. **Gap scan** — for a font bound in the `.gfx` to your language, compute `{chars the surface displays} − {chars baked in the font's pages}`. For a map font, "displays" = country / state / region / victory-point name files; use only the corpus that surface actually shows to keep coverage minimal.
2. **Patch** — `patch` renders the gap from the source TTF, packs a new `<face>_fbpatch` page, and writes `.fnt` + `.dds`.
3. **Wire** — append the new page to the font's `fontfiles { }` block. The `gfx_append_page` helper (and `--gfx/--gfx-font`) do this while preserving the file's line ending — Paradox `.gfx` are usually CRLF, and a mismatched insert silently no-ops.
4. **Re-verify** — offline: re-run `gap` (→ 0) and eyeball the contact sheet. In game: open the title and check the surface. The tool cannot launch the game; the final visual verdict is yours.

## Format reference

### `.dds`
Uncompressed **BGRA** (A8R8G8B8): `dwFourCC = 0`, `RGBBitCount = 32`, masks `R=0x00FF0000 G=0x0000FF00 B=0x000000FF A=0xFF000000`, with **4 mip levels** (`write_dds` regenerates them by downscale). Glyphs are **white RGB + alpha coverage**, so the engine can tint them via the `.gfx` `color` / `textcolors`.

### `.fnt` (BMFont text)
`info … size padding=t,r,b,l spacing=h,v` · `common lineHeight base scaleW scaleH pages` · `page id=0 file="…dds"` · `char id=<cp> x y width height xoffset yoffset xadvance page chnl`. One `.fnt` per texture page.

### `interface/*.gfx`
`bitmapfont_override = { name="X" fontfiles={ "gfx/fonts/…/pageA" "…pageB" } languages={ "l_xxx" } }`. The engine loads every listed page and merges their chars, so **coverage is added by appending a page to `fontfiles`**. In HoI IV the map font's internal name is `tahoma_60`.

## API

| function | purpose |
|---|---|
| `parse_fnt(path)` | parse a `.fnt` → info / common / chars / page |
| `face_charset(fonts_dir, face)` | union of char ids baked across a face's pages |
| `dds_to_image(path)` / `read_dds_header(path)` | read a `.dds` main level / its 128-byte header |
| `write_dds(path, rgba, template_header)` | write uncompressed BGRA + 4 mips, cloning a header |
| `load_font` / `render_glyph` / `compute_metrics` | render a glyph and derive its BMFont metrics |
| `calibrate(font, ref_fnt, pad, base, calib_cp)` | `(dx, dy)` so a reference char matches its atlas entry |
| `pack_page(items)` / `write_page(...)` | shelf-pack tiles → page; write `.fnt` + `.dds` |
| `patch_font(...)` | end-to-end: render → calibrate → pack → write a `<face>_fbpatch` page |
| `gfx_append_page(gfx, font_name, page_ref)` | append a page to a font's `fontfiles` (CRLF/BOM safe) |
| `contact_sheet(chars, ttf, size, out)` | render chars to a dark preview PNG |

## Calibration

To match an existing atlas, `patch_font` reads the target font's own `info/common` (size, padding, base) and derives a `(dx, dy)` correction from a reference character (default U+4E2D) so patched glyphs sit on the same baseline as their neighbours. Full-width advance is forced to the font's uniform value (58 for the HoI IV CJK atlas) to avoid layout reflow. For the HoI IV map font, `NotoSansSC-VF` at size 56 / padding 10 / base 65 / weight 400 matches within ~1 px.

## Limitations & gotchas

- **No in-game testing** — offline checks (format round-trip, `gap` = 0, contact sheet) are necessary but not sufficient; the final alignment verdict is the user's.
- **Uncompressed `.dds` only** — matches the target atlas; DXT compression would need a codec and is not currently needed.
- **`.gfx` are CRLF, no BOM** — edits must preserve that (`gfx_append_page` does).
- The new-page approach is **additive** — it never rewrites base-game pages, and re-running only overwrites the `<face>_fbpatch` page.

## Acknowledgements

This is an independent implementation built on public specifications — the [AngelCode BMFont file format](https://www.angelcode.com/products/bmfont/doc/file_format.html), the Microsoft DDS format, and the [Hearts of Iron 4 font-modding wiki](https://hoi4.paradoxwikis.com/Font_modding). No third-party code was copied. The design was informed by studying these open tools, with thanks to their authors and communities:

- [fontbm](https://github.com/vladimirgamalyan/fontbm) — cross-platform BMFont CLI (MIT)
- [bitmap-font-generator](https://github.com/aillieo/bitmap-font-generator) — Python shelf-packing + `.fnt` writer
- Colossus_LTSM — glyph baseline / ink-extent handling
- [HOI4-Font-Organizer](https://github.com/czxieddan/HOI4-Font-Oragnizer) by CzXieDdan, and the QIUQI-LIBRARY Chinese modding community — HoI IV multi-page split + `.gfx` generation
- [ReFreezed Bitmap Font Converter](https://github.com/ReFreezed/ReFreezedBitmapFontConverter) and [msdf-bmfont-xml](https://github.com/soimy/msdf-bmfont-xml) — BMFont format references

## License

MIT — see [LICENSE](./LICENSE).
