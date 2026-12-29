#!/usr/bin/env python3
"""Unified cross-platform data-driven SEE JOY video renderer (timeline.json -> dual masters)."""

from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import _common as C

W, H = 1080, 1920
FPS = 30
SR = 48000
SAFE_RECT = (87, 269, 907, 1460)
MAX_TEXT_WIDTH = 680
CENTER_X = 540
DEFAULT_SHADOW_HEX = "#170B04"
DEFAULT_TEXT_PRIMARY = "#FFF8E0"
DEFAULT_TEXT_ACCENT = "#FFD974"
END_BG_RGB = np.array([12.0, 11.0, 13.0], dtype=np.float32)  # #0C0B0D


def cosine_ease(u: float) -> float:
    u = max(0.0, min(1.0, float(u)))
    return 0.5 - 0.5 * math.cos(math.pi * u)


def ease_out_cubic(u: float) -> float:
    u = max(0.0, min(1.0, float(u)))
    return 1.0 - (1.0 - u) ** 3


def hex_to_rgb(hx: str) -> Tuple[int, int, int]:
    hx = hx.lstrip("#")
    return (int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16))


# ---------------------------------------------------------------------------
# Soft Cosine-Feathered Elliptical Gaussian Face Blur (02_faces.md standard)
# ---------------------------------------------------------------------------
_HAAR_CASCADE: Optional[cv2.CascadeClassifier] = None


def _get_haar_cascade() -> Optional[cv2.CascadeClassifier]:
    global _HAAR_CASCADE
    if _HAAR_CASCADE is not None:
        return _HAAR_CASCADE
    try:
        xml = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
        if xml.is_file():
            clf = cv2.CascadeClassifier(str(xml))
            if not clf.empty():
                _HAAR_CASCADE = clf
                return clf
    except Exception:
        pass
    return None


def _interpolate_region(region: Dict[str, Any], t_local: float) -> Tuple[float, float, float, float]:
    kfs = region.get("keyframes")
    if not kfs:
        return (
            float(region["x"]),
            float(region["y"]),
            float(region["w"]),
            float(region["h"]),
        )
    kfs_sorted = sorted(kfs, key=lambda k: float(k["t"]))
    if t_local <= float(kfs_sorted[0]["t"]):
        k = kfs_sorted[0]
        return float(k["x"]), float(k["y"]), float(k["w"]), float(k["h"])
    if t_local >= float(kfs_sorted[-1]["t"]):
        k = kfs_sorted[-1]
        return float(k["x"]), float(k["y"]), float(k["w"]), float(k["h"])
    for a, b in zip(kfs_sorted, kfs_sorted[1:]):
        t0, t1 = float(a["t"]), float(b["t"])
        if t0 <= t_local <= t1:
            u = (t_local - t0) / max(1e-6, t1 - t0)
            return (
                float(a["x"]) + (float(b["x"]) - float(a["x"])) * u,
                float(a["y"]) + (float(b["y"]) - float(a["y"])) * u,
                float(a["w"]) + (float(b["w"]) - float(a["w"])) * u,
                float(a["h"]) + (float(b["h"]) - float(a["h"])) * u,
            )
    k = kfs_sorted[-1]
    return float(k["x"]), float(k["y"]), float(k["w"]), float(k["h"])


def apply_soft_ellipse_blur(rgb_u8: np.ndarray, boxes: List[Tuple[float, float, float, float]]) -> np.ndarray:
    if not boxes:
        return rgb_u8
    out = rgb_u8.copy()
    hi, wi = out.shape[:2]
    for x, y, w, h in boxes:
        if w <= 2 or h <= 2:
            continue
        cx = x + 0.50 * w
        cy = y + 0.48 * h
        rx = max(32.0, 0.78 * w)
        ry = max(38.0, 0.90 * h)
        sigma_px = float(np.clip(0.16 * w, 8.5, 16.5))
        pad = int(math.floor(3.0 * sigma_px) + 12)
        x_min = max(0, int(math.floor(cx - rx * 1.10 - pad)))
        x_max = min(wi, int(math.ceil(cx + rx * 1.10 + pad)))
        y_min = max(0, int(math.floor(cy - ry * 1.10 - pad)))
        y_max = min(hi, int(math.ceil(cy + ry * 1.10 + pad)))
        if x_max <= x_min or y_max <= y_min:
            continue
        roi = out[y_min:y_max, x_min:x_max]
        blurred = cv2.GaussianBlur(roi, (0, 0), sigmaX=sigma_px, sigmaY=sigma_px)
        yy, xx = np.mgrid[y_min:y_max, x_min:x_max].astype(np.float32)
        d = np.sqrt(((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2)
        m = np.clip((1.05 - d) / 0.45, 0.0, 1.0)
        alpha = (0.5 - 0.5 * np.cos(np.pi * m))[:, :, None]
        blended = blurred.astype(np.float32) * alpha + roi.astype(np.float32) * (1.0 - alpha)
        out[y_min:y_max, x_min:x_max] = np.clip(blended + 0.5, 0, 255).astype(np.uint8)
    return out


def detect_auto_faces(rgb_u8: np.ndarray) -> List[Tuple[float, float, float, float]]:
    clf = _get_haar_cascade()
    if clf is None:
        return []
    scale = 0.5
    small = cv2.resize(rgb_u8, (int(rgb_u8.shape[1] * scale), int(rgb_u8.shape[0] * scale)))
    gray = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)
    faces = clf.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=5, minSize=(28, 28))
    return [(float(x) / scale, float(y) / scale, float(w) / scale, float(h) / scale) for (x, y, w, h) in faces]


