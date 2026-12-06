#!/usr/bin/env python3
"""Generate the static Light/Dark SVG assets for KraHsu's GitHub profile README.

Design DNA aligned with KraHsu.github.io (ThoughtLite / Catppuccin Latte & Mocha):
  - Transparent backgrounds so folded paper, ridge creases, and the 枢 seal rise directly
    out of GitHub's own light (#ffffff) / dark (#0d1117) page canvas.
  - Exact Schenk & Guest (2013) Miura-ori rigid-fold geometry and alpha lighting model.
  - Exact Noto Serif vector outlines for display copy so the single inverse block around
    "structure" never shifts across operating systems.
  - Double-outline 枢 seal from scripts/seal-paths.json.

Dependency-free (Python 3 standard library only):
    python3 scripts/generate-assets.py
"""

from __future__ import annotations

import argparse
import json
import math
import struct
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT / "assets"
SEAL_PATHS = Path(__file__).resolve().parent / "seal-paths.json"

DEFAULT_FONT_BOLD = "/usr/share/fonts/noto/NotoSerif-Bold.ttf"
DEFAULT_FONT_ITALIC = "/usr/share/fonts/noto/NotoSerif-Italic.ttf"

# Catppuccin Latte (light) & Mocha (dark) tokens matching KraHsu.github.io/src/styles.css
THEMES = {
    "light": {
        "primary": "#4c4f69",
        "secondary": "#6c6f85",
        "weak": "#9ca0b0",
        "paper": "#eff1f5",
        "accent": "#40a02b",
        "link": "#209fb5",
        "sheet": "#4c4f69",
    },
    "dark": {
        "primary": "#cdd6f4",
        "secondary": "#a6adc8",
        "weak": "#6c7086",
        "paper": "#1e1e2e",
        "accent": "#a6e3a1",
        "link": "#74c7ec",
        "sheet": "#6c7086",
    },
}

MONO_STACK = "ui-monospace, 'Maple Mono NF CN', 'SFMono-Regular', Menlo, Consolas, Monaco, monospace"


# ---------------------------------------------------------------------------
# TrueType (glyf) outline extractor (stdlib only)
# ---------------------------------------------------------------------------

def _u16(b: bytes, o: int) -> int:
    return struct.unpack_from(">H", b, o)[0]


def _i16(b: bytes, o: int) -> int:
    return struct.unpack_from(">h", b, o)[0]


def _u32(b: bytes, o: int) -> int:
    return struct.unpack_from(">I", b, o)[0]


