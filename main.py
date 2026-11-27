#!/usr/bin/env python3
"""One-day news front page for Friday 27 November 2026. Pure stdlib.

Draws a 1024x1024 newspaper front page (PNG, at most 1 MiB) and writes it
to $MAKEFUN_OUTPUT_DIR/entry.png (default /output). No network, no Pillow:
the TrueType parser and the PNG encoder below are written from scratch.
"""
import math
import os
import struct
import sys
import zlib

W = 1024
H = 1024

PAPER = (246, 241, 227)
INK = (26, 26, 26)
RED = (166, 30, 30)
NAVY = (31, 58, 95)
GRAY = (112, 108, 98)
RULE = (186, 178, 152)
LIGHT = (238, 232, 214)
WHITE = (250, 248, 242)
BAR = (166, 30, 30)
BAR2 = (31, 78, 121)


def _u16(b, o):
    return struct.unpack_from(">H", b, o)[0]


def _i16(b, o):
    return struct.unpack_from(">h", b, o)[0]


def _u32(b, o):
    return struct.unpack_from(">I", b, o)[0]


class Canvas:
    def __init__(self, w, h, bg):
        self.w = w
        self.h = h
        self.buf = bytearray(bytes(bg) * (w * h))

    def blend(self, x, y, r, g, b, a):
        if a <= 0 or x < 0 or y < 0 or x >= self.w or y >= self.h:
            return
        i = (y * self.w + x) * 3
        if a >= 255:
            self.buf[i] = r
            self.buf[i + 1] = g
            self.buf[i + 2] = b
            return
        inv = 255 - a
        self.buf[i] = (r * a + self.buf[i] * inv) // 255
        self.buf[i + 1] = (g * a + self.buf[i + 1] * inv) // 255
        self.buf[i + 2] = (b * a + self.buf[i + 2] * inv) // 255

    def fill_rect(self, x, y, w, h, color):
        r, g, b = color
        x0 = max(0, x)
        y0 = max(0, y)
        x1 = min(self.w, x + w)
        y1 = min(self.h, y + h)
        row = bytes((r, g, b)) * (x1 - x0)
        for yy in range(y0, y1):
            base = (yy * self.w + x0) * 3
            self.buf[base:base + len(row)] = row

    def hline(self, x, y, w, color, thick=1):
        self.fill_rect(x, y, w, thick, color)

    def vline(self, x, y, h, color, thick=1):
        self.fill_rect(x, y, thick, h, color)

    def blit_mask(self, mask, mw, mh, dx, dy, color):
        r, g, b = color
        for my in range(mh):
            cy = dy + my
            if cy < 0 or cy >= self.h:
                continue
            row = my * mw
            for mx in range(mw):
                a = mask[row + mx]
                if a:
                    self.blend(dx + mx, cy, r, g, b, a)


def write_png(path, canvas):
    raw = bytearray()
    stride = canvas.w * 3
    for y in range(canvas.h):
        raw.append(0)
        raw += canvas.buf[y * stride:(y + 1) * stride]
    comp = zlib.compress(bytes(raw), 9)

    def chunk(typ, data):
        out = struct.pack(">I", len(data)) + typ + data
        out += struct.pack(">I", zlib.crc32(typ + data) & 0xFFFFFFFF)
        return out

    ihdr = struct.pack(">IIBBBBB", canvas.w, canvas.h, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", ihdr)
    png += chunk(b"IDAT", comp)
    png += chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)
    return len(png)