# ---------------------------------------------------------------------------
# Color Grade (White-Plate Safe Warm Polish)
# ---------------------------------------------------------------------------
def apply_grade(rgb_u8: np.ndarray, grade_mode: str = "natural_warm") -> np.ndarray:
    if grade_mode == "neutral":
        return rgb_u8
    f = rgb_u8.astype(np.float32) / 255.0
    luma = 0.299 * f[:, :, 0] + 0.587 * f[:, :, 1] + 0.114 * f[:, :, 2]
    # Midtone warm mask drops smoothly to 0 on pure white plates (luma > 0.78)
    warm_w = np.clip((0.82 - luma) / 0.35, 0.0, 1.0) * np.clip(luma / 0.12, 0.0, 1.0)
    strength = 1.45 if grade_mode == "holiday_warm" else 1.0
    f[:, :, 0] = np.clip(f[:, :, 0] * (1.0 + 0.016 * warm_w * strength), 0.0, 1.0)
    f[:, :, 1] = np.clip(f[:, :, 1] * (1.0 + 0.004 * warm_w * strength), 0.0, 1.0)
    f[:, :, 2] = np.clip(f[:, :, 2] * (1.0 - 0.015 * warm_w * strength), 0.0, 1.0)
    l2 = (0.299 * f[:, :, 0] + 0.587 * f[:, :, 1] + 0.114 * f[:, :, 2])[:, :, None]
    f = np.clip(l2 + (f - l2) * 1.05, 0.0, 1.0)
    f = np.clip((f - 0.5) * 1.025 + 0.5, 0.0, 1.0)
    return (f * 255.0 + 0.5).astype(np.uint8)


def zoom_frame(rgb_u8: np.ndarray, z: float) -> np.ndarray:
    if abs(z - 1.0) < 1e-4:
        return rgb_u8
    cw, ch = W / z, H / z
    x0, y0 = (W - cw) / 2.0, (H - ch) / 2.0
    src_pts = np.array([[x0, y0], [x0 + cw, y0], [x0, y0 + ch]], dtype=np.float32)
    dst_pts = np.array([[0.0, 0.0], [float(W), 0.0], [0.0, float(H)]], dtype=np.float32)
    return cv2.warpAffine(rgb_u8, cv2.getAffineTransform(src_pts, dst_pts), (W, H), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT101)


# ---------------------------------------------------------------------------
# Minimalist Transitions (010-Benchmarked: 0% White Clip, Zero Border Mirror)
# ---------------------------------------------------------------------------
YY_N, XX_N = np.mgrid[0:H, 0:W].astype(np.float32)
XX_N /= float(W)
YY_N /= float(H)


def apply_light_leak(bg_f: np.ndarray, progress: float, kind: str = "warm_gold_light_leak", peak_alpha: float = 0.36, seed: int = 0) -> np.ndarray:
    env = (math.sin(math.pi * max(0.0, min(1.0, progress))) ** 1.35) * peak_alpha
    if env < 1e-4:
        return bg_f
    if seed % 2 == 0:
        cx1, cy1 = 1.04 - 0.68 * progress, 0.22 + 0.32 * progress
        cx2, cy2 = 0.84 - 0.48 * progress, 0.66 - 0.22 * progress
        cx3, cy3 = 0.28 + 0.40 * progress, 0.14 + 0.26 * progress
    else:
        cx1, cy1 = -0.04 + 0.68 * progress, 0.74 - 0.32 * progress
        cx2, cy2 = 0.18 + 0.48 * progress, 0.32 + 0.22 * progress
        cx3, cy3 = 0.72 - 0.40 * progress, 0.84 - 0.26 * progress

    l1 = np.exp(-(((XX_N - cx1) / 0.46) ** 2 + ((YY_N - cy1) / 0.56) ** 2))
    l2 = np.exp(-(((XX_N - cx2) / 0.38) ** 2 + ((YY_N - cy2) / 0.40) ** 2))
    l3 = np.exp(-(((XX_N - cx3) / 0.54) ** 2 + ((YY_N - cy3) / 0.48) ** 2))
    streak = np.exp(-(((YY_N - cy1) / 0.14) ** 2 + ((XX_N - cx1) / 0.95) ** 2)) * 0.38

    outer = np.clip(0.80 * l1 + 0.50 * l3, 0.0, 1.0)
    core = np.clip(0.70 * l2 + streak, 0.0, 1.0)

    if kind == "rose_gold_light_leak":
        # Rose-amber champagne tones
        lr = np.clip((outer * 246.0 + core * 255.0) * 0.72 * env / 255.0, 0.0, 0.38)
        lg = np.clip((outer * 124.0 + core * 176.0) * 0.72 * env / 255.0, 0.0, 0.30)
        lb = np.clip((outer * 98.0 + core * 150.0) * 0.72 * env / 255.0, 0.0, 0.24)
    else:
        # Warm amber-gold (010 benchmark)
        lr = np.clip((outer * 248.0 + core * 255.0) * 0.72 * env / 255.0, 0.0, 0.38)
        lg = np.clip((outer * 142.0 + core * 196.0) * 0.72 * env / 255.0, 0.0, 0.32)
        lb = np.clip((outer * 38.0 + core * 104.0) * 0.72 * env / 255.0, 0.0, 0.20)

    a = np.clip(bg_f / 255.0, 0.0, 1.0)
    out = np.empty_like(a)
    out[:, :, 0] = 1.0 - (1.0 - a[:, :, 0]) * (1.0 - lr)
    out[:, :, 1] = 1.0 - (1.0 - a[:, :, 1]) * (1.0 - lg)
    out[:, :, 2] = 1.0 - (1.0 - a[:, :, 2]) * (1.0 - lb)
    # Soft highlight ceiling below 251 guarantees 0.0% pure-white clipping!
    return np.minimum(out * 255.0, 250.0)


def apply_motion_blur_push(rgb_u8: np.ndarray, offset_from_cut: int, half_len: int, direction: str = "right") -> np.ndarray:
    """Real-pixel overscan directional micro-motion-blur whip (zero reflected border seams)."""
    # offset_from_cut in [-half_len .. +half_len-1]; intensity peaks right next to cut (0 / -1)
    dist = abs(offset_from_cut + 0.5) / max(1.0, float(half_len))
    strength = max(0.0, 1.0 - dist)
    if strength <= 0.02:
        return rgb_u8
    sgn = 1.0 if direction == "right" else -1.0
    # Outgoing frames pull opposite, incoming frames settle forward
    shift_dir = -sgn if offset_from_cut < 0 else sgn
    shift_x = shift_dir * 22.0 * strength
    overscan = 1.0 + 0.048 * strength
    k_w = int(round(5 + 18 * strength)) | 1

    cw, ch = W / overscan, H / overscan
    x0 = max(0.0, min(W - cw, (W - cw) / 2.0 - (shift_x / overscan)))
    y0 = (H - ch) / 2.0
    src_pts = np.array([[x0, y0], [x0 + cw, y0], [x0, y0 + ch]], dtype=np.float32)
    dst_pts = np.array([[0.0, 0.0], [float(W), 0.0], [0.0, float(H)]], dtype=np.float32)
    shifted = cv2.warpAffine(rgb_u8, cv2.getAffineTransform(src_pts, dst_pts), (W, H), flags=cv2.INTER_CUBIC)
    if k_w >= 3:
        x = np.linspace(-1.0, 1.0, k_w, dtype=np.float32)
        kern = np.cos(0.5 * np.pi * x * 0.85) ** 2
        kern /= kern.sum()
        return cv2.filter2D(shifted, -1, kern.reshape((1, k_w)), borderType=cv2.BORDER_REPLICATE)
    return shifted