class TrueTypeFont:
    """Minimal TrueType outline & metric reader for SVG <path> generation."""

    def __init__(self, path: str | Path):
        self.data = Path(path).read_bytes()
        ntables = _u16(self.data, 4)
        self.tables: dict[str, tuple[int, int]] = {}
        for i in range(ntables):
            rec = 12 + 16 * i
            tag = self.data[rec : rec + 4].decode("latin-1")
            self.tables[tag] = (_u32(self.data, rec + 8), _u32(self.data, rec + 12))

        head_off = self.tables["head"][0]
        self.units_per_em = _u16(self.data, head_off + 18)
        self.loca_format = _i16(self.data, head_off + 50)

        hhea_off = self.tables["hhea"][0]
        self.ascender = _i16(self.data, hhea_off + 4)
        self.descender = _i16(self.data, hhea_off + 6)
        self.num_hmetrics = _u16(self.data, hhea_off + 34)

        maxp_off = self.tables["maxp"][0]
        self.num_glyphs = _u16(self.data, maxp_off + 4)

        self._loca = self._parse_loca()
        self._hmtx = self._parse_hmtx()
        self._cmap_subtables = self._parse_cmap_headers()

    def _parse_loca(self) -> list[int]:
        off = self.tables["loca"][0]
        n = self.num_glyphs + 1
        if self.loca_format == 0:
            return [_u16(self.data, off + 2 * i) * 2 for i in range(n)]
        return [_u32(self.data, off + 4 * i) for i in range(n)]

    def _parse_hmtx(self) -> list[tuple[int, int]]:
        off = self.tables["hmtx"][0]
        out: list[tuple[int, int]] = []
        last_adv = 0
        for i in range(self.num_hmetrics):
            adv = _u16(self.data, off + 4 * i)
            lsb = _i16(self.data, off + 4 * i + 2)
            out.append((adv, lsb))
            last_adv = adv
        extra_off = off + 4 * self.num_hmetrics
        for i in range(self.num_glyphs - self.num_hmetrics):
            lsb = _i16(self.data, extra_off + 2 * i)
            out.append((last_adv, lsb))
        return out

    def _parse_cmap_headers(self) -> list[int]:
        cmap_off = self.tables["cmap"][0]
        n = _u16(self.data, cmap_off + 2)
        subtables = []
        for i in range(n):
            _pid, _eid, sub_off = struct.unpack_from(">HHI", self.data, cmap_off + 4 + 8 * i)
            st = cmap_off + sub_off
            fmt = _u16(self.data, st)
            if fmt in (4, 12):
                subtables.append((fmt, st))
        # Prefer format 12 over format 4
        subtables.sort(key=lambda item: -item[0])
        return [st for _, st in subtables]

    def glyph_id(self, ch: str) -> int:
        cp = ord(ch)
        for st in self._cmap_subtables:
            fmt = _u16(self.data, st)
            if fmt == 12:
                groups = _u32(self.data, st + 12)
                for g in range(groups):
                    start, end, gid = struct.unpack_from(">III", self.data, st + 16 + 12 * g)
                    if start <= cp <= end:
                        return gid + (cp - start)
            elif fmt == 4 and cp <= 0xFFFF:
                seg_x2 = _u16(self.data, st + 6)
                ends = st + 14
                starts = ends + seg_x2 + 2
                deltas = starts + seg_x2
                ranges = deltas + seg_x2
                for s in range(seg_x2 // 2):
                    end = _u16(self.data, ends + 2 * s)
                    start = _u16(self.data, starts + 2 * s)
                    if start <= cp <= end:
                        delta = _i16(self.data, deltas + 2 * s)
                        ro = _u16(self.data, ranges + 2 * s)
                        if ro == 0:
                            return (cp + delta) & 0xFFFF
                        gid_off = ranges + 2 * s + ro + 2 * (cp - start)
                        gid = _u16(self.data, gid_off)
                        return (gid + delta) & 0xFFFF if gid else 0
        return 0

    def advance(self, gid: int) -> int:
        return self._hmtx[gid][0]

    def glyph_contours(self, gid: int) -> list[list[tuple[float, float, bool]]]:
        """Return list of contours, each a list of (x, y, on_curve) in font units."""
        glyf_off = self.tables["glyf"][0]
        start = self._loca[gid]
        end = self._loca[gid + 1]
        if start == end:
            return []
        o = glyf_off + start
        n_contours = _i16(self.data, o)
        o += 10  # skip n_contours + bbox (4 x i16)

        if n_contours >= 0:
            end_pts = [_u16(self.data, o + 2 * i) for i in range(n_contours)]
            o += 2 * n_contours
            inst_len = _u16(self.data, o)
            o += 2 + inst_len
            n_pts = end_pts[-1] + 1 if end_pts else 0

            flags: list[int] = []
            while len(flags) < n_pts:
                fl = self.data[o]
                o += 1
                flags.append(fl)
                if fl & 0x08:  # repeat
                    rep = self.data[o]
                    o += 1
                    flags.extend([fl] * rep)

            xs: list[int] = []
            x = 0
            for fl in flags:
                if fl & 0x02:  # 1-byte delta
                    dx = self.data[o]
                    o += 1
                    x += dx if (fl & 0x10) else -dx
                elif not (fl & 0x10):  # 2-byte signed delta
                    x += _i16(self.data, o)
                    o += 2
                xs.append(x)

            ys: list[int] = []
            y = 0
            for fl in flags:
                if fl & 0x04:  # 1-byte delta
                    dy = self.data[o]
                    o += 1
                    y += dy if (fl & 0x20) else -dy
                elif not (fl & 0x20):  # 2-byte signed delta
                    y += _i16(self.data, o)
                    o += 2
                ys.append(y)

            contours: list[list[tuple[float, float, bool]]] = []
            p0 = 0
            for ep in end_pts:
                contours.append([(float(xs[i]), float(ys[i]), bool(flags[i] & 1)) for i in range(p0, ep + 1)])
                p0 = ep + 1
            return contours

        # Composite glyph
        contours = []
        while True:
            fl = _u16(self.data, o)
            cgid = _u16(self.data, o + 2)
            o += 4
            if fl & 0x0001:  # ARG_1_AND_2_ARE_WORDS
                a1, a2 = _i16(self.data, o), _i16(self.data, o + 2)
                o += 4
            else:
                a1, a2 = struct.unpack_from(">bb", self.data, o)
                o += 2
            dx, dy = (float(a1), float(a2)) if (fl & 0x0002) else (0.0, 0.0)
            m00, m01, m10, m11 = 1.0, 0.0, 0.0, 1.0
            if fl & 0x0008:  # WE_HAVE_A_SCALE
                s = _i16(self.data, o) / 16384.0
                o += 2
                m00 = m11 = s
            elif fl & 0x0040:  # WE_HAVE_AN_X_AND_Y_SCALE
                m00 = _i16(self.data, o) / 16384.0
                m11 = _i16(self.data, o + 2) / 16384.0
                o += 4
            elif fl & 0x0080:  # WE_HAVE_A_TWO_BY_TWO
                m00 = _i16(self.data, o) / 16384.0
                m01 = _i16(self.data, o + 2) / 16384.0
                m10 = _i16(self.data, o + 4) / 16384.0
                m11 = _i16(self.data, o + 6) / 16384.0
                o += 8
            for c in self.glyph_contours(cgid):
                contours.append([(m00 * x + m01 * y + dx, m10 * x + m11 * y + dy, on) for x, y, on in c])
            if not (fl & 0x0020):  # MORE_COMPONENTS
                break
        return contours

    def layout_text(
        self,
        text: str,
        size: float,
        x0: float,
        baseline_y: float,
        tracking: float = 0.0,
    ) -> tuple[str, tuple[float, float, float, float], float]:
        """Convert text into a single SVG path string + ink bbox (x0, y0, x1, y1) + end_x."""
        scale = size / self.units_per_em
        cursor = x0
        cmds: list[str] = []
        min_x = float("inf")
        min_y = float("inf")
        max_x = float("-inf")
        max_y = float("-inf")

        def pt(fx: float, fy: float) -> tuple[float, float]:
            sx = cursor + fx * scale
            sy = baseline_y - fy * scale
            nonlocal min_x, min_y, max_x, max_y
            if sx < min_x:
                min_x = sx
            if sx > max_x:
                max_x = sx
            if sy < min_y:
                min_y = sy
            if sy > max_y:
                max_y = sy
            return sx, sy

        def fmt(v: float) -> str:
            s = f"{v:.2f}".rstrip("0").rstrip(".")
            return "0" if s == "-0" else s

        for idx, ch in enumerate(text):
            gid = self.glyph_id(ch)
            for contour in self.glyph_contours(gid):
                n = len(contour)
                if n == 0:
                    continue
                # Find starting on-curve point (or implicit midpoint)
                start_idx = next((i for i, p in enumerate(contour) if p[2]), None)
                if start_idx is not None:
                    pts = contour[start_idx:] + contour[:start_idx]
                    sx, sy = pt(pts[0][0], pts[0][1])
                    cmds.append(f"M{fmt(sx)} {fmt(sy)}")
                    i = 1
                    while i < n:
                        x1, y1, on1 = pts[i]
                        if on1:
                            lx, ly = pt(x1, y1)
                            cmds.append(f"L{fmt(lx)} {fmt(ly)}")
                            i += 1
                        else:
                            if i + 1 < n:
                                x2, y2, on2 = pts[i + 1]
                                if on2:
                                    cx, cy = pt(x1, y1)
                                    ex, ey = pt(x2, y2)
                                    cmds.append(f"Q{fmt(cx)} {fmt(cy)} {fmt(ex)} {fmt(ey)}")
                                    i += 2
                                else:
                                    cx, cy = pt(x1, y1)
                                    ex, ey = pt((x1 + x2) / 2.0, (y1 + y2) / 2.0)
                                    cmds.append(f"Q{fmt(cx)} {fmt(cy)} {fmt(ex)} {fmt(ey)}")
                                    i += 1
                            else:
                                # Last point is off-curve; closes back to pts[0]
                                cx, cy = pt(x1, y1)
                                ex, ey = pt(pts[0][0], pts[0][1])
                                cmds.append(f"Q{fmt(cx)} {fmt(cy)} {fmt(ex)} {fmt(ey)}")
                                i += 1
                    cmds.append("Z")
                else:
                    # All off-curve points
                    mx = (contour[-1][0] + contour[0][0]) / 2.0
                    my = (contour[-1][1] + contour[0][1]) / 2.0
                    sx, sy = pt(mx, my)
                    cmds.append(f"M{fmt(sx)} {fmt(sy)}")
                    for i in range(n):
                        x1, y1, _ = contour[i]
                        x2, y2, _ = contour[(i + 1) % n]
                        cx, cy = pt(x1, y1)
                        ex, ey = pt((x1 + x2) / 2.0, (y1 + y2) / 2.0)
                        cmds.append(f"Q{fmt(cx)} {fmt(cy)} {fmt(ex)} {fmt(ey)}")
                    cmds.append("Z")

            cursor += self.advance(gid) * scale
            if idx < len(text) - 1:
                cursor += tracking

        if min_x == float("inf"):
            bbox = (x0, baseline_y, cursor, baseline_y)
        else:
            bbox = (min_x, min_y, max_x, max_y)
        return "".join(cmds), bbox, cursor


# ---------------------------------------------------------------------------
# Miura-ori geometry & blind-emboss lighting (from KraHsu.github.io/src/concept)
# ---------------------------------------------------------------------------

RAW_LIGHT = (-0.45, -0.55, 0.70)
_LIGHT_LEN = math.sqrt(sum(v * v for v in RAW_LIGHT))
LIGHT = tuple(v / _LIGHT_LEN for v in RAW_LIGHT)

CAPS = {
    "hero": {"light": 0.16, "dark": 0.30},
    "ridge": {"light": 0.04, "dark": 0.09},
}
GAIN = {
    "hero": {"light": 0.32, "dark": 0.62},
    "ridge": {"light": 0.60, "dark": 1.20},
}

EDGE, VALLEY, MOUNTAIN = 0, 1, 2


def relative_shade(n: tuple[float, float, float]) -> float:
    return n[0] * LIGHT[0] + n[1] * LIGHT[1] + n[2] * LIGHT[2] - LIGHT[2]


def shade_alpha(delta: float, mode: str, kind: str) -> float:
    a = delta * GAIN[kind][mode] if mode == "dark" else -delta * GAIN[kind][mode]
    return min(CAPS[kind][mode], max(0.0, a))


def ridge_shading(theta_deg: float = 15.0) -> dict[str, dict[str, float]]:
    half = math.radians(theta_deg / 2.0)
    up = (0.0, -math.sin(half), math.cos(half))
    down = (0.0, math.sin(half), math.cos(half))
    d_up = relative_shade(up)
    d_down = relative_shade(down)
    return {
        "light": {
            "upper": shade_alpha(d_up, "light", "ridge"),
            "lower": shade_alpha(d_down, "light", "ridge"),
        },
        "dark": {
            "upper": shade_alpha(d_up, "dark", "ridge"),
            "lower": shade_alpha(d_down, "dark", "ridge"),
        },
    }


def _sub(p, q):
    return (p[0] - q[0], p[1] - q[1], p[2] - q[2])


def _cross(u, v):
    return (
        u[1] * v[2] - u[2] * v[1],
        u[2] * v[0] - u[0] * v[2],
        u[0] * v[1] - u[1] * v[0],
    )


def _dot(u, v):
    return u[0] * v[0] + u[1] * v[1] + u[2] * v[2]


def _norm(v):
    l = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]) or 1.0
    return (v[0] / l, v[1] / l, v[2] / l)


