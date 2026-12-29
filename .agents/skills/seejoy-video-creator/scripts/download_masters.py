#!/usr/bin/env python3
"""Download ONLY selected clip_id HD masters (media_url) into .cache/masters/ and ffprobe fps/HDR/rotation."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

import httpx

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import _common as C


def _master_filename(clip: Dict[str, Any], url: str) -> str:
    cid = str(clip.get("media_id") or clip.get("id") or "master")
    h = hashlib.sha1(url.encode("utf-8")).hexdigest()[:10]
    safe = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in cid)[:48]
    return f"{safe}_{h}.mp4"


def download_master(clip: Dict[str, Any], masters_dir: Path, timeout: float = 180.0) -> Path:
    url = clip.get("media_url")
    if not url:
        raise ValueError(f"Clip {clip.get('id')} is missing media_url")
    if not str(url).startswith(("http://", "https://")):
        local_p = Path(str(url))
        if not local_p.is_file():
            raise FileNotFoundError(f"Local master file not found: {local_p}")
        return local_p

    dest = masters_dir / _master_filename(clip, str(url))
    if dest.is_file() and dest.stat().st_size > 10_000:
        return dest

    tmp = dest.with_suffix(".part")
    with httpx.stream("GET", str(url), follow_redirects=True, timeout=timeout) as resp:
        resp.raise_for_status()
        with tmp.open("wb") as f:
            for chunk in resp.iter_bytes(chunk_size=262144):
                f.write(chunk)
    tmp.replace(dest)
    return dest


def main() -> int:
    C.ensure_utf8_stdio()
    parser = argparse.ArgumentParser(
        description="On-demand HD master downloader + ffprobe inspector (true fps, HDR, rotation) for selected clip_ids."
    )
    parser.add_argument("--candidates", required=True, help="Candidates JSON from fetch_clips.py.")
    parser.add_argument("--clip-ids", required=True, help="Comma-separated list of selected clip_ids to download.")
    parser.add_argument("--out", required=True, help="Output JSON path for probed master metadata.")
    args = parser.parse_args()

    wanted = [x.strip() for x in args.clip_ids.split(",") if x.strip()]
    data = json.loads(Path(args.candidates).read_text(encoding="utf-8"))
    items = data.get("items", data) if isinstance(data, dict) else data
    by_id = {str(c.get("id") or c.get("clip_id")): c for c in items}

    masters_dir = C.get_cache_dir() / "masters"
    masters_dir.mkdir(parents=True, exist_ok=True)
    repo_root = C.get_repo_root()

    probed: List[Dict[str, Any]] = []
    for cid in wanted:
        if cid not in by_id:
            raise KeyError(f"Requested clip_id '{cid}' not found in {args.candidates}")
        clip = by_id[cid]
        local_path = download_master(clip, masters_dir)
        info = C.ffprobe_media(local_path)
        info.pop("raw", None)
        try:
            rel_path = str(local_path.resolve().relative_to(repo_root.resolve())).replace("\\", "/")
        except ValueError:
            rel_path = str(local_path)
        entry = {
            "clip_id": cid,
            "media_id": clip.get("media_id"),
            "media_name": clip.get("media_name"),
            "group_id": clip.get("group_id"),
            "bookmark_start_sec": clip.get("start_sec"),
            "bookmark_end_sec": clip.get("end_sec"),
            "source_path": rel_path,
            "slow_mo_allowed": info["true_fps"] >= 50.0,
            "probe": info,
        }
        probed.append(entry)
        print(
            f"[OK] {cid} -> {rel_path} | {info['display_width']}x{info['display_height']} "
            f"fps={info['true_fps']} hdr={info['is_hdr']} rot={info['rotation']} slow_mo={entry['slow_mo_allowed']}"
        )

    out_p = Path(args.out)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps({"masters": probed}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Saved master probe report -> {out_p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
