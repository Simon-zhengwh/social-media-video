#!/usr/bin/env python3
"""Objective QA hard validator + 54-frame overview sheet + key zoomed frames generator."""

from __future__ import annotations

import argparse
import json
import re
import struct
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

import cv2
import numpy as np
from PIL import Image, ImageDraw

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import _common as C

W, H, FPS = 1080, 1920, 30


def check_faststart(path: Path) -> bool:
    names: List[str] = []
    fsize = path.stat().st_size
    with path.open("rb") as f:
        pos = 0
        while pos < fsize:
            f.seek(pos)
            hdr = f.read(8)
            if len(hdr) < 8:
                break
            sz, typ_b = struct.unpack(">I4s", hdr)
            typ = typ_b.decode("latin1")
            if sz == 1:
                sz = struct.unpack(">Q", f.read(8))[0]
            elif sz == 0:
                sz = fsize - pos
            names.append(typ)
            if sz <= 0:
                break
            pos += sz
    return "moov" in names and "mdat" in names and names.index("moov") < names.index("mdat")


def get_framemd5(ffmpeg_bin: str, path: Path) -> List[str]:
    out = subprocess.check_output(
        [ffmpeg_bin, "-v", "error", "-threads", "1", "-i", str(path), "-map", "0:v:0", "-f", "framemd5", "-"],
        text=True,
    )
    return [ln.strip() for ln in out.splitlines() if ln.strip() and not ln.startswith("#")]


def rms_db(arr: np.ndarray) -> float:
    if len(arr) == 0:
        return -120.0
    return float(20.0 * np.log10(np.sqrt(np.mean(arr ** 2)) + 1e-12))


def compute_subtitle_gaps(tl: Dict[str, Any], total_dur: float) -> Tuple[int, float, List[float]]:
    cards = sorted(tl.get("text_cards", []), key=lambda c: float(c["t_in"]))
    outro_cfg = tl.get("outro") or {}
    outro_dur = float(outro_cfg.get("duration_sec", 2.30)) if outro_cfg.get("enabled", True) else 0.0
    body_end = max(0.0, total_dur - outro_dur - 0.40)
    if not cards:
        return 0, round(body_end, 3), [round(body_end, 3)]
    gaps = [max(0.0, float(cards[0]["t_in"]))]
    for a, b in zip(cards, cards[1:]):
        gaps.append(max(0.0, float(b["t_in"]) - float(a["t_out"])))
    gaps.append(max(0.0, body_end - float(cards[-1]["t_out"])))
    gaps_r = [round(g, 3) for g in gaps]
    return len(cards), max(gaps_r), gaps_r


