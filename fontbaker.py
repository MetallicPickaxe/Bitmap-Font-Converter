# -*- coding: utf-8 -*-
"""
fontbaker -- inspect & patch Paradox / Hearts of Iron IV bitmap-font atlases.

Paradox games render text from pre-baked bitmap atlases: a BMFont ``.fnt``
descriptor plus one or more ``.dds`` texture pages, registered in an
``interface/*.gfx`` file. A glyph that was never baked in shows as tofu and
cannot be generated at run time. When a translation introduces a character a
given font is missing, that character breaks -- in that font's UI surface only.

fontbaker renders the missing glyphs from a chosen TrueType font, packs them
into a new atlas page (``<face>_fbpatch``), writes the matching ``.fnt`` + ``.dds``,
and (optionally) wires the page into the font's ``fontfiles`` list. Coverage is
minimum by design: only the characters a translation actually uses that a font
lacks -- never the full CJK set.

Pure Python: Pillow + fontTools. No GUI. See README.md for the format reference
and the four-step patch workflow.

.dds format: uncompressed BGRA (A8R8G8B8), masks R=0x00FF0000 G=0x0000FF00
B=0x000000FF A=0xFF000000, with mipmaps. Glyphs are white RGB + alpha coverage
(so the engine can tint them).
"""
import os
import re
import glob
import struct
import argparse
from PIL import Image, ImageFont, ImageDraw