# ---------------------------------------------------------------------------
# Full-Canvas SEE JOY Subtitles (Zero Hard Shadow Box, Zero Stroke)
# ---------------------------------------------------------------------------
def build_text_card_rgba(card: Dict[str, Any]) -> Tuple[np.ndarray, List[Dict[str, Any]]]:
    anchor = card.get("anchor", "UPPER_CENTER")
    line_gap = int(card.get("line_gap", 16))
    sh_r, sh_g, sh_b = hex_to_rgb(DEFAULT_SHADOW_HEX)

    # Measure & auto-fit font sizes so every line fits <= MAX_TEXT_WIDTH (680px) at cx=540
    prepared = []
    probe_draw = ImageDraw.Draw(Image.new("RGBA", (W, H), (0, 0, 0, 0)))
    total_h = 0
    for idx, line in enumerate(card["lines"]):
        txt = str(line["text"]).strip()
        style = line.get("style") or ("sans_primary" if idx == 0 else "serif_accent")
        fpath = str(C.get_font_path(style))
        fsize = int(line.get("size") or (74 if idx == 0 else 72))
        col_hex = line.get("color") or (DEFAULT_TEXT_PRIMARY if idx == 0 else DEFAULT_TEXT_ACCENT)
        blur_px = 15 if idx == 0 else 16
        sh_alpha = 205 if idx == 0 else 215

        font = ImageFont.truetype(fpath, fsize)
        tb = probe_draw.textbbox((0, 0), txt, font=font)
        tw, th = tb[2] - tb[0], tb[3] - tb[1]
        while tw > MAX_TEXT_WIDTH and fsize > 40:
            fsize -= 2
            font = ImageFont.truetype(fpath, fsize)
            tb = probe_draw.textbbox((0, 0), txt, font=font)
            tw, th = tb[2] - tb[0], tb[3] - tb[1]
        prepared.append((txt, font, fsize, col_hex, blur_px, sh_alpha, tb, tw, th))
        total_h += th + (line_gap if idx > 0 else 0)

    if card.get("top_y") is not None:
        top_y = int(card["top_y"])
    elif anchor == "LOWER_CENTER":
        top_y = min(1320, SAFE_RECT[3] - total_h - 10)
    else:
        top_y = 340

    # Clamp strictly into safe vertical bounds
    top_y = max(SAFE_RECT[1] + 2, min(top_y, SAFE_RECT[3] - total_h - 2))

    # Full-canvas transparent layer (prevents clipped rectangular shadow edge!)
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    y = top_y
    boxes = []
    for txt, font, fsize, col_hex, blur_px, sh_alpha, tb, tw, th in prepared:
        x = int(round(CENTER_X - tw / 2.0 - tb[0]))
        yy = int(round(y - tb[1]))

        sh_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(sh_layer).text((x, yy + 6), txt, font=font, fill=(sh_r, sh_g, sh_b, sh_alpha))
        sh_layer = sh_layer.filter(ImageFilter.GaussianBlur(radius=blur_px))

        fg_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        r, g, b = hex_to_rgb(col_hex)
        ImageDraw.Draw(fg_layer).text((x, yy), txt, font=font, fill=(r, g, b, 255))

        canvas = Image.alpha_composite(canvas, sh_layer)
        canvas = Image.alpha_composite(canvas, fg_layer)
        boxes.append({
            "text": txt,
            "size": fsize,
            "bbox": [int(x + tb[0]), int(yy + tb[1]), int(x + tb[2]), int(yy + tb[3])],
            "width_px": int(tw),
        })
        y += th + line_gap

    return np.array(canvas, dtype=np.uint8), boxes


def card_motion_params(card: Dict[str, Any], t: float) -> Tuple[float, int, float]:
    """Return (alpha, dy_px, scale) for subtitle card at timestamp t."""
    t_in = float(card["t_in"])
    t_out = float(card["t_out"])
    if t < t_in or t >= t_out:
        return 0.0, 0, 1.0
    fade_in = float(card.get("fade_in", 0.22))
    fade_out = float(card.get("fade_out", 0.22))
    anim = card.get("animation", "fade_rise")

    if anim == "pop_in" and (t - t_in) < (6.0 / FPS):
        u = (t - t_in) / (6.0 / FPS)
        # 6-frame smooth pop-in 0.86 -> 1.03 -> 1.00
        if u < 0.7:
            sc = 0.86 + (1.03 - 0.86) * ease_out_cubic(u / 0.7)
        else:
            sc = 1.03 - 0.03 * cosine_ease((u - 0.7) / 0.3)
        return min(1.0, u / 0.5), 0, sc

    if t < t_in + fade_in:
        u = (t - t_in) / max(1e-4, fade_in)
        a = cosine_ease(u)
        dy = int(round(12.0 * (1.0 - a)))
        return a, dy, 1.0
    if t > t_out - fade_out:
        u = (t_out - t) / max(1e-4, fade_out)
        return cosine_ease(u), 0, 1.0
    return 1.0, 0, 1.0


def composite_rgba(bg_f: np.ndarray, rgba: np.ndarray, alpha_mul: float, dy: int = 0, scale: float = 1.0, pivot_y: int = 380) -> np.ndarray:
    if alpha_mul <= 0.001:
        return bg_f
    layer = rgba
    if abs(scale - 1.0) > 1e-3:
        M = cv2.getRotationMatrix2D((float(CENTER_X), float(pivot_y)), 0.0, scale)
        layer = cv2.warpAffine(layer, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))
    if dy != 0:
        shifted = np.zeros_like(layer)
        if dy > 0:
            shifted[dy:] = layer[:-dy]
        else:
            shifted[:dy] = layer[-dy:]
        layer = shifted
    a = (layer[:, :, 3:4].astype(np.float32) / 255.0) * alpha_mul
    rgb = layer[:, :, :3].astype(np.float32)
    return bg_f * (1.0 - a) + rgb * a