class Font:
    """Minimal TrueType reader: cmap, hmtx, loca/glyf simple outlines."""

    def __init__(self, path):
        with open(path, "rb") as f:
            self.data = f.read()
        d = self.data
        num_tables = _u16(d, 4)
        self.tables = {}
        for i in range(num_tables):
            o = 12 + i * 16
            tag = d[o:o + 4].decode("latin-1")
            self.tables[tag] = (_u32(d, o + 8), _u32(d, o + 12))
        head_off, _ = self.tables["head"]
        self.units_per_em = _u16(d, head_off + 18)
        self.index_to_loc_format = _i16(d, head_off + 50)
        maxp_off, _ = self.tables["maxp"]
        self.num_glyphs = _u16(d, maxp_off + 4)
        hhea_off, _ = self.tables["hhea"]
        self.num_h_metrics = _u16(d, hhea_off + 34)
        self._cmap = self._build_cmap()
        self._cache = {}

    def _build_cmap(self):
        d = self.data
        off, _ = self.tables["cmap"]
        n = _u16(d, off + 2)
        best = None
        for i in range(n):
            plat = _u16(d, off + 4 + i * 8)
            enc = _u16(d, off + 6 + i * 8)
            sub = off + _u32(d, off + 8 + i * 8)
            fmt = _u16(d, sub)
            score = None
            if fmt == 12 and plat == 3 and enc == 10:
                score = 0
            elif fmt == 12 and plat == 0:
                score = 1
            elif fmt == 4 and plat == 3 and enc == 1:
                score = 2
            elif fmt == 4 and plat == 0:
                score = 3
            if score is not None and (best is None or score < best[0]):
                best = (score, fmt, sub)
        if best is None:
            return {}
        _, fmt, sub = best
        cmap = {}
        if fmt == 12:
            n_groups = _u32(d, sub + 12)
            for i in range(n_groups):
                go = sub + 16 + i * 12
                s = _u32(d, go)
                e = _u32(d, go + 4)
                g = _u32(d, go + 8)
                for cp in range(s, e + 1):
                    cmap[cp] = g + (cp - s)
        else:
            seg_count = _u16(d, sub + 6) // 2
            end_base = sub + 14
            start_base = end_base + seg_count * 2 + 2
            delta_base = start_base + seg_count * 2
            range_base = delta_base + seg_count * 2
            for i in range(seg_count):
                end = _u16(d, end_base + i * 2)
                start = _u16(d, start_base + i * 2)
                delta = _i16(d, delta_base + i * 2)
                ro = _u16(d, range_base + i * 2)
                if end == 0xFFFF and start == 0xFFFF:
                    continue
                for cp in range(start, end + 1):
                    if ro == 0:
                        gid = (cp + delta) % 65536
                    else:
                        addr = range_base + i * 2 + ro + (cp - start) * 2
                        gid = _u16(d, addr)
                        if gid != 0:
                            gid = (gid + delta) % 65536
                    cmap[cp] = gid
        return cmap

    def glyph_id(self, ch):
        return self._cmap.get(ord(ch), 0)

    def advance(self, gid):
        d = self.data
        off, _ = self.tables["hmtx"]
        if gid < self.num_h_metrics:
            return _u16(d, off + gid * 4)
        return _u16(d, off + (self.num_h_metrics - 1) * 4)

    def glyph_outline(self, gid):
        """Return (contours, bbox). Contours are lists of (x, y, on_curve)
        in font units. Composite glyphs return no contours."""
        d = self.data
        glyf_off, _ = self.tables["glyf"]
        loca_off, _ = self.tables["loca"]
        if self.index_to_loc_format == 0:
            g0 = _u16(d, loca_off + gid * 2) * 2
            g1 = _u16(d, loca_off + (gid + 1) * 2) * 2
        else:
            g0 = _u32(d, loca_off + gid * 4)
            g1 = _u32(d, loca_off + (gid + 1) * 4)
        if g1 <= g0:
            return [], (0, 0, 0, 0)
        o = glyf_off + g0
        n_contours = _i16(d, o)
        x_min = _i16(d, o + 2)
        y_min = _i16(d, o + 4)
        x_max = _i16(d, o + 6)
        y_max = _i16(d, o + 8)
        if n_contours <= 0:
            return [], (x_min, y_min, x_max, y_max)
        end_pts = [_u16(d, o + 10 + i * 2) for i in range(n_contours)]
        p = o + 10 + n_contours * 2
        instr_len = _u16(d, p)
        p += 2 + instr_len
        n_pts = end_pts[-1] + 1
        flags = []
        while len(flags) < n_pts:
            fl = d[p]
            p += 1
            flags.append(fl)
            if fl & 0x08:
                rep = d[p]
                p += 1
                flags.extend([fl] * rep)
        xs = []
        x = 0
        for fl in flags:
            if fl & 0x02:
                dx = d[p]
                p += 1
                x += dx if (fl & 0x10) else -dx
            elif fl & 0x10:
                pass
            else:
                x += _i16(d, p)
                p += 2
            xs.append(x)
        ys = []
        y = 0
        for fl in flags:
            if fl & 0x04:
                dy = d[p]
                p += 1
                y += dy if (fl & 0x20) else -dy
            elif fl & 0x20:
                pass
            else:
                y += _i16(d, p)
                p += 2
            ys.append(y)
        contours = []
        start = 0
        for end in end_pts:
            pts = [(xs[i], ys[i], bool(flags[i] & 0x01))
                   for i in range(start, end + 1)]
            contours.append(pts)
            start = end + 1
        return contours, (x_min, y_min, x_max, y_max)