def miura_dims(theta_deg: float, a: float, b: float, gamma_deg: float):
    t = math.radians(theta_deg)
    g = math.radians(gamma_deg)
    sin_t, cos_t = math.sin(t), math.cos(t)
    tan_g, sin_g = math.tan(g), math.sin(g)
    root = math.sqrt(1.0 + cos_t * cos_t * tan_g * tan_g)
    return (
        a * sin_t * sin_g,
        (b * cos_t * tan_g) / root,
        a * math.sqrt(1.0 - sin_t * sin_t * sin_g * sin_g),
        b / root,
    )


def build_miura_svg_elements(
    mode: str,
    cx: float,
    cy: float,
    stage_w: float,
    stage_h: float,
    m_rows: int = 7,
    n_cols: int = 10,
    theta_deg: float = 68.0,
) -> tuple[list[str], list[str]]:
    """Project a Miura-ori folded sheet into SVG polygons (shaded facets) + architectural creases."""
    a, b, gamma = 44.0, 52.0, 68.0
    cols = n_cols + 1

    def vid(m: int, n: int) -> int:
        return m * cols + n

    facets = [
        (vid(m, n), vid(m, n + 1), vid(m + 1, n + 1), vid(m + 1, n))
        for m in range(m_rows)
        for n in range(n_cols)
    ]

    def positions(theta: float, scale: float) -> list[tuple[float, float, float]]:
        H, S, L, V = miura_dims(theta, a * scale, b * scale, gamma)
        ox = (n_cols * S) / 2.0
        oy = (m_rows * L + V) / 2.0
        oz = H / 2.0
        pts = []
        for m in range(m_rows + 1):
            for n in range(n_cols + 1):
                pts.append((n * S - ox, m * L + (n % 2) * V - oy, (m % 2) * H - oz))
        return pts

    # Classify edges at a small probe fold (matching miura.js)
    probe = positions(10.0, 1.0)

    def probe_normal(fc):
        nrm = _norm(_cross(_sub(probe[fc[1]], probe[fc[0]]), _sub(probe[fc[3]], probe[fc[0]])))
        return tuple(-v for v in nrm) if nrm[2] < 0 else nrm

    def probe_centroid(fc):
        return tuple(sum(probe[i][k] for i in fc) / 4.0 for k in range(3))

    edge_map: dict[tuple[int, int], list[int]] = {}
    for fi, fc in enumerate(facets):
        for k in range(4):
            u, v = fc[k], fc[(k + 1) % 4]
            key = (u, v) if u < v else (v, u)
            edge_map.setdefault(key, []).append(fi)

    edges: list[tuple[int, int, int]] = []
    for (u, v), flist in edge_map.items():
        if len(flist) < 2:
            edges.append((u, v, EDGE))
        else:
            f1, f2 = facets[flist[0]], facets[flist[1]]
            s = _dot(_sub(probe_centroid(f2), probe[u]), probe_normal(f1))
            edges.append((u, v, MOUNTAIN if s < 0 else VALLEY))

    # Scale to fit the target stage box
    _, S0, L0, V0 = miura_dims(theta_deg, a, b, gamma)
    sx = (stage_w * 0.98) / (n_cols * S0)
    sy = (stage_h * 0.94) / (m_rows * L0 + V0)
    scale = min(sx, sy)

    pos = positions(theta_deg, scale)
    ax, ay = math.radians(-14.0), math.radians(11.0)
    cos_x, sin_x = math.cos(ax), math.sin(ax)
    cos_y, sin_y = math.cos(ay), math.sin(ay)
    perspective = 1150.0

    rot: list[tuple[float, float, float]] = []
    scr: list[tuple[float, float, float]] = []
    for x, y, z in pos:
        y1 = y * cos_x - z * sin_x
        z1 = y * sin_x + z * cos_x
        x2 = x * cos_y + z1 * sin_y
        z2 = -x * sin_y + z1 * cos_y
        rot.append((x2, y1, z2))
        k = perspective / (perspective - z2)
        scr.append((cx + x2 * k, cy + y1 * k, z2))

    tokens = THEMES[mode]
    facet_items: list[tuple[float, str]] = []
    for fc in facets:
        p0, p1, p3 = rot[fc[0]], rot[fc[1]], rot[fc[3]]
        nrm = _norm(_cross(_sub(p1, p0), _sub(p3, p0)))
        if nrm[2] < 0:
            nrm = (-nrm[0], -nrm[1], -nrm[2])
        delta = relative_shade(nrm)
        alpha = 0.0 if (1.0 - nrm[2]) < 1e-3 else shade_alpha(delta, mode, "hero")
        # Subtle lift in dark mode / crisp blind-emboss tint in light mode
        if alpha > 0.002:
            z_avg = sum(scr[i][2] for i in fc) / 4.0
            pts_str = " ".join(f"{scr[i][0]:.1f},{scr[i][1]:.1f}" for i in fc)
            facet_items.append(
                (z_avg, f'    <polygon points="{pts_str}" fill="{tokens["sheet"]}" fill-opacity="{alpha:.3f}"/>')
            )

    # Sort back-to-front (smaller z first, since +z is towards the viewer)
    facet_items.sort(key=lambda item: item[0])
    facet_svgs = [svg for _, svg in facet_items]

    # Three-tier drafting creases matching src/concept/index.js
    edge_paths = {EDGE: [], VALLEY: [], MOUNTAIN: []}
    for u, v, etype in edges:
        x1, y1, _ = scr[u]
        x2, y2, _ = scr[v]
        edge_paths[etype].append(f"M{x1:.1f} {y1:.1f}L{x2:.1f} {y2:.1f}")

    crease_svgs = [
        f'    <path d="{"".join(edge_paths[VALLEY])}" fill="none" stroke="{tokens["weak"]}" stroke-width="0.9" stroke-opacity="0.78" stroke-dasharray="3.5 3.5" stroke-linecap="butt"/>',
        f'    <path d="{"".join(edge_paths[MOUNTAIN])}" fill="none" stroke="{tokens["secondary"]}" stroke-width="1.1" stroke-opacity="0.86" stroke-dasharray="6 2 1 2" stroke-linecap="butt"/>',
        f'    <path d="{"".join(edge_paths[EDGE])}" fill="none" stroke="{tokens["primary"]}" stroke-width="1.2" stroke-opacity="0.60" stroke-linejoin="round"/>',
    ]
    return facet_svgs, crease_svgs