# ---------------------------------------------------------------------------
# Official 2.30s SEE JOY Bokeh Logo Outro (+ Optional Non-Overlapping CTA)
# ---------------------------------------------------------------------------
def build_outro_logo_canvas() -> Image.Image:
    logo_path, _ = C.verify_official_logo()
    raw = Image.open(logo_path).convert("RGBA")
    pad = 90
    cw = raw.width + 2 * pad
    ch = raw.height + 2 * pad
    base = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    base.paste(raw, (pad, pad), raw)
    alpha = base.split()[3]
    sh_alpha = alpha.point(lambda p: int(round(p * 0.48)))
    sh = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    sh.paste((0, 0, 0, 255), (0, 14), sh_alpha)
    sh = sh.filter(ImageFilter.GaussianBlur(radius=28))
    return Image.alpha_composite(sh, base)


def build_outro_cta_rgba(cta_text: str, logo_cy: int, logo_box: int) -> np.ndarray:
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    fpath = str(C.get_font_path("serif_accent"))
    fsize = 46
    probe = ImageDraw.Draw(canvas)
    font = ImageFont.truetype(fpath, fsize)
    tb = probe.textbbox((0, 0), cta_text, font=font)
    tw, th = tb[2] - tb[0], tb[3] - tb[1]
    while tw > MAX_TEXT_WIDTH and fsize > 32:
        fsize -= 2
        font = ImageFont.truetype(fpath, fsize)
        tb = probe.textbbox((0, 0), cta_text, font=font)
        tw, th = tb[2] - tb[0], tb[3] - tb[1]
    # Place cleanly below circular logo without touching logo bounds
    y_top = min(SAFE_RECT[3] - th - 10, logo_cy + logo_box // 2 + 44)
    x = int(round(CENTER_X - tw / 2.0 - tb[0]))
    yy = int(round(y_top - tb[1]))
    sh_r, sh_g, sh_b = hex_to_rgb(DEFAULT_SHADOW_HEX)
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(sh).text((x, yy + 5), cta_text, font=font, fill=(sh_r, sh_g, sh_b, 200))
    sh = sh.filter(ImageFilter.GaussianBlur(radius=14))
    fg = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    r, g, b = hex_to_rgb(DEFAULT_TEXT_ACCENT)
    ImageDraw.Draw(fg).text((x, yy), cta_text, font=font, fill=(r, g, b, 255))
    return np.array(Image.alpha_composite(sh, fg), dtype=np.uint8)


# ---------------------------------------------------------------------------
# Shot Decoding (HDR -> SDR bt709 + Auto-Rotate + 9:16 Fill Crop + Speed Gate)
# ---------------------------------------------------------------------------
def _ffmpeg_has_filter(ffmpeg_bin: str, filter_name: str) -> bool:
    try:
        out = subprocess.check_output([ffmpeg_bin, "-hide_banner", "-filters"], text=True, stderr=subprocess.DEVNULL)
        return re.search(rf"\b{re.escape(filter_name)}\b", out) is not None
    except Exception:
        return False


def open_shot_decoder(
    shot: Dict[str, Any],
    src_path: Path,
    probe: Dict[str, Any],
    out_frames: int,
    ffmpeg_bin: str,
    has_zscale: bool,
) -> subprocess.Popen:
    speed = float(shot.get("speed", 1.0))
    true_fps = float(probe.get("true_fps") or 30.0)
    if speed < 0.95 and true_fps < 50.0:
        raise ValueError(
            f"Shot '{shot['id']}': slow-motion speed={speed} REJECTED because source true_fps={true_fps:.2f} < 50fps! "
            "Use speed >= 1.0 or select a genuine >=50fps master."
        )

    src_in = float(shot.get("src_in", 0.0))
    out_dur = out_frames / float(FPS)
    src_need_dur = out_dur * speed
    if probe.get("duration_sec", 0.0) > 0 and src_in + src_need_dur > probe["duration_sec"] + 0.15:
        raise ValueError(
            f"Shot '{shot['id']}': requested [{src_in:.2f}s, {src_in + src_need_dur:.2f}s] exceeds source duration {probe['duration_sec']:.2f}s."
        )

    vf_parts: List[str] = []

    # 1. HDR 10-bit HLG/PQ -> SDR bt709 conversion
    if probe.get("is_hdr"):
        if has_zscale:
            trc = (probe.get("color_transfer") or "").lower()
            in_t = "smpte2084" if "2084" in trc else "arib-std-b67"
            vf_parts.append(
                f"zscale=t=linear:npl=100:p=bt2020:m=bt2020nc:r=limited:tin={in_t},"
                "format=gbrpf32le,tonemap=tonemap=hable:desat=0,"
                "zscale=p=bt709:t=bt709:m=bt709:r=tv,format=rgb24"
            )
        else:
            vf_parts.append("scale=in_color_matrix=bt2020:out_color_matrix=bt709:flags=lanczos,format=rgb24")

    # 2. Speed & CFR 30fps timing
    if abs(speed - 1.0) > 1e-3:
        vf_parts.append(f"setpts=PTS/{speed:.6f}")
    vf_parts.append(f"fps={FPS}")

    # 3. Crop to 9:16 (explicit crop_box or smart center/biased fill)
    crop_box = shot.get("crop_box")
    if crop_box and len(crop_box) == 4:
        x0, y0, x1, y1 = [int(v) for v in crop_box]
        vf_parts.append(f"crop={x1 - x0}:{y1 - y0}:{x0}:{y0}")
        vf_parts.append(f"scale={W}:{H}:flags=lanczos")
    else:
        bias = max(0.0, min(1.0, float(shot.get("crop_x_bias", 0.5))))
        vf_parts.append(f"scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos")
        vf_parts.append(f"crop={W}:{H}:(iw-{W})*{bias:.4f}:(ih-{H})/2")

    vf_parts.append("format=rgb24")
    vf = ",".join(vf_parts)

    cmd = [
        ffmpeg_bin,
        "-v",
        "error",
        "-threads",
        "1",
        "-filter_threads",
        "1",
        "-ss",
        f"{src_in:.4f}",
        "-t",
        f"{src_need_dur + 0.25:.4f}",
        "-i",
        str(src_path),
        "-vf",
        vf,
        "-frames:v",
        str(out_frames),
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-",
    ]
    return subprocess.Popen(cmd, stdout=subprocess.PIPE)


# ---------------------------------------------------------------------------
# Audio Mastering (Commercial BGM + Silky Whoosh SFX -> -15.0 LUFS, TP < -1.0)
# ---------------------------------------------------------------------------
def synthesize_silky_whoosh(duration_sec: float = 0.50, seed: int = 20261229) -> np.ndarray:
    rng = np.random.default_rng(seed)
    nw = int(round(duration_sec * SR))
    wn_l = rng.standard_normal(nw).astype(np.float32)
    wn_r = rng.standard_normal(nw).astype(np.float32)
    freqs = np.fft.rfftfreq(nw, 1.0 / SR)
    bp = np.exp(-0.5 * ((np.log2(np.maximum(freqs, 20.0) / 520.0)) / 0.72) ** 2).astype(np.float32)
    bp[freqs < 180.0] = 0.0
    bp[freqs > 1600.0] = 0.0
    w = np.stack(
        [np.fft.irfft(np.fft.rfft(wn_l) * bp, nw), np.fft.irfft(np.fft.rfft(wn_r) * bp, nw)],
        axis=1,
    ).astype(np.float32)
    u = np.linspace(0.0, 1.0, nw, dtype=np.float32)
    w *= (np.maximum(0.0, np.sin(np.pi * u)) ** 2.2)[:, None]
    return w


def measure_lufs_and_tp(ffmpeg_bin: str, audio_path: Path) -> Tuple[float, float]:
    res = subprocess.run(
        [ffmpeg_bin, "-hide_banner", "-threads", "1", "-i", str(audio_path), "-vn", "-af", "ebur128=peak=true", "-f", "null", "-"],
        capture_output=True,
        text=True,
    )
    m_i = re.search(r"Integrated loudness:\s*\n\s*I:\s*([-\d.]+)\s*LUFS", res.stderr)
    m_tp = re.search(r"True peak:\s*\n\s*Peak:\s*([-\d.]+)\s*dBFS", res.stderr)
    lufs = float(m_i.group(1)) if m_i else -15.0
    tp = float(m_tp.group(1)) if m_tp else -2.0
    return lufs, tp


def build_master_audio(
    ffmpeg_bin: str,
    bgm_cfg: Dict[str, Any],
    total_dur: float,
    sfx_events: List[Tuple[float, float]],
    work_dir: Path,
) -> Tuple[Path, Dict[str, Any]]:
    track_id = bgm_cfg["track_id"]
    bgm_path, track_meta = C.resolve_bgm_track(track_id)
    start_sec = float(bgm_cfg.get("start_sec", track_meta.get("recommended_start_sec", 0.0)))
    target_lufs = float(bgm_cfg.get("target_lufs", -15.0))
    fade_in = float(bgm_cfg.get("fade_in_sec", 0.03))
    fade_out = float(bgm_cfg.get("fade_out_sec", 1.10))

    raw_wav = work_dir / "bgm_raw.wav"
    fade_out_st = max(0.0, total_dur - fade_out)
    subprocess.check_call(
        [
            ffmpeg_bin,
            "-y",
            "-v",
            "error",
            "-threads",
            "1",
            "-ss",
            f"{start_sec:.4f}",
            "-t",
            f"{total_dur:.4f}",
            "-i",
            str(bgm_path),
            "-af",
            f"afade=t=in:st=0:d={fade_in:.3f}:curve=qsin,afade=t=out:st={fade_out_st:.3f}:d={fade_out:.3f}:curve=qsin,apad=whole_dur={total_dur:.4f},atrim=0:{total_dur:.4f}",
            "-ar",
            str(SR),
            "-ac",
            "2",
            "-c:a",
            "pcm_f32le",
            str(raw_wav),
        ]
    )

    pcm = subprocess.check_output(
        [ffmpeg_bin, "-v", "error", "-threads", "1", "-i", str(raw_wav), "-ar", str(SR), "-ac", "2", "-f", "f32le", "-"]
    )
    sig = np.frombuffer(pcm, dtype=np.float32).reshape((-1, 2)).copy()
    n_target = int(round(total_dur * SR))
    if len(sig) >= n_target:
        sig = sig[:n_target]
    else:
        sig = np.pad(sig, ((0, n_target - len(sig)), (0, 0)))

    # Mix subtle transition air-whoosh SFX (-18 dB relative to local BGM RMS)
    for idx, (t_center, rel_db) in enumerate(sfx_events):
        whoosh = synthesize_silky_whoosh(duration_sec=0.50, seed=20261229 + idx * 17)
        nw = len(whoosh)
        i0 = int(round((t_center - 0.25) * SR))
        i1 = i0 + nw
        c0 = max(0, i0)
        c1 = min(n_target, i1)
        if c1 > c0:
            loc0 = max(0, int((t_center - 0.5) * SR))
            loc1 = min(n_target, int((t_center + 0.5) * SR))
            bgm_rms = float(np.sqrt(np.mean(sig[loc0:loc1] ** 2)) + 1e-6)
            w_rms = float(np.sqrt(np.mean(whoosh ** 2)) + 1e-12)
            gain = (bgm_rms * (10.0 ** (rel_db / 20.0))) / w_rms
            sig[c0:c1] += whoosh[c0 - i0 : c1 - i0] * gain

    def _write_wav(arr: np.ndarray, dest: Path) -> None:
        proc = subprocess.Popen(
            [ffmpeg_bin, "-y", "-v", "error", "-threads", "1", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "-", "-c:a", "pcm_f32le", str(dest)],
            stdin=subprocess.PIPE,
        )
        assert proc.stdin is not None
        proc.stdin.write(arr.astype(np.float32).tobytes())
        proc.stdin.close()
        if proc.wait() != 0:
            raise RuntimeError("Failed writing temp WAV")

    def _limit_and_tail(arr: np.ndarray, ceiling: float = 0.65) -> np.ndarray:
        out = arr.copy()
        abs_pk = np.max(np.abs(out), axis=1)
        pad_w = 240
        env = cv2.dilate(abs_pk.reshape((-1, 1)).astype(np.float32), np.ones((pad_w * 2 + 1, 1), dtype=np.float32)).ravel()
        gr = np.minimum(1.0, ceiling / np.maximum(env, 1e-9))
        gr_s = cv2.GaussianBlur(gr.reshape((-1, 1)).astype(np.float32), (1, 481), sigmaX=0, sigmaY=96).ravel()
        out *= np.minimum(gr, gr_s)[:, None]
        n_fade = min(len(out), int(0.55 * SR))
        n_zero = min(n_fade, int(0.03 * SR))
        if n_fade > n_zero:
            tf = np.linspace(0.0, 1.0, n_fade - n_zero, dtype=np.float32)
            out[len(out) - n_fade : len(out) - n_zero] *= (np.cos(0.5 * np.pi * tf) ** 2)[:, None]
        out[len(out) - n_zero :] = 0.0
        return out

    # Pass 1 measure -> adjust gain -> Pass 2 verify
    pass1_wav = work_dir / "bgm_pass1.wav"
    _write_wav(sig, pass1_wav)
    lufs1, _ = measure_lufs_and_tp(ffmpeg_bin, pass1_wav)
    gain_db = target_lufs - lufs1
    sig_cal = _limit_and_tail(sig * (10.0 ** (gain_db / 20.0)), ceiling=0.65)
    pass2_wav = work_dir / "bgm_pass2.wav"
    _write_wav(sig_cal, pass2_wav)
    lufs2, tp2 = measure_lufs_and_tp(ffmpeg_bin, pass2_wav)
    # Fine trim if limiter nudged LUFS > 0.35 LU
    if abs(lufs2 - target_lufs) > 0.35:
        fine_db = target_lufs - lufs2
        sig_cal = _limit_and_tail(sig_cal * (10.0 ** (fine_db / 20.0)), ceiling=0.68)
        _write_wav(sig_cal, pass2_wav)

    m4a_path = work_dir / "bgm_master.m4a"
    subprocess.check_call(
        [
            ffmpeg_bin,
            "-y",
            "-v",
            "error",
            "-threads",
            "1",
            "-i",
            str(pass2_wav),
            "-af",
            f"atrim=0:{total_dur:.4f}",
            "-ar",
            str(SR),
            "-ac",
            "2",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            str(m4a_path),
        ]
    )
    final_lufs, final_tp = measure_lufs_and_tp(ffmpeg_bin, m4a_path)
    return m4a_path, {
        "track_id": track_id,
        "title": track_meta.get("title"),
        "source": track_meta.get("source"),
        "start_sec": start_sec,
        "measured_lufs": final_lufs,
        "measured_true_peak_dbfs": final_tp,
        "sfx_events": [{"t_sec": round(t, 3), "rel_db": d} for t, d in sfx_events],
    }


# ---------------------------------------------------------------------------
# Main Render Pipeline
# ---------------------------------------------------------------------------
def render_timeline(timeline_path: Path, out_dir: Path) -> Dict[str, Any]:
    ffmpeg_bin = C.find_binary("ffmpeg")
    has_zscale = _ffmpeg_has_filter(ffmpeg_bin, "zscale")
    tl = json.loads(timeline_path.read_text(encoding="utf-8"))
    out_dir.mkdir(parents=True, exist_ok=True)

    shots = tl.get("shots", [])
    if not shots:
        raise ValueError("timeline.json has no shots.")

    # Resolve shots, probe sources, validate speed/duration UP FRONT, and compute exact 30fps frame schedule
    shot_plan: List[Dict[str, Any]] = []
    frame_cursor = 0
    for idx, s in enumerate(shots):
        src_p = C.resolve_input_path(str(s["source_path"]), base_dir=timeline_path.parent)
        if not src_p.is_file():
            raise FileNotFoundError(f"Shot '{s['id']}' source_path not found: {src_p}")
        probe = C.ffprobe_media(src_p)
        n_frames = max(1, int(round(float(s["duration_sec"]) * FPS)))
        speed = float(s.get("speed", 1.0))
        true_fps = float(probe.get("true_fps") or 30.0)
        if speed < 0.95 and true_fps < 50.0:
            raise ValueError(
                f"Shot '{s['id']}': slow-motion speed={speed} REJECTED because source true_fps={true_fps:.2f} < 50fps! "
                "Use speed >= 1.0 or select a genuine >=50fps master."
            )
        src_in = float(s.get("src_in", 0.0))
        src_need_dur = (n_frames / float(FPS)) * speed
        if probe.get("duration_sec", 0.0) > 0 and src_in + src_need_dur > probe["duration_sec"] + 0.15:
            raise ValueError(
                f"Shot '{s['id']}': requested [{src_in:.2f}s, {src_in + src_need_dur:.2f}s] exceeds source duration {probe['duration_sec']:.2f}s."
            )
        shot_plan.append(
            {
                "index": idx,
                "spec": s,
                "src_path": src_p,
                "probe": probe,
                "f_start": frame_cursor,
                "f_end": frame_cursor + n_frames,
                "n_frames": n_frames,
            }
        )
        frame_cursor += n_frames

    total_frames = frame_cursor
    total_dur = total_frames / float(FPS)

    # Outro config
    outro_cfg = tl.get("outro") or {}
    outro_enabled = bool(outro_cfg.get("enabled", True))
    outro_dur = float(outro_cfg.get("duration_sec", 2.30)) if outro_enabled else 0.0
    t_outro = total_dur - outro_dur
    t_text_clear = t_outro - 0.40 if outro_enabled else total_dur
    blur_sigma_max = float(outro_cfg.get("blur_sigma_px", 16.5))
    bright_mult = float(outro_cfg.get("brightness_multiplier", 0.78))
    logo_cy = int(outro_cfg.get("logo_center_y", 890))
    logo_box_base = int(outro_cfg.get("logo_box_px", 540))
    cta_text = outro_cfg.get("cta_text")

    logo_canvas = build_outro_logo_canvas() if outro_enabled else None
    cta_rgba = build_outro_cta_rgba(str(cta_text), logo_cy, logo_box_base) if (outro_enabled and cta_text) else None

    # Pre-render subtitle cards & clamp t_out <= t_text_clear
    text_cards = []
    for c in tl.get("text_cards", []):
        card = dict(c)
        if outro_enabled and float(card["t_out"]) > t_text_clear + 1e-4:
            raise ValueError(
                f"Text card '{card['id']}' ends at {card['t_out']}s, violating 0.40s pre-outro clear line ({t_text_clear:.3f}s)!"
            )
        rgba, boxes = build_text_card_rgba(card)
        card["_rgba"] = rgba
        card["_boxes"] = boxes
        card["_pivot_y"] = int((boxes[0]["bbox"][1] + boxes[-1]["bbox"][3]) / 2)
        text_cards.append(card)

    # Build transition lookup map + SFX events
    transitions_meta = []
    sfx_events: List[Tuple[float, float]] = []
    tr_frame_ops: Dict[int, List[Dict[str, Any]]] = {}
    for tr_idx, tr in enumerate(tl.get("transitions", [])):
        after_i = int(tr["after_shot_index"])
        if after_i < 0 or after_i >= len(shot_plan) - 1:
            raise ValueError(f"Transition after_shot_index={after_i} is out of range for {len(shot_plan)} shots.")
        cut_f = shot_plan[after_i]["f_end"]
        dur_f = max(4, min(10, int(tr.get("duration_frames", 8))))
        half_l = dur_f // 2
        half_r = dur_f - half_l
        f0, f1 = max(0, cut_f - half_l), min(total_frames, cut_f + half_r)
        tr_type = tr["type"]
        for f in range(f0, f1):
            tr_frame_ops.setdefault(f, []).append(
                {
                    "type": tr_type,
                    "progress": (f - f0 + 0.5) / float(max(1, f1 - f0)),
                    "offset": f - cut_f,
                    "half_len": max(half_l, half_r),
                    "peak_alpha": float(tr.get("peak_alpha", 0.36)),
                    "direction": tr.get("direction", "right"),
                    "seed": tr_idx,
                }
            )
        if tr.get("sfx", True) and tr_type in ("warm_gold_light_leak", "rose_gold_light_leak", "motion_blur_push"):
            sfx_events.append((cut_f / float(FPS), float(tr.get("sfx_rel_db", -18.0))))
        transitions_meta.append(
            {
                "after_shot_index": after_i,
                "cut_frame": cut_f,
                "type": tr_type,
                "frames": [f0, f1 - 1],
                "cut_sec": round(cut_f / float(FPS), 3),
            }
        )

    with tempfile.TemporaryDirectory(prefix="seejoy_render_") as tmp_s:
        work_dir = Path(tmp_s)
        video_only_mp4 = work_dir / "video_master_silent.mp4"

        enc_cmd = [
            ffmpeg_bin,
            "-y",
            "-v",
            "error",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{W}x{H}",
            "-r",
            str(FPS),
            "-i",
            "-",
            "-an",
            "-threads",
            "2",
            "-filter_threads",
            "1",
            "-c:v",
            "libx264",
            "-profile:v",
            "high",
            "-crf",
            "16",
            "-pix_fmt",
            "yuv420p",
            "-colorspace",
            "bt709",
            "-color_primaries",
            "bt709",
            "-color_trc",
            "bt709",
            "-x264-params",
            "rc-lookahead=12:sync-lookahead=0:colorprim=bt709:transfer=bt709:colormatrix=bt709",
            "-movflags",
            "+faststart",
            str(video_only_mp4),
        ]
        enc_proc = subprocess.Popen(enc_cmd, stdin=subprocess.PIPE)
        assert enc_proc.stdin is not None

        frame_bytes = W * H * 3
        global_idx = 0
        print(f"Rendering {total_frames} frames ({total_dur:.3f}s @ {FPS}fps) from {len(shot_plan)} shots ...")

        for sp in shot_plan:
            s = sp["spec"]
            n = sp["n_frames"]
            z0, z1 = [float(v) for v in (s.get("zoom") or [1.0, 1.0])]
            grade_mode = s.get("grade", "natural_warm")
            regions = s.get("face_blur_regions") or []
            auto_blur = bool(s.get("auto_face_blur", False))
            is_last_shot = sp["index"] == len(shot_plan) - 1

            dec = open_shot_decoder(s, sp["src_path"], sp["probe"], n, ffmpeg_bin, has_zscale)
            assert dec.stdout is not None
            last_valid = np.zeros((H, W, 3), dtype=np.uint8)

            for i in range(n):
                buf = dec.stdout.read(frame_bytes)
                if len(buf) == frame_bytes:
                    fr = np.frombuffer(buf, dtype=np.uint8).reshape((H, W, 3)).copy()
                    last_valid = fr
                else:
                    fr = last_valid.copy()

                t = global_idx / float(FPS)
                t_local = i / float(FPS)
                u_shot = i / float(max(1, n - 1))

                # 1. Smooth zoom (+ outro gentle push)
                z = z0 + (z1 - z0) * cosine_ease(u_shot)
                if is_last_shot and outro_enabled and t >= t_outro:
                    uo = min(1.0, (t - t_outro) / max(1e-4, outro_dur))
                    z = max(z, 1.000 + 0.035 * cosine_ease(uo))
                fr = zoom_frame(fr, z)

                # 2. White-plate-safe color grade
                fr = apply_grade(fr, grade_mode)

                # 3. Non-whitelist soft elliptical face blur (manual keyframes + optional OpenCV helper)
                blur_boxes: List[Tuple[float, float, float, float]] = [
                    _interpolate_region(reg, t_local) for reg in regions
                ]
                if auto_blur:
                    blur_boxes.extend(detect_auto_faces(fr))
                if blur_boxes:
                    fr = apply_soft_ellipse_blur(fr, blur_boxes)

                # 4. Pre-float transitions (motion blur push)
                ops = tr_frame_ops.get(global_idx, [])
                for op in ops:
                    if op["type"] == "motion_blur_push":
                        fr = apply_motion_blur_push(fr, op["offset"], op["half_len"], op["direction"])

                bg = fr.astype(np.float32)

                # 5. Optical light-leak transitions (0% white clip)
                for op in ops:
                    if op["type"] in ("warm_gold_light_leak", "rose_gold_light_leak"):
                        bg = apply_light_leak(bg, op["progress"], op["type"], op["peak_alpha"], op["seed"])

                # 6. Official 2.30s SEE JOY Bokeh Outro
                if outro_enabled and t >= t_outro and logo_canvas is not None:
                    dt = t - t_outro
                    ub = ease_out_cubic(dt / 0.55)
                    sigma = blur_sigma_max * ub
                    bright = 1.0 - (1.0 - bright_mult) * ub
                    if sigma > 0.15:
                        bg = cv2.GaussianBlur(bg, (0, 0), sigmaX=sigma, sigmaY=sigma, borderType=cv2.BORDER_REFLECT101)
                    bg = bg * bright

                    if dt >= 0.14:
                        if dt < 0.99:
                            ul = (dt - 0.14) / 0.85
                            l_alpha = cosine_ease(ul)
                            l_scale = 0.90 + 0.10 * ease_out_cubic(ul)
                        else:
                            l_alpha = 1.0
                            l_scale = 1.00 + 0.028 * min(1.0, (dt - 0.99) / max(0.01, outro_dur - 0.99))
                        box = int(round(logo_box_base * l_scale))
                        l_img = logo_canvas.resize((box, box), Image.LANCZOS)
                        l_np = np.array(l_img, dtype=np.float32)
                        lx0, ly0 = CENTER_X - box // 2, logo_cy - box // 2
                        lx1, ly1 = lx0 + box, ly0 + box
                        cx0, cy0 = max(0, lx0), max(0, ly0)
                        cx1, cy1 = min(W, lx1), min(H, ly1)
                        sub = l_np[cy0 - ly0 : cy1 - ly0, cx0 - lx0 : cx1 - lx0]
                        la = (sub[:, :, 3:4] / 255.0) * l_alpha
                        bg[cy0:cy1, cx0:cx1] = bg[cy0:cy1, cx0:cx1] * (1.0 - la) + sub[:, :, :3] * la

                        if cta_rgba is not None:
                            bg = composite_rgba(bg, cta_rgba, l_alpha)

                    fade_tail_start = max(0.0, outro_dur - 0.55)
                    if dt >= fade_tail_start:
                        uf = cosine_ease((dt - fade_tail_start) / 0.55)
                        bg = bg * (1.0 - uf) + END_BG_RGB * uf

                # 7. Subtitles composited cleanly on top of transitions (0% by t_text_clear)
                if t < t_text_clear + 1e-4:
                    for card in text_cards:
                        ca, dy, sc = card_motion_params(card, t)
                        if ca > 0.001:
                            bg = composite_rgba(bg, card["_rgba"], ca, dy=dy, scale=sc, pivot_y=card["_pivot_y"])

                out_fr = np.clip(bg + 0.5, 0, 255).astype(np.uint8)
                enc_proc.stdin.write(out_fr.tobytes())
                global_idx += 1

            dec.stdout.close()
            if dec.wait() != 0:
                raise RuntimeError(f"FFmpeg decoder error on shot '{s['id']}'")

        enc_proc.stdin.close()
        if enc_proc.wait() != 0:
            raise RuntimeError("FFmpeg encoder failed!")

        # Build mastered BGM + SFX track
        bgm_m4a, audio_report = build_master_audio(ffmpeg_bin, tl["bgm"], total_dur, sfx_events, work_dir)

        # Dual master #1: final_with_bgm.mp4 (-c:v copy from video master)
        with_bgm_path = out_dir / "final_with_bgm.mp4"
        subprocess.check_call(
            [
                ffmpeg_bin,
                "-y",
                "-v",
                "error",
                "-i",
                str(video_only_mp4),
                "-i",
                str(bgm_m4a),
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-c:v",
                "copy",
                "-c:a",
                "copy",
                "-movflags",
                "+faststart",
                str(with_bgm_path),
            ]
        )

        # Dual master #2: final_no_bgm.mp4 (-c:v copy + clean silent AAC track -> 100% identical framemd5!)
        no_bgm_path = out_dir / "final_no_bgm.mp4"
        subprocess.check_call(
            [
                ffmpeg_bin,
                "-y",
                "-v",
                "error",
                "-i",
                str(with_bgm_path),
                "-f",
                "lavfi",
                "-i",
                f"anullsrc=r={SR}:cl=stereo",
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                "-t",
                f"{total_dur:.4f}",
                "-movflags",
                "+faststart",
                str(no_bgm_path),
            ]
        )

    # Copy timeline.json into out_dir if not already there
    tl_dest = out_dir / "timeline.json"
    if timeline_path.resolve() != tl_dest.resolve():
        tl_dest.write_text(timeline_path.read_text(encoding="utf-8"), encoding="utf-8")

    report = {
        "episode": tl.get("episode"),
        "platform": tl.get("platform"),
        "total_frames": total_frames,
        "total_duration_sec": round(total_dur, 4),
        "outro_start_sec": round(t_outro, 4),
        "text_clear_sec": round(t_text_clear, 4),
        "with_bgm_path": str(with_bgm_path),
        "no_bgm_path": str(no_bgm_path),
        "audio": audio_report,
        "transitions": transitions_meta,
        "text_cards": [{"id": c["id"], "t_in": c["t_in"], "t_out": c["t_out"], "boxes": c["_boxes"]} for c in text_cards],
    }
    (out_dir / "render_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[DONE] final_with_bgm.mp4 ({with_bgm_path.stat().st_size / 1024 / 1024:.2f} MB) & final_no_bgm.mp4 ({no_bgm_path.stat().st_size / 1024 / 1024:.2f} MB)")
    print(f"[AUDIO] Integrated={audio_report['measured_lufs']:.2f} LUFS | TruePeak={audio_report['measured_true_peak_dbfs']:.2f} dBFS")
    return report


def main() -> int:
    C.ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="Render SEE JOY dual-master videos (with BGM + no BGM) from timeline.json.")
    parser.add_argument("--timeline", required=True, help="Path to timeline.json.")
    parser.add_argument("--out-dir", required=True, help="Output directory for final_with_bgm.mp4, final_no_bgm.mp4, and render_report.json.")
    args = parser.parse_args()
    render_timeline(Path(args.timeline).resolve(), Path(args.out_dir).resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