def run_verify(out_dir: Path, timeline_path: Path) -> Dict[str, Any]:
    ffmpeg_bin = C.find_binary("ffmpeg")
    with_bgm = out_dir / "final_with_bgm.mp4"
    no_bgm = out_dir / "final_no_bgm.mp4"
    if not with_bgm.is_file() or not no_bgm.is_file():
        raise FileNotFoundError(f"Expected both final_with_bgm.mp4 and final_no_bgm.mp4 in {out_dir}")

    tl = json.loads(timeline_path.read_text(encoding="utf-8"))
    frames_dir = out_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    for old in frames_dir.glob("*.jpg"):
        old.unlink()

    p_bg = C.ffprobe_media(with_bgm)
    p_no = C.ffprobe_media(no_bgm)
    v_bg = [s for s in p_bg["raw"]["streams"] if s["codec_type"] == "video"][0]
    a_bg = [s for s in p_bg["raw"]["streams"] if s["codec_type"] == "audio"][0]

    fs_bg = check_faststart(with_bgm)
    fs_no = check_faststart(no_bgm)

    md5_bg = get_framemd5(ffmpeg_bin, with_bgm)
    md5_no = get_framemd5(ffmpeg_bin, no_bgm)
    md5_match = len(md5_bg) > 0 and md5_bg == md5_no

    v_dur = float(v_bg.get("duration") or p_bg["duration_sec"])
    a_dur = float(a_bg.get("duration") or v_dur)
    av_delta_ms = abs(v_dur - a_dur) * 1000.0
    total_frames = len(md5_bg)

    # Audio loudness & body continuity check
    ebur = subprocess.run(
        [ffmpeg_bin, "-hide_banner", "-threads", "1", "-i", str(with_bgm), "-vn", "-af", "ebur128=peak=true", "-f", "null", "-"],
        capture_output=True,
        text=True,
    ).stderr
    m_i = re.search(r"Integrated loudness:\s*\n\s*I:\s*([-\d.]+)\s*LUFS", ebur)
    m_lra = re.search(r"Loudness range:\s*\n\s*LRA:\s*([-\d.]+)\s*LU", ebur)
    m_tp = re.search(r"True peak:\s*\n\s*Peak:\s*([-\d.]+)\s*dBFS", ebur)
    lufs_i = float(m_i.group(1)) if m_i else -99.0
    lra = float(m_lra.group(1)) if m_lra else 0.0
    true_peak = float(m_tp.group(1)) if m_tp else 0.0

    pcm = subprocess.check_output(
        [ffmpeg_bin, "-v", "error", "-threads", "1", "-i", str(with_bgm), "-vn", "-ar", "48000", "-ac", "2", "-f", "f32le", "-"]
    )
    aud = np.frombuffer(pcm, dtype=np.float32).reshape((-1, 2))
    sr = 48000
    tail_50ms_db = rms_db(aud[-int(0.05 * sr) :])
    body_end_s = max(0.5, v_dur - 1.5)
    body_wins = [rms_db(aud[s0 : s0 + int(0.2 * sr)]) for s0 in range(int(0.2 * sr), int(body_end_s * sr), int(0.1 * sr))]
    min_body_200ms_db = min(body_wins) if body_wins else -120.0

    # Black & freeze detect (ignore intentional final 0.7s fade-to-dark outro tail)
    bf_out = subprocess.run(
        [ffmpeg_bin, "-hide_banner", "-threads", "1", "-i", str(no_bgm), "-vf", "blackdetect=d=0.08:pix_th=0.10,freezedetect=n=-60dB:d=0.20", "-f", "null", "-"],
        capture_output=True,
        text=True,
    ).stderr
    black_events = [
        {"start": float(a), "end": float(b), "dur": float(c)}
        for a, b, c in re.findall(r"black_start:([\d.]+)\s+black_end:([\d.]+)\s+black_duration:([\d.]+)", bf_out)
        if float(a) < max(0.0, v_dur - 0.75)
    ]
    freeze_events = [float(x) for x in re.findall(r"freeze_start:\s*([\d.]+)", bf_out) if float(x) < max(0.0, v_dur - 0.75)]

    # Determine key frames to export & transition frame sets
    shot_boundaries: List[Tuple[int, int, Dict[str, Any]]] = []
    fc = 0
    for s in tl.get("shots", []):
        nf = max(1, int(round(float(s["duration_sec"]) * FPS)))
        shot_boundaries.append((fc, fc + nf, s))
        fc += nf

    key_frame_map: Dict[int, str] = {}
    for c in tl.get("text_cards", []):
        mid_f = int(round(((float(c["t_in"]) + float(c["t_out"])) / 2.0) * FPS))
        mid_f = max(0, min(total_frames - 1, mid_f))
        key_frame_map[mid_f] = f"text_{c['id']}_f{mid_f:03d}.jpg"

    tr_frame_set = set()
    for idx_t, tr in enumerate(tl.get("transitions", [])):
        ai = int(tr["after_shot_index"])
        if 0 <= ai < len(shot_boundaries):
            cut_f = shot_boundaries[ai][1]
            df = int(tr.get("duration_frames", 8))
            f0 = max(0, cut_f - df // 2)
            f1 = min(total_frames, f0 + df)
            for ff in range(f0, f1):
                tr_frame_set.add(ff)
            pk_f = max(0, min(total_frames - 1, cut_f))
            key_frame_map[pk_f] = f"tr_{idx_t + 1:02d}_{tr['type']}_f{pk_f:03d}.jpg"

    for f0, f1, s in shot_boundaries:
        if s.get("face_blur_regions") or s.get("auto_face_blur"):
            mf = max(0, min(total_frames - 1, (f0 + f1) // 2))
            key_frame_map[mf] = f"faceblur_{s['id']}_f{mf:03d}.jpg"

    outro_cfg = tl.get("outro") or {}
    if outro_cfg.get("enabled", True):
        odur = float(outro_cfg.get("duration_sec", 2.30))
        t_out = max(0.0, v_dur - odur)
        for label, ts in [
            ("outro_01_ramp", t_out + 0.30),
            ("outro_02_logo_hold", t_out + 1.25),
            ("outro_03_end", v_dur - (1.0 / FPS)),
        ]:
            ff = max(0, min(total_frames - 1, int(round(ts * FPS))))
            key_frame_map[ff] = f"{label}_f{ff:03d}.jpg"

    # 54 evenly spaced indices across [0, total_frames - 1]
    sheet_indices = [int(round(k * (total_frames - 1) / 53.0)) for k in range(54)] if total_frames > 1 else [0] * 54
    sheet_needed = set(sheet_indices)
    sampled_tiles: Dict[int, Image.Image] = {}

    # Stream video once for 54-frame sheet, key frames, sharpness & white-clip measurement
    dec = subprocess.Popen(
        [ffmpeg_bin, "-v", "error", "-threads", "1", "-i", str(no_bgm), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        stdout=subprocess.PIPE,
    )
    assert dec.stdout is not None
    frame_bytes = W * H * 3
    max_white_clip_pct = 0.0
    laps: List[float] = []

    idx = 0
    while True:
        buf = dec.stdout.read(frame_bytes)
        if len(buf) < frame_bytes:
            break
        fr = np.frombuffer(buf, dtype=np.uint8).reshape((H, W, 3))

        if idx in tr_frame_set:
            wpct = float((fr.min(axis=2) >= 254).mean() * 100.0)
            if wpct > max_white_clip_pct:
                max_white_clip_pct = wpct

        if idx % 6 == 0 and idx < max(1, total_frames - int(2.3 * FPS)):
            g = cv2.cvtColor(fr, cv2.COLOR_RGB2GRAY)
            laps.append(float(cv2.Laplacian(g, cv2.CV_64F).var()))

        if idx in key_frame_map:
            Image.fromarray(fr).save(frames_dir / key_frame_map[idx], quality=92)

        if idx in sheet_needed and idx not in sampled_tiles:
            tile = Image.fromarray(fr).resize((180, 320), Image.LANCZOS)
            d = ImageDraw.Draw(tile)
            d.rectangle([0, 0, 118, 20], fill=(0, 0, 0))
            d.text((4, 3), f"f{idx:03d} {idx / FPS:.2f}s", fill=(255, 226, 120))
            sampled_tiles[idx] = tile

        idx += 1

    dec.stdout.close()
    dec.wait()

    # Compose 54-frame sheet (9 cols x 6 rows -> 1620 x 1920, scaled cleanly if needed)
    cols, rows = 9, 6
    tw, th = 180, 320
    sheet = Image.new("RGB", (cols * tw, rows * th), (12, 12, 14))
    for pos, fi in enumerate(sheet_indices[:54]):
        tile = sampled_tiles.get(fi)
        if tile is not None:
            sheet.paste(tile, ((pos % cols) * tw, (pos // cols) * th))
    sheet_path = out_dir / "qa_sheet_54.jpg"
    sheet.save(sheet_path, format="JPEG", quality=88, optimize=True)

    # Subtitle density & gap evaluation
    n_cards, max_gap_sec, all_gaps = compute_subtitle_gaps(tl, v_dur)
    style_mode = tl.get("style_mode", "standard")
    if style_mode == "cinematic_ambient":
        sub_density_ok = 2 <= n_cards <= 6
    else:
        sub_density_ok = (4 <= n_cards <= 6) and (max_gap_sec <= 4.5 + 1e-6)

    hard_checks = {
        "resolution_1080x1920": (int(v_bg["width"]) == 1080 and int(v_bg["height"]) == 1920),
        "cfr_30fps": (v_bg.get("r_frame_rate") == "30/1" and v_bg.get("avg_frame_rate") == "30/1"),
        "pix_fmt_yuv420p": (v_bg.get("pix_fmt") == "yuv420p"),
        "bt709_vui_complete": (
            v_bg.get("color_space") == "bt709"
            and v_bg.get("color_primaries") == "bt709"
            and v_bg.get("color_transfer") == "bt709"
        ),
        "faststart_both": (fs_bg and fs_no),
        "framemd5_identical": md5_match,
        "av_sync_within_60ms": (av_delta_ms <= 60.0),
        "lufs_in_range": (-16.0 <= lufs_i <= -14.0),
        "true_peak_below_minus1": (true_peak < -1.0),
        "no_body_black_events": (len(black_events) == 0),
        "no_body_freeze_events": (len(freeze_events) == 0),
        "transition_zero_white_clip": (max_white_clip_pct <= 0.5),
        "subtitle_density_and_gap": sub_density_ok,
    }
    hard_pass = all(hard_checks.values())

    metrics = {
        "episode": tl.get("episode"),
        "style_mode": style_mode,
        "hard_pass": hard_pass,
        "hard_checks": hard_checks,
        "video": {
            "width": int(v_bg["width"]),
            "height": int(v_bg["height"]),
            "r_frame_rate": v_bg.get("r_frame_rate"),
            "avg_frame_rate": v_bg.get("avg_frame_rate"),
            "pix_fmt": v_bg.get("pix_fmt"),
            "color_space": v_bg.get("color_space"),
            "color_primaries": v_bg.get("color_primaries"),
            "color_transfer": v_bg.get("color_transfer"),
            "total_frames": total_frames,
            "duration_sec": round(v_dur, 4),
            "faststart_with_bgm": fs_bg,
            "faststart_no_bgm": fs_no,
            "framemd5_identical": md5_match,
            "body_sharpness_lap_median": round(float(np.median(laps)), 1) if laps else 0.0,
        },
        "audio": {
            "duration_sec": round(a_dur, 4),
            "av_delta_ms": round(av_delta_ms, 2),
            "integrated_lufs": round(lufs_i, 2),
            "lra_lu": round(lra, 2),
            "true_peak_dbfs": round(true_peak, 2),
            "tail_50ms_dbfs": round(tail_50ms_db, 2),
            "min_body_200ms_dbfs": round(min_body_200ms_db, 2),
        },
        "subtitles": {
            "card_count": n_cards,
            "max_no_text_gap_sec": max_gap_sec,
            "gaps_sec": all_gaps,
        },
        "transitions": {
            "count": len(tl.get("transitions", [])),
            "max_white_clip_pct": round(max_white_clip_pct, 4),
        },
        "anomalies": {
            "black_events": black_events,
            "freeze_events": freeze_events,
        },
        "artifacts": {
            "qa_sheet_54": str(sheet_path),
            "key_frames": sorted(str(p) for p in frames_dir.glob("*.jpg")),
        },
    }

    out_json = out_dir / "qa_metrics.json"
    out_json.write_text(json.dumps(metrics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"QA hard_pass={hard_pass} | frames={total_frames} | LUFS={lufs_i:.2f} | TP={true_peak:.2f} dBFS | white_clip={max_white_clip_pct:.3f}% | cards={n_cards} (max_gap={max_gap_sec}s)")
    for k, ok in hard_checks.items():
        if not ok:
            print(f"  [FAIL] {k}")
    print(f"Wrote {out_json} and {sheet_path} (+ {len(metrics['artifacts']['key_frames'])} key frames)")
    return metrics


def main() -> int:
    C.ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="Run objective QA checks and generate 54-frame overview + zoomed key frames.")
    parser.add_argument("--out-dir", required=True, help="Directory containing final_with_bgm.mp4 & final_no_bgm.mp4.")
    parser.add_argument("--timeline", default=None, help="Path to timeline.json (defaults to <out-dir>/timeline.json).")
    args = parser.parse_args()

    out_dir = Path(args.out_dir).resolve()
    tl_path = Path(args.timeline).resolve() if args.timeline else (out_dir / "timeline.json")
    metrics = run_verify(out_dir, tl_path)
    return 0 if metrics["hard_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