# ---------------------------------------------------------------------------
# SVG Builders
# ---------------------------------------------------------------------------

def generate_hero_svg(mode: str, font_bold: TrueTypeFont, font_italic: TrueTypeFont) -> str:
    t = THEMES[mode]
    w, h = 920, 268
    left_x = 8.0

    # Display name: "Charles Hsu" (Noto Serif Bold, 48px)
    name_d, _, _ = font_bold.layout_text("Charles Hsu", 48.0, left_x, 102.0, tracking=-0.3)

    # Motto line 1: "Think in [structure]," (Noto Serif Bold, 26.5px)
    motto_size = 26.5
    line1_y = 158.0
    p1_d, _, x_after_think = font_bold.layout_text("Think in ", motto_size, left_x, line1_y)
    inv_pad_x = 5.5
    struct_x = x_after_think + inv_pad_x
    struct_d, struct_box, _ = font_bold.layout_text("structure", motto_size, struct_x, line1_y)

    # Exact bounding box for the single inverse block around "structure"
    inv_x = struct_box[0] - inv_pad_x
    inv_w = (struct_box[2] - struct_box[0]) + 2.0 * inv_pad_x
    inv_y = line1_y - motto_size * 0.80
    inv_h = motto_size * 1.00
    comma_x = inv_x + inv_w + 1.5
    comma_d, _, _ = font_bold.layout_text(",", motto_size, comma_x, line1_y)

    # Motto line 2: "act in the *loop*"
    line2_y = 195.0
    p2_d, _, x_after_the = font_bold.layout_text("act in the ", motto_size, left_x, line2_y)
    loop_d, _, _ = font_italic.layout_text("loop", motto_size, x_after_the + 0.5, line2_y)

    # Blind-emboss Miura-ori folded paper on the right (non-self-occluding angle for crisp SVG creases)
    facets, creases = build_miura_svg_elements(
        mode=mode,
        cx=708.0,
        cy=134.0,
        stage_w=398.0,
        stage_h=236.0,
        m_rows=6,
        n_cols=10,
        theta_deg=48.0,
    )

    tags = ["robotics", "wam", "vla", "rust", "web", "open source"]
    tag_spans = [escape(tags[0])]
    for tag in tags[1:]:
        tag_spans.append(f'<tspan dx="6" fill="{t["weak"]}">·</tspan><tspan dx="6">{escape(tag)}</tspan>')
    tags_markup = "".join(tag_spans)

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="Charles Hsu — Think in structure, act in the loop">
  <title>Charles Hsu — Physical AI, interfaces &amp; open source</title>
  <defs>
    <linearGradient id="paper-fade" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="#ffffff" stop-opacity="0"/>
      <stop offset="10%" stop-color="#ffffff" stop-opacity="1"/>
      <stop offset="90%" stop-color="#ffffff" stop-opacity="1"/>
      <stop offset="100%" stop-color="#ffffff" stop-opacity="0"/>
    </linearGradient>
    <mask id="paper-mask">
      <rect x="492" y="0" width="428" height="{h}" fill="url(#paper-fade)"/>
    </mask>
  </defs>

  <!-- Blind-emboss Miura-ori folded paper -->
  <g mask="url(#paper-mask)">
{chr(10).join(facets)}
{chr(10).join(creases)}
  </g>

  <!-- Editorial copy -->
  <text x="{left_x:.0f}" y="42" font-family="{MONO_STACK}" font-size="12.5" fill="{t["secondary"]}" letter-spacing="0.2">PhD Researcher<tspan dx="6" fill="{t["weak"]}">·</tspan><tspan dx="6">Physical AI</tspan></text>

  <!-- Charles Hsu (Noto Serif 700 vector path) -->
  <path d="{name_d}" fill="{t["primary"]}"/>

  <!-- Think in [structure], act in the loop -->
  <path d="{p1_d}" fill="{t["primary"]}"/>
  <rect x="{inv_x:.2f}" y="{inv_y:.2f}" width="{inv_w:.2f}" height="{inv_h:.2f}" fill="{t["primary"]}"/>
  <path d="{struct_d}" fill="{t["paper"]}"/>
  <path d="{comma_d}" fill="{t["primary"]}"/>
  <path d="{p2_d}" fill="{t["primary"]}"/>
  <path d="{loop_d}" fill="{t["primary"]}"/>

  <text x="{left_x:.0f}" y="240" font-family="{MONO_STACK}" font-size="12" fill="{t["secondary"]}">{tags_markup}</text>
