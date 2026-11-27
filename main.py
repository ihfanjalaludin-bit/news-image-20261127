#!/usr/bin/env python3
"""News image for 27 November 2026.

Draws a one-page newspaper front page (1024 x 1760) summing up the day's
world news, using only the Python standard library. The TrueType fonts are
vendored in fonts/ and parsed here by hand; the PNG is encoded by hand.
No network, no Pillow, no system fonts: every path resolves relative to
this file, so the program runs the same under the grader
(python3 -P -s /bot/main.py, read-only /bot, writable MAKEFUN_OUTPUT_DIR).

Headlines are the Reuters-anchored stories of 27 November 2026:
the new US tariffs on 14 trading partners (lead), the IAEA ceasefire bid
for Zaporizhzhia, the Duterte ICC trial opening on Monday, Trump on
Putin at the Florida G20, and the widening Gulf war.
"""

import os
import struct
import zlib


# --------------------------------------------------------------------------
# Small binary helpers (big-endian TrueType fields).
# --------------------------------------------------------------------------

def u16(data, off):
    return struct.unpack_from(">H", data, off)[0]


def i16(data, off):
    return struct.unpack_from(">h", data, off)[0]


def u32(data, off):
    return struct.unpack_from(">I", data, off)[0]


# --------------------------------------------------------------------------
# PNG encoder (RGB, 8 bit, filter 0 on every scanline).
# --------------------------------------------------------------------------

def write_png(path, width, height, pixels):
    """pixels is a bytearray of width*height*3 RGB bytes, row-major."""
    raw = bytearray()
    stride = width * 3
    for y in range(height):
        raw.append(0)
        raw += pixels[y * stride:(y + 1) * stride]

    def chunk(kind, data):
        out = struct.pack(">I", len(data)) + kind + data
        out += struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        return out

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    blob = (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
            + chunk(b"IEND", b""))
    with open(path, "wb") as handle:
        handle.write(blob)


# --------------------------------------------------------------------------
# Minimal TrueType reader: cmap (format 4), hmtx, loca/glyf outlines.
# --------------------------------------------------------------------------