# Draw origin used by render_glyph; compute_metrics must use the same value.
ORIGIN = (256 // 3, 256 // 3)


# --------------------------------------------------------------------------- #
# BMFont .fnt parsing / writing
# --------------------------------------------------------------------------- #
def parse_fnt(path):
    """Parse a BMFont text .fnt into {info, common, chars{cp: attrs}, page_file, raw}."""
    d = open(path, 'rb').read().decode('utf-8', 'replace')

    def first(prefix):
        for line in d.splitlines():
            if line.startswith(prefix):
                return line
        return ''

    def attrs(line):
        return dict(re.findall(r'(\w+)=(-?\d+|"[^"]*"|\S+)', line))

    chars = {}
    for line in d.splitlines():
        if line.startswith('char '):
            a = attrs(line)
            chars[int(a['id'])] = a
    page = re.search(r'page id=\d+ file="([^"]+)"', d)
    return {'info': attrs(first('info ')), 'common': attrs(first('common ')),
            'chars': chars, 'page_file': page.group(1) if page else None, 'raw': d}


def fnt_char_line(m):
    return ('char id=%(id)d x=%(x)d y=%(y)d width=%(width)d height=%(height)d '
            'xoffset=%(xoffset)d yoffset=%(yoffset)d xadvance=%(xadvance)d page=0 chnl=15' % m)


def face_of(fnt_path):
    """Base face name of a .fnt page (strips _NofM / EX / _fbpatch suffixes)."""
    d = open(fnt_path, 'rb').read()
    m = re.search(rb'face="([^"]+)"', d)
    if not m:
        return None
    return re.sub(r'_\dof\d+(EX)?$|EX$|_fbpatch$', '', m.group(1).decode())


def face_charset(fonts_dir, face):
    """Union of all char ids baked across every .fnt page of a face."""
    ids = set()
    for f in glob.glob(os.path.join(fonts_dir, '**', '*.fnt'), recursive=True):
        if face_of(f) == face:
            for m in re.finditer(rb'char id=(\d+)', open(f, 'rb').read()):
                ids.add(int(m.group(1)))
    return ids


# --------------------------------------------------------------------------- #
# .dds read / write (uncompressed BGRA + mipmaps)
# --------------------------------------------------------------------------- #
def read_dds_header(path):
    """Return the first 128 bytes of a .dds (used as a format template)."""
    return open(path, 'rb').read(128)


def dds_to_image(path):
    """Read a .dds main level as an RGBA image (Pillow handles uncompressed BGRA)."""
    return Image.open(path).convert('RGBA')


def write_dds(path, rgba, template_header):
    """Write an uncompressed BGRA .dds with 4 mip levels, cloning template_header's format."""
    w, h = rgba.size
    hdr = bytearray(template_header[:128])
    struct.pack_into('<I', hdr, 12, h)           # dwHeight
    struct.pack_into('<I', hdr, 16, w)           # dwWidth
    struct.pack_into('<I', hdr, 20, w * h * 4)   # dwPitchOrLinearSize (main level)
    mips = 4
    struct.pack_into('<I', hdr, 28, mips)        # dwMipMapCount

    def bgra(im):
        r, g, b, a = im.split()
        return Image.merge('RGBA', (b, g, r, a)).tobytes()

    out = bytearray(hdr)
    level = rgba
    for _ in range(mips):
        out += bgra(level)
        level = level.resize((max(1, level.width // 2), max(1, level.height // 2)), Image.LANCZOS)
    open(path, 'wb').write(out)
    return len(out)


# --------------------------------------------------------------------------- #
# glyph rendering + metric calibration
# --------------------------------------------------------------------------- #
def load_font(ttf, size, wght=None):
    """Load a TrueType font at pixel size; set a variable-font weight axis if given."""
    f = ImageFont.truetype(ttf, size)
    if wght is not None:
        try:
            f.set_variation_by_axes([wght])
        except Exception:
            pass
    return f


def render_glyph(font, ch):
    """Render one glyph; return (ink-cropped L image, bbox in canvas coords, advance)."""
    adv = round(font.getlength(ch))
    canvas = 256
    img = Image.new('L', (canvas, canvas), 0)
    ImageDraw.Draw(img).text(ORIGIN, ch, fill=255, font=font)
    bbox = img.getbbox()
    if not bbox:
        return None, None, adv
    return img.crop(bbox), bbox, adv


def compute_metrics(font, ch, pad, base, force_advance=None, dx=0, dy=0):
    """BMFont char metrics + a padded white-RGB / alpha-coverage tile for ch.

    dx/dy are calibration corrections (see calibrate). force_advance overrides the
    natural advance (use the font's uniform full-width value to avoid reflow).
    """
    crop, bbox, adv = render_glyph(font, ch)
    if crop is None:
        return None, None
    ink_l, ink_t, _, _ = bbox
    ascent, _ = font.getmetrics()
    width, height = crop.width + 2 * pad, crop.height + 2 * pad
    xoffset = (ink_l - ORIGIN[0]) - pad + dx
    yoffset = base + (ink_t - ORIGIN[1] - ascent) - pad + dy
    xadv = force_advance if force_advance is not None else adv
    alpha = Image.new('L', (width, height), 0)
    alpha.paste(crop, (pad, pad))
    tile = Image.merge('RGBA', (Image.new('L', (width, height), 255),) * 3 + (alpha,))
    return {'id': ord(ch), 'width': width, 'height': height, 'xoffset': xoffset,
            'yoffset': yoffset, 'xadvance': xadv, 'page': 0, 'chnl': 15}, tile


def calibrate(font, ref_fnt, pad, base, calib_cp=0x4E2D):
    """Return (dx, dy) so a reference char's computed metrics match its atlas entry.

    Defaults to U+4E2D. Pick a full-width char that exists in the target atlas.
    """
    a = ref_fnt['chars'].get(calib_cp)
    if not a:
        return 0, 0
    m, _ = compute_metrics(font, chr(calib_cp), pad, base, force_advance=58)
    return int(a['xoffset']) - m['xoffset'], int(a['yoffset']) - m['yoffset']


# --------------------------------------------------------------------------- #
# atlas page packing + writing
# --------------------------------------------------------------------------- #
def pack_page(items, max_w=512, margin=1):
    """Shelf-pack (metrics, tile) pairs into one page; return (page RGBA, placed metrics)."""
    x = y = row_h = maxx = 0
    placed = []
    for m, tile in items:
        if x + m['width'] + margin > max_w and x > 0:
            x = 0
            y += row_h + margin
            row_h = 0
        m2 = dict(m, x=x + margin, y=y + margin)
        placed.append((m2, tile))
        x += m['width'] + margin
        row_h = max(row_h, m['height'])
        maxx = max(maxx, x)
    pw, ph = max(16, maxx + margin), max(16, y + row_h + 2 * margin)
    page = Image.new('RGBA', (pw, ph), (0, 0, 0, 0))
    for m, tile in placed:
        page.alpha_composite(tile, (m['x'], m['y']))
    return page, [m for m, _ in placed]


def write_page(out_dir, page_name, ref_fnt, template_dds_header, rgba, metrics):
    """Write {page_name}.fnt + .dds, cloning ref_fnt's info/common (dims patched)."""
    os.makedirs(out_dir, exist_ok=True)
    ri, rc = ref_fnt['info'], ref_fnt['common']
    info = ('info face="%s" size=%s bold=0 italic=0 charset="" unicode=1 stretchH=100 '
            'smooth=1 aa=1 padding=%s spacing=%s' %
            (page_name, ri.get('size', 56), ri.get('padding', '10,10,10,10').strip('"'),
             ri.get('spacing', '1,1').strip('"')))
    common = ('common lineHeight=%s base=%s scaleW=%d scaleH=%d pages=1 packed=0' %
              (rc.get('lineHeight', 56), rc.get('base', 65), rgba.width, rgba.height))
    lines = [info, common, 'page id=0 file="%s.dds"' % page_name,
             'chars count=%d' % len(metrics)] + [fnt_char_line(m) for m in metrics]
    open(os.path.join(out_dir, page_name + '.fnt'), 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
    write_dds(os.path.join(out_dir, page_name + '.dds'), rgba, template_dds_header)


def patch_font(ref_fnt_path, template_dds, chars, source_ttf, wght, out_dir,
               page_suffix='_fbpatch', calib_cp=0x4E2D, full_width_advance=58):
    """Render chars, pack a new page, write it. Returns (page_name, metrics, page RGBA).

    ref_fnt_path : any .fnt page of the target font (for size/padding/base + calibration).
    template_dds : any .dds (its header supplies the pixel format).
    """
    ref = parse_fnt(ref_fnt_path)
    size = int(ref['info'].get('size', 56))
    pad = int(ref['info'].get('padding', '10,10,10,10').split(',')[0].strip('"'))
    base = int(ref['common'].get('base', 65))
    font = load_font(source_ttf, size, wght)
    dx, dy = calibrate(font, ref, pad, base, calib_cp)
    items = []
    for ch in chars:
        m, tile = compute_metrics(font, ch, pad, base, force_advance=full_width_advance, dx=dx, dy=dy)
        if m:
            items.append((m, tile))
    rgba, placed = pack_page(items)
    page_name = (face_of(ref_fnt_path) or 'font') + page_suffix
    write_page(out_dir, page_name, ref, read_dds_header(template_dds), rgba, placed)
    return page_name, placed, rgba


# --------------------------------------------------------------------------- #
# .gfx wiring (append a page to a font's fontfiles list)
# --------------------------------------------------------------------------- #
def gfx_append_page(gfx_path, font_name, page_ref):
    """Insert page_ref into the fontfiles { } block of `name = "font_name"`.

    Preserves the file's line ending (Paradox .gfx are usually CRLF) and BOM.
    No-op if page_ref is already present. Returns True if inserted.
    """
    raw = open(gfx_path, 'rb').read()
    bom = raw[:3] == b'\xef\xbb\xbf'
    body = raw[3:] if bom else raw
    eol = '\r\n' if b'\r\n' in body else '\n'
    t = body.decode('utf-8')
    if page_ref in t:
        return False
    # locate the target block's fontfiles { ... }
    nm = re.search(r'name\s*=\s*"' + re.escape(font_name) + r'"', t)
    if not nm:
        raise ValueError('font "%s" not found in %s' % (font_name, gfx_path))
    ff = t.find('fontfiles', nm.end())
    open_brace = t.find('{', ff)
    close_brace = t.find('}', open_brace)
    if -1 in (ff, open_brace, close_brace):
        raise ValueError('fontfiles block not found for "%s"' % font_name)
    indent = re.match(r'[ \t]*', t[t.rfind('\n', 0, open_brace) + 1:]).group(0) + '\t'
    ins = indent + '"%s"' % page_ref + eol
    t = t[:close_brace] + ins + t[close_brace:]
    open(gfx_path, 'wb').write((b'\xef\xbb\xbf' if bom else b'') + t.encode('utf-8'))
    return True


# --------------------------------------------------------------------------- #
# inspection
# --------------------------------------------------------------------------- #
def contact_sheet(chars, source_ttf, size, out_png, wght=None, cols=10, bg=(30, 30, 45)):
    """Render chars from a TTF onto a dark contact sheet (white glyphs -> visible)."""
    font = load_font(source_ttf, size, wght)
    cell = size + 12
    rows = (len(chars) + cols - 1) // cols
    sheet = Image.new('RGB', (cols * cell, rows * cell), bg)
    for i, ch in enumerate(chars):
        crop, _, _ = render_glyph(font, ch)
        if crop:
            tile = Image.merge('RGB', (crop, crop, crop))
            sheet.paste(tile, ((i % cols) * cell + 4, (i // cols) * cell + 4))
    sheet.save(out_png)
    return out_png


def read_chars(args):
    chars = list(args.chars) if args.chars else []
    if args.chars_file:
        chars += list(open(args.chars_file, encoding='utf-8').read())
    seen, uniq = set(), []
    for c in chars:
        if c.strip() and c not in seen:
            seen.add(c)
            uniq.append(c)
    return uniq


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def main():
    p = argparse.ArgumentParser(description='Inspect & patch Paradox/HoI4 bitmap-font atlases.')
    sub = p.add_subparsers(dest='cmd', required=True)

    g = sub.add_parser('gap', help='report corpus chars a font has not baked')
    g.add_argument('--fonts-dir', required=True, help='gfx/fonts directory to scan')
    g.add_argument('--face', required=True, help='base face name, e.g. hoi_mapfont4')
    g.add_argument('--corpus-file', required=True, help='UTF-8 file of characters to require')

    pa = sub.add_parser('patch', help='render missing chars into a new atlas page')
    pa.add_argument('--ref-fnt', required=True, help='any .fnt page of the target font')
    pa.add_argument('--template-dds', required=True, help='any .dds (supplies pixel format)')
    pa.add_argument('--source-ttf', required=True, help='TTF to render glyphs from')
    pa.add_argument('--chars', help='characters to add (as a string)')
    pa.add_argument('--chars-file', help='UTF-8 file of characters to add')
    pa.add_argument('--out', required=True, help='output directory for the new page')
    pa.add_argument('--wght', type=int, default=400, help='variable-font weight (default 400)')
    pa.add_argument('--gfx', help='interface .gfx to wire the new page into')
    pa.add_argument('--gfx-font', help='font name in the .gfx to append the page to')
    pa.add_argument('--inspect', help='also write a contact-sheet PNG here')

    ins = sub.add_parser('inspect', help='render a contact sheet of chars from a TTF')
    ins.add_argument('--source-ttf', required=True)
    ins.add_argument('--size', type=int, default=56)
    ins.add_argument('--chars')
    ins.add_argument('--chars-file')
    ins.add_argument('--out', required=True)
    ins.add_argument('--wght', type=int, default=400)

    a = p.parse_args()

    if a.cmd == 'gap':
        corpus = [c for c in open(a.corpus_file, encoding='utf-8').read() if 0x3400 <= ord(c) <= 0x9FFF]
        have = face_charset(a.fonts_dir, a.face)
        missing = [c for c in dict.fromkeys(corpus) if ord(c) not in have]
        print('%s: %d required, %d baked, %d missing' % (a.face, len(set(corpus)), len(have), len(missing)))
        print(''.join(missing))

    elif a.cmd == 'patch':
        chars = read_chars(a)
        page, placed, rgba = patch_font(a.ref_fnt, a.template_dds, chars, a.source_ttf, a.wght, a.out)
        print('wrote page %s (%dx%d, %d glyphs) to %s' % (page, rgba.width, rgba.height, len(placed), a.out))
        if a.gfx and a.gfx_font:
            ok = gfx_append_page(a.gfx, a.gfx_font, 'gfx/fonts/chinese/%s' % page)
            print('gfx: %s' % ('appended %s to %s' % (page, a.gfx_font) if ok else 'already present'))
        if a.inspect:
            dd = dds_to_image(os.path.join(a.out, page + '.dds'))
            vis = Image.alpha_composite(Image.new('RGBA', dd.size, (30, 30, 45, 255)), dd).convert('RGB')
            vis.save(a.inspect)
            print('inspect: %s' % a.inspect)

    elif a.cmd == 'inspect':
        chars = read_chars(a)
        contact_sheet(chars, a.source_ttf, a.size, a.out, a.wght)
        print('wrote contact sheet: %s' % a.out)


if __name__ == '__main__':
    main()