</svg>
"""


def generate_ridge_svg(mode: str) -> str:
    """15° single folded ridge matching KraHsu.github.io/src/components/ConceptDivider.vue."""
    t = THEMES[mode]
    w, h = 920, 28
    rs = ridge_shading(15.0)[mode]
    # Slightly boost ridge readability on GitHub's pure white/dark canvas while staying whisper-quiet
    up_alpha = rs["upper"]
    dn_alpha = rs["lower"]
    if mode == "light":
        up_alpha = min(0.055, up_alpha * 1.15)
        dn_alpha = min(0.055, dn_alpha * 1.15)
    else:
        up_alpha = min(0.11, up_alpha * 1.15)
        dn_alpha = min(0.11, dn_alpha * 1.15)
    ridge_color = t["weak"] if mode == "dark" else t["primary"]

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="presentation" aria-hidden="true">
  <defs>
    <linearGradient id="ridge-fade" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="#ffffff" stop-opacity="0"/>
      <stop offset="14%" stop-color="#ffffff" stop-opacity="1"/>
      <stop offset="86%" stop-color="#ffffff" stop-opacity="1"/>
      <stop offset="100%" stop-color="#ffffff" stop-opacity="0"/>
    </linearGradient>
    <mask id="ridge-mask">
      <rect x="0" y="0" width="{w}" height="{h}" fill="url(#ridge-fade)"/>
    </mask>
  </defs>
  <g mask="url(#ridge-mask)">
    <rect x="0" y="4" width="{w}" height="10" fill="{ridge_color}" fill-opacity="{up_alpha:.4f}"/>
    <rect x="0" y="14" width="{w}" height="10" fill="{ridge_color}" fill-opacity="{dn_alpha:.4f}"/>
    <line x1="0" y1="14" x2="{w}" y2="14" stroke="{t["weak"]}" stroke-width="1" stroke-opacity="0.58" stroke-dasharray="6 2 1 2"/>
  </g>
</svg>
"""