class Font:
    """A TrueType font, parsed just far enough to rasterise its glyphs."""

    def __init__(self, path):
        with open(path, "rb") as handle:
            data = handle.read()
        self.data = data
        count = u16(data, 4)
        self.tables = {}
        for i in range(count):
            off = 12 + i * 16
            name = data[off:off + 4].decode("latin-1")
            self.tables[name] = (u32(data, off + 8), u32(data, off + 12))
        head = self._table("head")
        self.units = u16(head, 18)
        self.index_to_loc_format = i16(head, 50)
        maxp = self._table("maxp")
        self.num_glyphs = u16(maxp, 4)
        hhea = self._table("hhea")
        self.ascent = i16(hhea, 4)
        self.descent = i16(hhea, 6)
        num_hmetrics = u16(hhea, 34)
        hmtx = self._table("hmtx")
        self.advances = [u16(hmtx, i * 4) for i in range(num_hmetrics)]
        glyf_off, _ = self.tables["glyf"]
        self.glyf_off = glyf_off
        loca = self._table("loca")
        self.loca = []
        if self.index_to_loc_format == 0:
            for i in range(self.num_glyphs + 1):
                self.loca.append(u16(loca, i * 2) * 2)
        else:
            for i in range(self.num_glyphs + 1):
                self.loca.append(u32(loca, i * 4))
        self.cmap = self._parse_cmap()
        self._outline_cache = {}

    def _table(self, name):
        off, _length = self.tables[name]
        return self.data[off:]

    def _parse_cmap(self):
        cmap = self._table("cmap")
        count = u16(cmap, 2)
        chosen = None
        for i in range(count):
            platform = u16(cmap, 4 + i * 8)
            encoding = u16(cmap, 6 + i * 8)
            off = u32(cmap, 8 + i * 8)
            if u16(cmap, off) == 4 and (platform, encoding) in ((3, 1), (0, 3), (0, 4)):
                chosen = off
                break
        if chosen is None:
            for i in range(count):
                off = u32(cmap, 8 + i * 8)
                if u16(cmap, off) == 4:
                    chosen = off
                    break
        if chosen is None:
            return {}
        seg_count = u16(cmap, chosen + 6) // 2
        end_off = chosen + 14
        start_off = end_off + 2 * seg_count + 2
        delta_off = start_off + 2 * seg_count
        range_off = delta_off + 2 * seg_count
        mapping = {}
        for i in range(seg_count):
            end = u16(cmap, end_off + 2 * i)
            start = u16(cmap, start_off + 2 * i)
            delta = i16(cmap, delta_off + 2 * i)
            range_offset = u16(cmap, range_off + 2 * i)
            if end == 0xFFFF and start == 0xFFFF:
                continue
            for code in range(start, end + 1):
                if range_offset == 0:
                    glyph = (code + delta) % 65536
                else:
                    addr = range_off + 2 * i + range_offset + 2 * (code - start)
                    glyph = u16(cmap, addr)
                    if glyph != 0:
                        glyph = (glyph + delta) % 65536
                if glyph:
                    mapping[code] = glyph
        return mapping

    def glyph_index(self, char):
        return self.cmap.get(ord(char), 0)

    def advance(self, gid):
        if gid < len(self.advances):
            return self.advances[gid]
        return self.advances[-1]

    def outline(self, gid):
        """A glyph's contours: list of [(x, y, on_curve), ...], font units."""
        if gid in self._outline_cache:
            return self._outline_cache[gid]
        if gid >= self.num_glyphs or self.loca[gid] == self.loca[gid + 1]:
            self._outline_cache[gid] = []
            return []
        off = self.glyf_off + self.loca[gid]
        data = self.data
        n_contours = i16(data, off)
        if n_contours >= 0:
            contours = self._simple_outline(off, n_contours)
        else:
            contours = self._composite_outline(off)
        self._outline_cache[gid] = contours
        return contours

    def _simple_outline(self, off, n_contours):
        data = self.data
        end_pts = [u16(data, off + 10 + 2 * i) for i in range(n_contours)]
        instr_len = u16(data, off + 10 + 2 * n_contours)
        pos = off + 10 + 2 * n_contours + 2 + instr_len
        total = end_pts[-1] + 1 if n_contours else 0
        flags = []
        while len(flags) < total:
            flag = data[pos]
            pos += 1
            flags.append(flag)
            if flag & 8:
                repeat = data[pos]
                pos += 1
                flags.extend([flag] * repeat)
        xs = []
        x = 0
        for flag in flags:
            if flag & 2:
                step = data[pos]
                pos += 1
                x += step if flag & 16 else -step
            elif not flag & 16:
                x += i16(data, pos)
                pos += 2
            xs.append(x)
        ys = []
        y = 0
        for flag in flags:
            if flag & 4:
                step = data[pos]
                pos += 1
                y += step if flag & 32 else -step
            elif not flag & 32:
                y += i16(data, pos)
                pos += 2
            ys.append(y)
        points = [(xs[i], ys[i], bool(flags[i] & 1)) for i in range(total)]
        contours = []
        start = 0
        for end in end_pts:
            contours.append(points[start:end + 1])
            start = end + 1
        return contours

    def _composite_outline(self, off):
        data = self.data
        pos = off + 10
        contours = []
        while True:
            flags = u16(data, pos)
            gid = u16(data, pos + 2)
            pos += 4
            if flags & 1:  # arguments are words
                arg1 = i16(data, pos)
                arg2 = i16(data, pos + 2)
                pos += 4
            else:
                arg1 = data[pos]
                arg2 = data[pos + 1]
                pos += 2
                if flags & 2:  # arguments are x/y offsets
                    if arg1 >= 128:
                        arg1 -= 256
                    if arg2 >= 128:
                        arg2 -= 256
            dx, dy = arg1, arg2
            sx = sy = 1.0
            if flags & 8:  # one scale
                s = i16(data, pos) / 16384.0
                pos += 2
                sx = sy = s
            elif flags & 0x40:  # separate x/y scales
                sx = i16(data, pos) / 16384.0
                sy = i16(data, pos + 2) / 16384.0
                pos += 4
            elif flags & 0x80:  # two-by-two matrix: keep the scales
                sx = i16(data, pos) / 16384.0
                sy = i16(data, pos + 6) / 16384.0
                pos += 8
            for contour in self.outline(gid):
                contours.append([
                    (int(round(x * sx)) + dx, int(round(y * sy)) + dy, on)
                    for (x, y, on) in contour
                ])
            if not flags & 0x20:  # no more components
                break
        return contours