def _contour_segments(pts):
    """Turn one contour into line/quadratic segments.

    pts: list of (x, y, on_curve). Returns a list of segments, each either
    ('l', x0, y0, x1, y1) or ('q', x0, y0, cx, cy, x1, y1).
    """
    n = len(pts)
    if n == 0:
        return []
    if pts[0][2]:
        cyc = list(pts)
    elif pts[-1][2]:
        cyc = [pts[-1]] + list(pts[:-1])
    else:
        mx = (pts[-1][0] + pts[0][0]) / 2.0
        my = (pts[-1][1] + pts[0][1]) / 2.0
        cyc = [(mx, my, True)] + list(pts)
    seq = []
    for (x, y, on) in cyc:
        seq.append(("p" if on else "c", x, y))
    seq.append(seq[0])
    segs = []
    cur = (seq[0][1], seq[0][2])
    k = 1
    m = len(seq)
    while k < m:
        item = seq[k]
        if item[0] == "p":
            segs.append(("l", cur[0], cur[1], item[1], item[2]))
            cur = (item[1], item[2])
            k += 1
        else:
            nxt = seq[k + 1]
            if nxt[0] == "p":
                end = (nxt[1], nxt[2])
                k += 2
            else:
                end = ((item[1] + nxt[1]) / 2.0,
                       (item[2] + nxt[2]) / 2.0)
                k += 1
            segs.append(("q", cur[0], cur[1], item[1], item[2],
                         end[0], end[1]))
            cur = end
    return segs


def _flatten_segments(segs):
    """Flatten segments into a list of polylines (lists of (x, y))."""
    lines = []
    for s in segs:
        if s[0] == "l":
            lines.append([(s[1], s[2]), (s[3], s[4])])
        else:
            _, x0, y0, cx, cy, x1, y1 = s
            dist = abs(cx - x0) + abs(cy - y0) + abs(x1 - cx) + abs(y1 - cy)
            steps = max(2, min(16, int(dist / 3.0) + 1))
            pts = []
            for i in range(steps + 1):
                t = i / steps
                u = 1.0 - t
                x = u * u * x0 + 2 * u * t * cx + t * t * x1
                y = u * u * y0 + 2 * u * t * cy + t * t * y1
                pts.append((x, y))
            lines.append(pts)
    return lines


