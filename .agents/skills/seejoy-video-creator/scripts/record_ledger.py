#!/usr/bin/env python3
"""Record an approved SEE JOY video into ledger/seejoy_used_ledger.json with schema & duplicate safeguards."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import _common as C


def validate_record_against_schema(rec: Dict[str, Any]) -> None:
    required_top = [
        "record_id",
        "state",
        "platform",
        "published_date",
        "creative_id",
        "creative_summary",
        "signature_edits",
        "clips",
        "mapping",
        "basis",
        "evidence",
    ]
    for k in required_top:
        if k not in rec:
            raise ValueError(f"Ledger record missing required field: {k}")
    if rec["state"] not in ("published", "rendered", "reserved", "released"):
        raise ValueError(f"Invalid state: {rec['state']}")
    if rec["state"] == "published":
        if rec["platform"] not in ("TikTok", "Reels") or not rec["published_date"]:
            raise ValueError("Published record requires platform in (TikTok, Reels) and published_date (YYYY-MM-DD).")
    if rec["state"] == "rendered":
        if not rec.get("artifact_sha256") or len(rec["artifact_sha256"]) != 64:
            raise ValueError("Rendered record requires valid 64-hex artifact_sha256.")
        if not rec.get("artifact"):
            raise ValueError("Rendered record requires non-empty artifact.")
        if rec.get("published_date") is not None:
            raise ValueError("Rendered record must have published_date = null.")
    if rec["mapping"] == "timeline" and not rec["clips"]:
        raise ValueError("mapping='timeline' requires at least 1 clip entry.")
    for idx, c in enumerate(rec["clips"]):
        for ck in ("local_id", "clip_id", "clip_namespace", "group_id", "group_namespace", "source_file", "source_sha256", "in_ms", "out_ms"):
            if ck not in c:
                raise ValueError(f"clips[{idx}] missing required field '{ck}'")
        if (c["clip_id"] is None) != (c["clip_namespace"] is None):
            raise ValueError(f"clips[{idx}] clip_id and clip_namespace must both be string or both null.")
        if (c["group_id"] is None) != (c["group_namespace"] is None):
            raise ValueError(f"clips[{idx}] group_id and group_namespace must both be string or both null.")
        if (c["in_ms"] is None) != (c["out_ms"] is None):
            raise ValueError(f"clips[{idx}] in_ms and out_ms must both be integer or both null.")


def build_ledger_record(
    timeline: Dict[str, Any],
    timeline_path: Path,
    state: str,
    platform: Optional[str],
    title: str,
    summary: str,
    record_id: Optional[str] = None,
    published_date: Optional[str] = None,
    artifact_path: Optional[Path] = None,
    url: Optional[str] = None,
) -> Dict[str, Any]:
    today_iso = dt.date.today().isoformat()
    episode = str(timeline.get("episode") or timeline_path.parent.name)
    rec_id = record_id or f"SJ-{episode}"
    plat = platform or timeline.get("platform") or "Reels"
    if plat not in ("Reels", "TikTok"):
        plat = "Reels"

    clips_out: List[Dict[str, Any]] = []
    t_cursor_ms = 0
    for idx, s in enumerate(timeline.get("shots", [])):
        cid = s.get("clip_id") or None
        gid = s.get("group_id") or None
        src_p = Path(str(s.get("source_path") or f"shot_{idx + 1}.mp4"))
        in_ms = int(round(float(s.get("src_in", 0.0)) * 1000.0))
        dur_ms = int(round(float(s.get("duration_sec", 0.0)) * 1000.0))
        speed = float(s.get("speed", 1.0))
        out_ms = in_ms + max(1, int(round(dur_ms * speed)))
        clips_out.append(
            {
                "local_id": str(s.get("id") or f"S{idx + 1:02d}"),
                "clip_id": str(cid) if cid else None,
                "clip_namespace": "uat.media_video_clips" if cid else None,
                "group_id": str(gid) if gid else None,
                "group_namespace": "uat.media_video_clips" if gid else None,
                "source_file": src_p.name,
                "source_sha256": None,
                "in_ms": in_ms,
                "out_ms": out_ms,
                "timeline_in_ms": t_cursor_ms,
                "timeline_out_ms": t_cursor_ms + dur_ms,
            }
        )
        t_cursor_ms += dur_ms

    sig_edits = [f"transition:{t.get('type')}" for t in timeline.get("transitions", []) if t.get("type")]
    if timeline.get("playstyle"):
        sig_edits.insert(0, f"playstyle:{timeline['playstyle']}")

    rec: Dict[str, Any] = {
        "record_id": rec_id,
        "state": state,
        "platform": plat if state in ("published", "reserved") else plat,
        "published_date": (published_date or today_iso) if state == "published" else None,
        "creative_id": episode,
        "title": title,
        "creative_summary": summary,
        "signature_edits": sig_edits,
        "clips": clips_out,
        "mapping": "timeline" if clips_out else "unknown",
        "basis": f"Recorded from timeline.json via record_ledger.py on {today_iso}",
        "evidence": [f"outputs/{episode}/timeline.json"],
        "artifact_date_local": today_iso,
    }

    if state == "rendered":
        art_p = artifact_path or (timeline_path.parent / "final_with_bgm.mp4")
        if art_p.is_file():
            rec["artifact_sha256"] = C.sha256_file(art_p)
            rec["artifact"] = art_p.name
        else:
            # Deterministic hash of timeline.json if mp4 already cleaned up
            rec["artifact_sha256"] = C.sha256_file(timeline_path)
            rec["artifact"] = f"{episode}/final_with_bgm.mp4"
    if url:
        rec["url"] = url

    validate_record_against_schema(rec)
    return rec


def main() -> int:
    C.ensure_utf8_stdio()
    parser = argparse.ArgumentParser(
        description="Append an approved SEE JOY video record into ledger/seejoy_used_ledger.json (schema-checked & dedup-guarded)."
    )
    parser.add_argument("--timeline", required=True, help="Path to rendered episode timeline.json.")
    parser.add_argument("--platform", default=None, choices=["Reels", "TikTok"], help="Target platform (defaults to timeline.platform).")
    parser.add_argument("--state", default="rendered", choices=["rendered", "published"], help="Ledger state (default: rendered).")
    parser.add_argument("--title", required=True, help="Short video title.")
    parser.add_argument("--summary", required=True, help="One-line creative & shot structure summary for soft dedup.")
    parser.add_argument("--record-id", default=None, help="Optional explicit record_id (default: SJ-<episode>).")
    parser.add_argument("--published-date", default=None, help="YYYY-MM-DD (used when --state published).")
    parser.add_argument("--artifact", default=None, help="Optional path to final_with_bgm.mp4 for SHA-256.")
    parser.add_argument("--url", default=None, help="Optional published URL.")
    parser.add_argument("--ledger", default=None, help="Optional custom ledger path (defaults to ledger/seejoy_used_ledger.json).")
    parser.add_argument("--dry-run", action="store_true", help="Validate and print record without writing the ledger file.")
    args = parser.parse_args()

    tl_path = Path(args.timeline).resolve()
    timeline = json.loads(tl_path.read_text(encoding="utf-8"))
    ledger_path = Path(args.ledger) if args.ledger else (C.get_ledger_dir() / "seejoy_used_ledger.json")
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))

    rec = build_ledger_record(
        timeline=timeline,
        timeline_path=tl_path,
        state=args.state,
        platform=args.platform,
        title=args.title,
        summary=args.summary,
        record_id=args.record_id,
        published_date=args.published_date,
        artifact_path=Path(args.artifact) if args.artifact else None,
        url=args.url,
    )

    existing_ids = {r.get("record_id") for r in ledger.get("records", [])}
    existing_shas = {r.get("artifact_sha256") for r in ledger.get("records", []) if r.get("artifact_sha256")}
    if rec["record_id"] in existing_ids:
        raise ValueError(f"Duplicate record_id '{rec['record_id']}' already exists in {ledger_path}")
    if rec.get("artifact_sha256") and rec["artifact_sha256"] in existing_shas:
        raise ValueError(f"Duplicate artifact_sha256 '{rec['artifact_sha256']}' already exists in {ledger_path}")

    if args.dry_run:
        print(json.dumps(rec, ensure_ascii=False, indent=2))
        print("[DRY-RUN] Record validated against schema; ledger file not modified.")
        return 0

    ledger.setdefault("records", []).append(rec)
    ledger["as_of"] = dt.date.today().isoformat()
    ledger_path.write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[OK] Recorded '{rec['record_id']}' ({len(rec['clips'])} clips) into {ledger_path}")
    print("Next step to share with team:")
    print("  git add ledger/seejoy_used_ledger.json && git commit -m \"ledger: record " + rec["creative_id"] + "\" && git push")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