# --------------------------------------------------------------------------
# Outline flattening and supersampled rasterisation.
# --------------------------------------------------------------------------

def contour_segments(contour, steps=10):
    """Flatten one contour to straight segments (x0, y0, x1, y1), font units.

    Quadratic off-curve points are subdivided; an off-curve point followed
    by another off-curve point implies an on-curve midpoint between them.
    """
    if not contour:
        return []
    if contour[0][2]:
        start = contour[0]
        rest = contour[1:]
    elif contour[-1][2]:
        start = contour[-1]
        rest = contour
    else:
        start = ((contour[-1][0] + contour[0][0]) / 2,
                 (contour[-1][1] + contour[0][1]) / 2, True)
        rest = contour
    items = rest + [start]
    segments = []
    cur = (start[0], start[1])
    i = 0
    while i < len(items):
        point = items[i]
        if point[2]:
            segments.append((cur[0], cur[1], point[0], point[1]))
            cur = (point[0], point[1])
            i += 1
        else:
            if i + 1 < len(items):
                nxt = items[i + 1]
                if nxt[2]:
                    end = (nxt[0], nxt[1])
                    i += 2
                else:
                    end = ((point[0] + nxt[0]) / 2, (point[1] + nxt[1]) / 2)
                    i += 1
            else:
                end = (start[0], start[1])
                i += 1
            px, py = point[0], point[1]
            x0, y0 = cur
            x1, y1 = end
            prev = (x0, y0)
            for step in range(1, steps + 1):
                t = step / steps
                mt = 1 - t
                x = mt * mt * x0 + 2 * mt * t * px + t * t * x1
                y = mt * mt * y0 + 2 * mt * t * py + t * t * y1
                segments.append((prev[0], prev[1], x, y))
                prev = (x, y)
            cur = end
    return segments


SS = 4  # supersampling factor per axis for smooth glyph edges


