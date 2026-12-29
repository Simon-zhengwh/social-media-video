#!/usr/bin/env python3
"""Download 540p preview videos (falling back to media_url) into .cache/previews/ and build timestamped scout contact sheets (<=1440px, <1MB JPEG)."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx
import numpy as np
from PIL import Image, ImageDraw

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import _common as C


def _cache_filename(clip: Dict[str, Any], url: str, is_preview: bool) -> str:
    cid = str(clip.get("media_id") or clip.get("id") or "clip")
    h = hashlib.sha1(url.encode("utf-8")).hexdigest()[:10]
    tag = "p540" if is_preview else "src"
    safe_cid = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in cid)[:48]
    return f"{safe_cid}_{tag}_{h}.mp4"


def download_preview(clip: Dict[str, Any], cache_dir: Path, timeout: float = 60.0) -> Tuple[Path, str]:
    preview_url = clip.get("preview_video_url")
    media_url = clip.get("media_url")
    url = preview_url or media_url
    is_preview = bool(preview_url)
    if not url:
        raise ValueError(f"Clip {clip.get('id')} has neither preview_video_url nor media_url")

    # Local path passthrough for offline/mock scouting
    if not str(url).startswith(("http://", "https://")):
        local_p = Path(str(url))
        if not local_p.is_file():
            raise FileNotFoundError(f"Local preview path not found: {local_p}")
        return local_p, "local"

    dest = cache_dir / _cache_filename(clip, str(url), is_preview)
    if dest.is_file() and dest.stat().st_size > 1024:
        return dest, ("preview_cache" if is_preview else "media_cache")

    tmp = dest.with_suffix(".part")
    with httpx.stream("GET", str(url), follow_redirects=True, timeout=timeout) as resp:
        resp.raise_for_status()
        with tmp.open("wb") as f:
            for chunk in resp.iter_bytes(chunk_size=131072):
                f.write(chunk)
    tmp.replace(dest)
    return dest, ("preview_540p" if is_preview else "media_fallback")


def extract_frame(video_path: Path, timestamp_sec: float, tile_w: int, tile_h: int) -> Image.Image:
    ffmpeg = C.find_binary("ffmpeg")
    vf = f"scale={tile_w}:{tile_h}:force_original_aspect_ratio=decrease,pad={tile_w}:{tile_h}:(ow-iw)/2:(oh-ih)/2:color=black"
    cmd = [
        ffmpeg,
        "-v",
        "error",
        "-threads",
        "1",
        "-ss",
        f"{max(0.0, timestamp_sec):.3f}",
        "-i",
        str(video_path),
        "-frames:v",
        "1",
        "-vf",
        vf,
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-",
    ]
    raw = subprocess.check_output(cmd)
    expected = tile_w * tile_h * 3
    if len(raw) < expected:
        return Image.new("RGB", (tile_w, tile_h), (24, 24, 24))
    arr = np.frombuffer(raw[:expected], dtype=np.uint8).reshape((tile_h, tile_w, 3))
    return Image.fromarray(arr)


def save_bounded_jpeg(img: Image.Image, out_path: Path, max_dim: int = 1440, max_bytes: int = 980_000) -> int:
    w, h = img.size
    if max(w, h) > max_dim:
        scale = max_dim / float(max(w, h))
        img = img.resize((max(1, int(round(w * scale))), max(1, int(round(h * scale)))), Image.LANCZOS)
    for quality in (88, 82, 76, 68, 60, 52):
        img.save(out_path, format="JPEG", quality=quality, optimize=True)
        sz = out_path.stat().st_size
        if sz <= max_bytes:
            return sz
    return out_path.stat().st_size


def build_contact_sheet(
    clips: List[Dict[str, Any]],
    cache_dir: Path,
    out_dir: Path,
    samples_per_clip: int = 4,
    clips_per_sheet: int = 6,
) -> List[Dict[str, Any]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    tile_w, tile_h = 280, 210
    header_h = 28
    row_h = tile_h + header_h
    sheet_w = min(1440, samples_per_clip * tile_w)

    manifest: List[Dict[str, Any]] = []
    n_sheets = max(1, math.ceil(len(clips) / clips_per_sheet))

    for s_idx in range(n_sheets):
        batch = clips[s_idx * clips_per_sheet : (s_idx + 1) * clips_per_sheet]
        if not batch:
            continue
        sheet_h = len(batch) * row_h
        canvas = Image.new("RGB", (sheet_w, sheet_h), (16, 16, 18))
        draw = ImageDraw.Draw(canvas)

        sheet_entries = []
        for r_idx, clip in enumerate(batch):
            cid = str(clip.get("id") or f"clip_{r_idx}")
            start_s = float(clip.get("start_sec") or 0.0)
            end_s = float(clip.get("end_sec") or (start_s + 4.0))
            if end_s <= start_s:
                end_s = start_s + 2.0
            y0 = r_idx * row_h
            draw.rectangle([0, y0, sheet_w, y0 + header_h], fill=(28, 30, 36))
            mname = str(clip.get("media_name") or "")[:36]
            gid = str(clip.get("group_id") or "-")[:18]
            label = f"{cid} | {mname} | [{start_s:.1f}s-{end_s:.1f}s] | grp={gid}"
            draw.text((8, y0 + 7), label, fill=(255, 244, 210))

            try:
                vpath, src_kind = download_preview(clip, cache_dir)
                span = max(0.2, end_s - start_s)
                if samples_per_clip == 1:
                    ts_list = [start_s + span * 0.5]
                else:
                    ts_list = [start_s + span * (0.08 + 0.84 * k / (samples_per_clip - 1)) for k in range(samples_per_clip)]
                for k, ts in enumerate(ts_list):
                    tile = extract_frame(vpath, ts, tile_w, tile_h)
                    td = ImageDraw.Draw(tile)
                    td.rectangle([0, 0, 86, 20], fill=(0, 0, 0))
                    td.text((5, 4), f"{ts:.2f}s", fill=(255, 224, 120))
                    canvas.paste(tile, (k * tile_w, y0 + header_h))
                sheet_entries.append({"clip_id": cid, "source_kind": src_kind, "timestamps": [round(t, 2) for t in ts_list], "ok": True})
            except Exception as exc:
                draw.text((12, y0 + header_h + 24), f"ERR: {str(exc)[:110]}", fill=(255, 110, 110))
                sheet_entries.append({"clip_id": cid, "ok": False, "error": str(exc)})

        out_jpg = out_dir / f"scout_sheet_{s_idx + 1:02d}.jpg"
        sz = save_bounded_jpeg(canvas, out_jpg, max_dim=1440, max_bytes=980_000)
        manifest.append({
            "sheet": str(out_jpg),
            "bytes": sz,
            "clips": sheet_entries,
        })
        print(f"Wrote {out_jpg} ({sz / 1024:.1f} KB, {len(batch)} clips)")

    return manifest


def main() -> int:
    C.ensure_utf8_stdio()
    parser = argparse.ArgumentParser(
        description="Download 540p previews into .cache/previews/ and generate timestamped scout sheets (<=1440px, <1MB JPEG)."
    )
    parser.add_argument("--candidates", required=True, help="Path to JSON produced by fetch_clips.py.")
    parser.add_argument("--out-dir", required=True, help="Directory to write scout_sheet_*.jpg and scout_manifest.json.")
    parser.add_argument("--max-clips", type=int, default=24, help="Maximum candidate clips to scout (default: 24).")
    parser.add_argument("--samples-per-clip", type=int, default=4, help="Frames sampled per clip (default: 4).")
    parser.add_argument("--clips-per-sheet", type=int, default=6, help="Rows per contact sheet (default: 6).")
    args = parser.parse_args()

    data = json.loads(Path(args.candidates).read_text(encoding="utf-8"))
    clips = data.get("items", data) if isinstance(data, dict) else data
    clips = clips[: max(1, args.max_clips)]

    cache_dir = C.get_cache_dir() / "previews"
    cache_dir.mkdir(parents=True, exist_ok=True)
    out_dir = Path(args.out_dir)

    manifest = build_contact_sheet(
        clips,
        cache_dir=cache_dir,
        out_dir=out_dir,
        samples_per_clip=args.samples_per_clip,
        clips_per_sheet=args.clips_per_sheet,
    )
    (out_dir / "scout_manifest.json").write_text(
        json.dumps({"sheets": manifest}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