def generate_footer_svg(mode: str, seal_contours: list[list[float]], year: int) -> str:
    """Footer colophon & double-outline 枢 seal matching KraHsu.github.io/src/components/SiteFooter.vue."""
    t = THEMES[mode]
    w, h = 920, 128

    # Build seal path inside an 80x80 box anchored on the right (matching SealMark.vue ±1.25 viewBox)
    seal_size = 78.0
    seal_cx = w - 8.0 - seal_size / 2.0
    seal_cy = 48.0
    scale = (seal_size / 2.0) / 1.25  # glyph ±1 → ±0.8 of box

    parts: list[str] = []
    for c in seal_contours:
        x0 = seal_cx + c[0] * scale
        y0 = seal_cy + c[1] * scale
        seg = [f"M{x0:.2f} {y0:.2f}"]
        for i in range(2, len(c), 2):
            x = seal_cx + c[i] * scale
            y = seal_cy + c[i + 1] * scale
            seg.append(f"L{x:.2f} {y:.2f}")
        seg.append("Z")
        parts.append("".join(seg))
    seal_d = "".join(parts)

    credit_x = seal_cx - seal_size / 2.0 - 12.0
    rule_y = 94.0

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="Charles Hsu — Beijing UTC+8 — Seal 枢 (Chenhao Zhang)">
  <title>Charles Hsu colophon &amp; seal 枢</title>

  <!-- Live status dot (the single accent green) -->
  <circle cx="11" cy="77" r="3.2" fill="{t["accent"]}"/>
  <text x="22" y="81" font-family="{MONO_STACK}" font-size="12" fill="{t["secondary"]}">Beijing<tspan dx="6" fill="{t["weak"]}">·</tspan><tspan dx="6">UTC+8</tspan></text>

  <!-- Seal credit & double-outline 枢 glyph -->
  <text x="{credit_x:.1f}" y="81" text-anchor="end" font-family="{MONO_STACK}" font-size="11.5" fill="{t["secondary"]}">Chenhao Zhang</text>
  <path d="{seal_d}" fill="none" stroke="{t["primary"]}" stroke-width="1.15" stroke-linejoin="round"/>

  <!-- Bottom rule & signature -->
  <line x1="8" y1="{rule_y:.0f}" x2="{w - 8}" y2="{rule_y:.0f}" stroke="{t["weak"]}" stroke-width="1" stroke-opacity="0.55"/>
  <text x="8" y="114" font-family="{MONO_STACK}" font-size="11.5" fill="{t["secondary"]}">© {year} Charles Hsu<tspan dx="7" fill="{t["weak"]}">|</tspan><tspan dx="7">made between the lab and the browser</tspan></text>
  <text x="{w - 8}" y="114" text-anchor="end" font-family="{MONO_STACK}" font-size="11.5" fill="{t["link"]}">www.krahsu.top</text>