def render_glyph(font, gid, size_px):
    """Render one glyph to a coverage bitmap.

    Returns (width, height, x_off, y_off, alpha_bytes) where alpha is 0-255
    per pixel, or None for an empty glyph. x_off/y_off are the bitmap's
    origin in pixel space, with the glyph baseline at y = 0.
    """
    contours = font.outline(gid)
    if not contours:
        return None
    scale = size_px / font.units
    raw = []
    min_x = min_y = float("inf")
    max_x = max_y = float("-inf")
    for contour in contours:
        for (x0, y0, x1, y1) in contour_segments(contour):
            ax0, ay0 = x0 * scale, -y0 * scale
            ax1, ay1 = x1 * scale, -y1 * scale
            raw.append((ax0, ay0, ax1, ay1))
            min_x = min(min_x, ax0, ax1)
            max_x = max(max_x, ax0, ax1)
            min_y = min(min_y, ay0, ay1)
            max_y = max(max_y, ay0, ay1)
    if not raw or min_x == float("inf"):
        return None
    x_off = int(min_x // 1)
    y_off = int(min_y // 1)
    width = int(max_x // 1) - x_off + 1
    height = int(max_y // 1) - y_off + 1
    if width <= 0 or height <= 0:
        return None
    cover = [[0.0] * width for _ in range(height)]
    rows = height * SS
    for j in range(rows):
        y = y_off + (j + 0.5) / SS
        events = []
        for (x0, y0, x1, y1) in raw:
            if (y0 <= y < y1) or (y1 <= y < y0):
                x = x0 + (y - y0) * (x1 - x0) / (y1 - y0)
                events.append((x, 1 if y1 > y0 else -1))
        if not events:
            continue
        events.sort()
        winding = 0
        row = j // SS
        for k in range(len(events) - 1):
            winding += events[k][1]
            if winding == 0:
                continue
            xa, xb = events[k][0], events[k + 1][0]
            if xb <= xa:
                continue
            col0 = max(0, int(xa // 1) - x_off)
            col1 = min(width - 1, int(xb // 1) - x_off)
            for col in range(col0, col1 + 1):
                left = max(xa, x_off + col)
                right = min(xb, x_off + col + 1)
                if right > left:
                    cover[row][col] += (right - left) / SS
    alpha = bytearray(width * height)
    for r in range(height):
        for c in range(width):
            value = cover[r][c]
            if value > 0:
                alpha[r * width + c] = 255 if value >= 1 else int(value * 255)
    return (width, height, x_off, y_off, bytes(alpha))


class Typesetter:
    """Caches rendered glyphs and measures/draws text for one font."""

    def __init__(self, font):
        self.font = font
        self.cache = {}

    def glyph(self, char, size_px):
        key = (char, size_px)
        bitmap = self.cache.get(key)
        if bitmap is None:
            gid = self.font.glyph_index(char)
            bitmap = render_glyph(self.font, gid, size_px)
            self.cache[key] = bitmap
        return bitmap

    def advance_px(self, char, size_px):
        gid = self.font.glyph_index(char)
        return self.font.advance(gid) * size_px / self.font.units

    def text_width(self, text, size_px):
        return sum(self.advance_px(ch, size_px) for ch in text)

    def wrap(self, text, size_px, max_width):
        """Greedy word wrap; returns a list of lines."""
        lines = []
        for paragraph in text.split("\n"):
            words = paragraph.split(" ")
            current = ""
            for word in words:
                trial = (current + " " + word).strip()
                if not current or self.text_width(trial, size_px) <= max_width:
                    current = trial
                else:
                    lines.append(current)
                    current = word
            if current:
                lines.append(current)
        return lines


# --------------------------------------------------------------------------
# Canvas: an RGB pixel buffer with text and shape drawing.
# --------------------------------------------------------------------------

class Canvas:
    def __init__(self, width, height, background):
        self.w = width
        self.h = height
        self.px = bytearray(background) * (width * height)

    def fill_rect(self, x, y, w, h, color):
        x0 = max(0, int(x))
        y0 = max(0, int(y))
        x1 = min(self.w, int(x + w))
        y1 = min(self.h, int(y + h))
        if x1 <= x0 or y1 <= y0:
            return
        r, g, b = color
        for row in range(y0, y1):
            base = (row * self.w + x0) * 3
            for col in range(x0, x1):
                i = base + (col - x0) * 3
                self.px[i] = r
                self.px[i + 1] = g
                self.px[i + 2] = b

    def blit(self, bitmap, x, y, color):
        """Draw a glyph coverage bitmap with its top-left at (x, y)."""
        if bitmap is None:
            return
        width, height, _x_off, _y_off, alpha = bitmap
        r, g, b = color
        for row in range(height):
            py = y + row
            if py < 0 or py >= self.h:
                continue
            for col in range(width):
                a = alpha[row * width + col]
                if a == 0:
                    continue
                px = x + col
                if px < 0 or px >= self.w:
                    continue
                i = (py * self.w + px) * 3
                if a == 255:
                    self.px[i] = r
                    self.px[i + 1] = g
                    self.px[i + 2] = b
                else:
                    self.px[i] = (r * a + self.px[i] * (255 - a)) // 255
                    self.px[i + 1] = (g * a + self.px[i + 1] * (255 - a)) // 255
                    self.px[i + 2] = (b * a + self.px[i + 2] * (255 - a)) // 255

    def draw_text(self, setter, size, text, x, y_baseline, color):
        """Draw one line; y_baseline is the text baseline. Returns width."""
        cursor = x
        for ch in text:
            bitmap = setter.glyph(ch, size)
            if bitmap is not None:
                width, _height, x_off, y_off, _alpha = bitmap
                self.blit(bitmap, int(cursor) + x_off, int(y_baseline) + y_off, color)
            cursor += setter.advance_px(ch, size)
        return cursor - x

    def draw_centered(self, setter, size, text, cx, y_baseline, color):
        width = setter.text_width(text, size)
        self.draw_text(setter, size, text, cx - width / 2, y_baseline, color)
        return width

    def draw_wrapped(self, setter, size, text, x, y_baseline, max_width,
                     color, leading):
        """Draw wrapped text; returns the baseline of the line after last."""
        y = y_baseline
        for line in setter.wrap(text, size, max_width):
            self.draw_text(setter, size, line, x, y, color)
            y += leading
        return y

    def hline(self, x, y, w, color, thickness=1):
        self.fill_rect(x, y, w, thickness, color)

    def vline(self, x, y, h, color, thickness=1):
        self.fill_rect(x, y, thickness, h, color)


# --------------------------------------------------------------------------
# Palette.
# --------------------------------------------------------------------------

PAPER = (247, 243, 234)
INK = (22, 22, 22)
RED = (176, 32, 32)
GRAY = (112, 106, 94)
RULE = (196, 186, 170)
PANEL_BG = (252, 250, 244)
BAND = (28, 32, 40)
BAND_TEXT = (238, 234, 224)
BAR = (46, 64, 84)
BAR_HI = (176, 32, 32)

PAGE_W = 1024
PAGE_H = 1760
MARGIN = 48
CONTENT_W = PAGE_W - 2 * MARGIN


# --------------------------------------------------------------------------
# Layout helpers.
# --------------------------------------------------------------------------

def draw_panel(canvas, sans, serif, x, y, width, kicker, headline,
               body, head_size=27, body_size=17, head_leading=33,
               body_leading=24):
    """A news panel: red kicker, serif headline, sans body. Returns bottom y."""
    canvas.draw_text(sans, 16, kicker, x, y + 16, RED)
    y += 30
    y = canvas.draw_wrapped(serif, head_size, headline, x, y + head_size,
                            width, INK, head_leading)
    y += 6
    y = canvas.draw_wrapped(sans, body_size, body, x, y + body_size,
                            width, INK, body_leading)
    return y


def draw_bar_chart(canvas, sans, x, y, width, title, rows, note):
    """Simple horizontal bar chart. rows: [(label, value, max_value, hi)]."""
    canvas.draw_text(sans, 17, title, x, y + 17, INK)
    y += 30
    bar_max_w = width - 150
    for (label, value, top, hi) in rows:
        canvas.draw_text(sans, 16, label, x, y + 15, INK)
        bar_w = max(6, int(bar_max_w * value / top))
        canvas.fill_rect(x + 150, y, bar_w, 16, BAR_HI if hi else BAR)
        canvas.draw_text(sans, 16, "%d%%" % value, x + 150 + bar_w + 8,
                         y + 15, INK)
        y += 30
    y += 2
    canvas.draw_wrapped(sans, 14, note, x, y + 14, width, GRAY, 19)
    return y + 24


# --------------------------------------------------------------------------
# The day's news (Reuters-anchored, 27 November 2026).
# --------------------------------------------------------------------------

LEAD_KICKER = "TARIFFS  —  WASHINGTON"
LEAD_HEADLINE = "Trump unveils new tariffs on 14 trading partners"
LEAD_BODY = (
    "The United States proposed new tariffs on 14 major trading partners "
    "on Thursday, aiming at what Washington calls \"structural industrial "
    "overcapacity\". China faces the highest rate, 20%, which could rise "
    "to 40% if the US-China trade truce lapsing on 10 January is not "
    "extended. India would pay 17% with a deal or 25% without one; "
    "Vietnam 20% or 35%. A cap of 18% applies to Cambodia, Indonesia, "
    "Malaysia, Thailand and Bangladesh, while Japan, South Korea, Taiwan, "
    "the EU and Switzerland face 15%, MFN duties included. A public "
    "hearing is set for 25 January; the tariffs are not yet in force. "
    "European and Asian markets were little moved on Thursday."
)

CHART_TITLE = "PROPOSED US TARIFF RATES"
CHART_ROWS = [
    ("China", 20, 40, True),
    ("India", 25, 40, False),
    ("Vietnam", 35, 40, False),
    ("SE Asia cap", 18, 40, False),
    ("Japan/Korea/EU", 15, 40, False),
]
CHART_NOTE = (
    "Higher figure applies without a deal. China could reach 40% if the "
    "10 January truce lapses. Japan, South Korea, Taiwan, the EU and "
    "Switzerland at 15%."
)

IAEA_BODY = (
    "The UN nuclear agency is working with Russia and Ukraine on a new "
    "local ceasefire at the Zaporizhzhia plant, after it lost external "
    "power for the 28th time since the conflict began. Both outside power "
    "lines are down; diesel generators are keeping the Russian-held plant "
    "running."
)

DUTERTE_BODY = (
    "Former Philippine president Rodrigo Duterte, 81, goes on trial at the "
    "International Criminal Court on Monday over alleged crimes against "
    "humanity in his six-year drugs crackdown: 85 killings and two "
    "attempted killings from 2011 to 2018, including his time as Davao "
    "mayor. He is expected to enter a plea on Monday."
)

G20_BODY = (
    "President Trump said on Thursday he does not know whether Vladimir "
    "Putin will attend the G20 summit in Florida on 14-15 December, but "
    "that he would be welcome if he chose to come. Trump added some would "
    "not like it, and doubted Putin would come."
)

GULF_BODY = (
    "Iran has fired more than 7,000 missiles and drones at Gulf states "
    "since February, the GCC secretary-general told the UN Security "
    "Council. A Houthi drone struck Riyadh's tallest tower for the second "
    "time in a week, injuring at least 11 people, while the Qatar Grand "
    "Prix goes ahead this weekend."
)

ALSO_TODAY = [
    "Macy's Thanksgiving parade postponed for the first time in 100 years; rescheduled for Saturday 28 Nov.",
    "UK car output up 4.8% in October to 64,141 units, led by a Jaguar Land Rover recovery.",
    "Japan Tobacco shares up 2% on Imperial Brands takeover talk; Altria weighs a full cash offer.",
    "EU leaders discuss the seven-year budget and Ukraine funding, chasing a December deal.",
]


# --------------------------------------------------------------------------
# Page assembly.
# --------------------------------------------------------------------------

def build_page():
    here = os.path.dirname(os.path.abspath(__file__))
    sans = Typesetter(Font(os.path.join(here, "fonts", "DejaVuSans.ttf")))
    sans_bold = Typesetter(Font(os.path.join(here, "fonts", "DejaVuSans-Bold.ttf")))
    serif_bold = Typesetter(Font(os.path.join(here, "fonts", "DejaVuSerif-Bold.ttf")))

    page = Canvas(PAGE_W, PAGE_H, PAPER)
    cx = PAGE_W // 2

    # Masthead.
    page.draw_centered(serif_bold, 62, "THE WORLD IN ONE DAY", cx, 96, INK)
    page.draw_centered(sans_bold, 24, "FRIDAY, 27 NOVEMBER 2026", cx, 138, INK)
    page.draw_centered(sans, 17, "The day's news, in one picture",
                       cx, 168, GRAY)
    page.fill_rect(MARGIN, 186, CONTENT_W, 4, RED)
    page.fill_rect(MARGIN, 196, CONTENT_W, 1, INK)

    # Lead story.
    y = 214
    page.draw_text(sans_bold, 19, LEAD_KICKER, MARGIN, y + 19, RED)
    y += 34
    y = page.draw_wrapped(serif_bold, 46, LEAD_HEADLINE, MARGIN, y + 46,
                          CONTENT_W, INK, 54)
    y += 14
    lead_top = y
    left_w = 560
    chart_x = MARGIN + left_w + 38
    chart_w = CONTENT_W - left_w - 38
    body_end = page.draw_wrapped(sans, 19, LEAD_BODY, MARGIN, y + 19,
                                 left_w, INK, 27)
    chart_bottom = draw_bar_chart(page, sans_bold, chart_x, lead_top - 4,
                                  chart_w, CHART_TITLE, CHART_ROWS, CHART_NOTE)
    lead_bottom = max(body_end, chart_bottom)
    page.fill_rect(MARGIN, lead_bottom + 18, CONTENT_W, 1, RULE)

    # Row one: IAEA and Duterte.
    row_y = lead_bottom + 44
    col_w = (CONTENT_W - 38) // 2
    left_end = draw_panel(page, sans_bold, serif_bold, MARGIN, row_y, col_w,
                          "NUCLEAR  —  UKRAINE",
                          "IAEA seeks local truce to restore power at Zaporizhzhia",
                          IAEA_BODY)
    right_end = draw_panel(page, sans_bold, serif_bold,
                           MARGIN + col_w + 38, row_y, col_w,
                           "THE HAGUE  —  PHILIPPINES",
                           "Duterte trial opens on Monday at the ICC",
                           DUTERTE_BODY)
    row_bottom = max(left_end, right_end)
    page.fill_rect(MARGIN, row_bottom + 20, CONTENT_W, 1, RULE)

    # Row two: G20 and the Gulf war.
    row2_y = row_bottom + 46
    left_end = draw_panel(page, sans_bold, serif_bold, MARGIN, row2_y, col_w,
                          "DIPLOMACY  —  FLORIDA",
                          "Trump: Putin welcome at G20 in Florida",
                          G20_BODY)
    right_end = draw_panel(page, sans_bold, serif_bold,
                           MARGIN + col_w + 38, row2_y, col_w,
                           "GULF  —  WAR",
                           "Gulf war widens as Houthis hit Riyadh tower again",
                           GULF_BODY)
    row2_bottom = max(left_end, right_end)

    # Also-today band.
    band_y = row2_bottom + 34
    band_h = 148
    page.fill_rect(MARGIN, band_y, CONTENT_W, band_h, BAND)
    page.draw_text(sans_bold, 17, "ALSO TODAY", MARGIN + 20, band_y + 34, BAND_TEXT)
    item_y = band_y + 58
    item_w = (CONTENT_W - 60) // 2
    for i, item in enumerate(ALSO_TODAY):
        col = i % 2
        row = i // 2
        ix = MARGIN + 20 + col * (item_w + 20)
        iy = item_y + row * 44
        page.fill_rect(ix, iy - 5, 8, 8, RED)
        page.draw_wrapped(sans, 15, item, ix + 18, iy + 11, item_w - 18,
                          BAND_TEXT, 20)

    # Footer.
    page.draw_centered(sans, 15,
                       "All stories first reported 27 November 2026  |  Sources: Reuters",
                       cx, band_y + band_h + 34, GRAY)
    return page


def main():
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "out")
    os.makedirs(out_dir, exist_ok=True)
    page = build_page()
    write_png(os.path.join(out_dir, "entry.png"), page.w, page.h, page.px)


if __name__ == "__main__":
    main()