def _render_mask(font, gid, size):
    """Render one glyph to a 1x coverage mask (bytes, w, h, bearing_x, top).

    bearing_x: mask-left offset from the pen position, in 1x pixels.
    top: mask-top offset from the baseline (negative = above baseline).
    Rendered at 2x and box-downsampled for antialiasing.
    """
    key = (gid, size)
    if key in font._cache:
        return font._cache[key]
    scale1 = size / font.units_per_em
    scale2 = scale1 * 2.0
    contours, (x_min, y_min, x_max, y_max) = font.glyph_outline(gid)
    adv = font.advance(gid) * scale1
    if not contours or x_max <= x_min or y_max <= y_min:
        result = (b"", 0, 0, 0, 0, adv)
        font._cache[key] = result
        return result
    mw2 = int(math.ceil((x_max - x_min) * scale2)) + 4
    mh2 = int(math.ceil((y_max - y_min) * scale2)) + 4
    ox = -x_min * scale2 + 2.0
    oy = y_max * scale2 + 2.0
    edges = []
    for contour in contours:
        for poly in _flatten_segments(_contour_segments(contour)):
            for i in range(len(poly) - 1):
                x0 = poly[i][0] * scale2 + ox
                y0 = oy - poly[i][1] * scale2
                x1 = poly[i + 1][0] * scale2 + ox
                y1 = oy - poly[i + 1][1] * scale2
                if y0 != y1:
                    edges.append((x0, y0, x1, y1))
    hi = bytearray(mw2 * mh2)
    for row in range(mh2):
        yc = row + 0.5
        xs = []
        for (x0, y0, x1, y1) in edges:
            if (y0 <= yc < y1) or (y1 <= yc < y0):
                xs.append(x0 + (yc - y0) * (x1 - x0) / (y1 - y0))
        xs.sort()
        for i in range(0, len(xs) - 1, 2):
            a = xs[i]
            b = xs[i + 1]
            xa = int(math.ceil(a - 0.5))
            xb = int(math.floor(b - 0.5))
            if xb >= xa:
                base = row * mw2
                for px in range(max(0, xa), min(mw2 - 1, xb) + 1):
                    hi[base + px] = 255
    mw = (mw2 + 1) // 2
    mh = (mh2 + 1) // 2
    mask = bytearray(mw * mh)
    for yy in range(mh):
        for xx in range(mw):
            s = 0
            n = 0
            for dy in (0, 1):
                for dx in (0, 1):
                    sx = xx * 2 + dx
                    sy = yy * 2 + dy
                    if sx < mw2 and sy < mh2:
                        s += hi[sy * mw2 + sx]
                        n += 1
            mask[yy * mw + xx] = (s + n // 2) // n if n else 0
    bx = int(math.floor(x_min * scale1)) - 1
    top = -int(math.ceil(y_max * scale1)) - 1
    result = (bytes(mask), mw, mh, bx, top, adv)
    font._cache[key] = result
    return result


def text_width(font, size, text):
    w = 0.0
    for ch in text:
        w += _render_mask(font, font.glyph_id(ch), size)[5]
    return w


def draw_text(canvas, font, size, x, baseline, text, color):
    pen = float(x)
    for ch in text:
        gid = font.glyph_id(ch)
        mask, mw, mh, bx, top, adv = _render_mask(font, gid, size)
        if mw and mh:
            canvas.blit_mask(mask, mw, mh, int(round(pen)) + bx,
                             int(round(baseline)) + top, color)
        pen += adv
    return pen


def draw_text_centered(canvas, font, size, cx, baseline, text, color):
    w = text_width(font, size, text)
    draw_text(canvas, font, size, cx - w / 2.0, baseline, text, color)


def wrap_text(font, size, text, max_w):
    words = text.split(" ")
    lines = []
    cur = ""
    for word in words:
        trial = word if not cur else cur + " " + word
        if text_width(font, size, trial) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def draw_paragraph(canvas, font, size, x, y, max_w, text, color, leading):
    lines = wrap_text(font, size, text, max_w)
    yy = y
    for line in lines:
        draw_text(canvas, font, size, x, yy, line, color)
        yy += leading
    return yy


def draw_panel(cv, serif, sans, sans_b, x, y, w, h, kicker, title, body):
    draw_text(cv, sans_b, 12, x, y + 18, kicker, RED)
    cv.hline(x, y + 26, w, RULE, 1)
    yy = y + 52
    for line in wrap_text(sans_b, 19, title, w):
        draw_text(cv, sans_b, 19, x, yy, line, INK)
        yy += 24
    yy += 4
    yy = draw_paragraph(cv, sans, 14, x, yy, w, body, INK, 19)
    return yy


def draw_chart(cv, sans, sans_b, x, y, w):
    draw_text(cv, sans_b, 14, x, y, "THE NEW RATES", INK)
    rows = [
        ("China", 20),
        ("India", 25),
        ("Vietnam", 35),
        ("SE Asia cap", 18),
        ("Japan / Korea / EU", 15),
    ]
    label_w = 150
    bar_max = 130
    yy = y + 16
    for label, value in rows:
        lw = text_width(sans, 13, label)
        draw_text(cv, sans, 13, x + label_w - lw, yy + 13, label, INK)
        bar_w = max(6, int(round(bar_max * value / 40.0)))
        bx = x + label_w + 10
        cv.fill_rect(bx, yy + 2, bar_w, 13, BAR if label == "China" else BAR2)
        vx = bx + bar_w + 6
        draw_text(cv, sans_b, 13, vx, yy + 13, "%d%%" % value, INK)
        yy += 26
    draw_text(cv, sans, 11, x, yy + 12,
              "China rises to 40% if the truce lapses on 10 January.", GRAY)
    return yy


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    serif = Font(os.path.join(here, "fonts", "DejaVuSerif-Bold.ttf"))
    sans = Font(os.path.join(here, "fonts", "DejaVuSans.ttf"))
    sans_b = Font(os.path.join(here, "fonts", "DejaVuSans-Bold.ttf"))
    cv = Canvas(W, H, PAPER)
    mx = 26
    cw = W - 2 * mx

    # Masthead.
    cv.hline(mx, 20, cw, INK, 2)
    draw_text_centered(cv, serif, 44, W // 2, 78, "THE WORLD IN ONE DAY", INK)
    cv.hline(mx, 88, cw, RULE, 1)
    draw_text_centered(cv, sans_b, 15, W // 2, 110,
                       "FRIDAY, 27 NOVEMBER 2026  -  ONE DAY IN PRINT", INK)
    cv.hline(mx, 120, cw, INK, 3)

    # Lead story.
    draw_text(cv, sans_b, 14, mx, 148, "TRADE WAR", RED)
    tw = text_width(sans_b, 14, "TRADE WAR")
    draw_text(cv, sans, 14, mx + tw + 10, 148,
              "US TARIFFS ON 14 PARTNERS", GRAY)
    draw_text(cv, serif, 38, mx, 190, "Trump hits 14 partners", INK)
    draw_text(cv, serif, 38, mx, 232, "with new tariffs", INK)
    lede = ("Washington proposes new duties on 14 big trading partners to "
            "fight what it calls 'structural industrial overcapacity'. "
            "China faces 20%, rising to 40% if the US-China trade truce "
            "lapses on 10 January. India pays 25% without a deal, "
            "Vietnam 35%. Public hearings open 25 January; the duties "
            "are not yet in force.")
    draw_paragraph(cv, sans, 16, mx, 262, 574, lede, INK, 23)
    draw_text(cv, sans, 14, mx, 392,
              "European and Asian markets were little moved on Thursday.",
              GRAY)
    draw_chart(cv, sans, sans_b, 620, 250, 378)

    # Divider and 2x2 grid.
    cv.hline(mx, 420, cw, INK, 2)
    cv.hline(mx, 424, cw, RULE, 1)
    px = [mx, 520]
    py = [438, 626]
    panels = [
        ("NUCLEAR - UKRAINE",
         "IAEA seeks truce to restore power at Zaporizhzhia",
         "The UN nuclear agency is working with Russia and Ukraine on a "
         "local ceasefire at the Russian-held plant after its 28th loss "
         "of external power. Both outside lines are down; diesel "
         "generators are running the plant."),
        ("THE HAGUE",
         "Duterte trial opens Monday at the ICC",
         "Former Philippine president Rodrigo Duterte, 81, faces "
         "crimes-against-humanity charges over 85 killings in his "
         "six-year drug war. He enters a plea on Monday, in a test for "
         "the court."),
        ("DIPLOMACY",
         "Trump: Putin welcome at Florida G20",
         "Trump said he does not know whether Putin will attend the "
         "14-15 December summit in Florida, but if he wants to come, "
         "he can. Some will dislike it, Trump added - and he doubts "
         "Putin wants to."),
        ("GULF WAR",
         "Gulf war widens as Houthis hit Riyadh tower",
         "Iran has fired more than 7,000 missiles and drones at Gulf "
         "states since February. A Houthi drone hit Riyadh's tallest "
         "tower for the second time in a week, injuring at least 11."),
    ]
    for i, (kicker, title, body) in enumerate(panels):
        draw_panel(cv, serif, sans, sans_b, px[i % 2], py[i // 2], 478, 179,
                   kicker, title, body)
    cv.vline(510, 438, 374, RULE, 1)
    cv.hline(mx, 618, cw, RULE, 1)

    # ALSO TODAY strip.
    cv.fill_rect(0, 826, W, 120, NAVY)
    draw_text(cv, sans_b, 14, mx, 856, "ALSO TODAY", WHITE)
    strip = [
        "Macy's Thanksgiving parade delayed for the first time in 100 "
        "years, rescheduled to Saturday 28 November.",
        "UK car output rose 4.8% in October to 64,141 units as Jaguar "
        "Land Rover recovered from last year's cyberattack.",
        "Japan Tobacco shares rose 2% on Imperial Brands takeover talk; "
        "Altria weighs a full cash offer.",
        "EU leaders debate the seven-year budget and Ukraine funding, "
        "chasing a December deal.",
    ]
    sx = [mx, 278, 530, 782]
    for i, item in enumerate(strip):
        draw_paragraph(cv, sans, 13, sx[i], 878, 220, item, WHITE, 16)

    # Footer.
    draw_text_centered(cv, sans, 12, W // 2, 978,
                       "All stories first reported 27 November 2026  |  "
                       "Sources: Reuters", GRAY)

    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "entry.png")
    n = write_png(path, cv)
    print("wrote %s (%d bytes)" % (path, n))


if __name__ == "__main__":
    main()