</svg>
"""


def main() -> None:
    ap = argparse.ArgumentParser(description="Generate KraHsu GitHub profile static SVG assets.")
    ap.add_argument("--font-bold", default=DEFAULT_FONT_BOLD)
    ap.add_argument("--font-italic", default=DEFAULT_FONT_ITALIC)
    ap.add_argument("--year", type=int, default=datetime.now(timezone.utc).year)
    ap.add_argument("--out", default=str(ASSETS_DIR))
    args = ap.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    font_bold = TrueTypeFont(args.font_bold)
    font_italic = TrueTypeFont(args.font_italic)
    seal_data = json.loads(SEAL_PATHS.read_text(encoding="utf-8"))
    contours = seal_data["contours"]

    for mode in ("light", "dark"):
        (out_dir / f"hero-{mode}.svg").write_text(generate_hero_svg(mode, font_bold, font_italic), encoding="utf-8")
        (out_dir / f"ridge-{mode}.svg").write_text(generate_ridge_svg(mode), encoding="utf-8")
        (out_dir / f"footer-{mode}.svg").write_text(generate_footer_svg(mode, contours, args.year), encoding="utf-8")
        print(f"Generated {mode}: hero-{mode}.svg, ridge-{mode}.svg, footer-{mode}.svg")


if __name__ == "__main__":
    main()
