#!/usr/bin/env python3
"""Search SEE JOY video clips via PUT {VIDEO_API_BASE_URL}/api/video/clips/search with automatic dedup & blocklist filtering."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import _common as C

DEFAULT_SINGLE_PAGE_LIMIT = 100
DEFAULT_AUTO_PAGE_SIZE = 200
DEFAULT_MAX_PAGES = 50
DEFAULT_MAX_ITEMS = 10000


def load_blocklist(path: Optional[Path] = None) -> Tuple[Dict[str, str], List[Dict[str, str]]]:
    p = path or (C.get_ledger_dir() / "blocked_clips.json")
    if not p.is_file():
        return {}, []
    data = json.loads(p.read_text(encoding="utf-8"))
    clip_map = {
        item["clip_id"]: f"{item.get('reason_code', 'BLOCKED')}: {item.get('reason', '')}"
        for item in data.get("blocked_clips", [])
        if item.get("clip_id")
    }
    patterns = data.get("blocked_source_patterns", [])
    return clip_map, patterns


def _record_date(rec: Dict[str, Any]) -> Optional[dt.date]:
    for key in ("published_date", "artifact_date_local", "planned_date"):
        val = rec.get(key)
        if isinstance(val, str) and len(val) >= 10:
            try:
                return dt.date.fromisoformat(val[:10])
            except ValueError:
                pass
    for key in ("reserved_at",):
        val = rec.get(key)
        if isinstance(val, str) and len(val) >= 10:
            try:
                return dt.date.fromisoformat(val[:10])
            except ValueError:
                pass
    return None


def collect_cooldown_sets(
    ledger_path: Optional[Path] = None,
    cooldown_days: int = 30,
    reference_date: Optional[dt.date] = None,
) -> Tuple[Set[str], Set[str], Set[str]]:
    """Return (cooled_clip_ids, cooled_group_ids, cooled_source_files) active within cooldown_days."""
    p = ledger_path or (C.get_ledger_dir() / "seejoy_used_ledger.json")
    if not p.is_file():
        return set(), set(), set()
    data = json.loads(p.read_text(encoding="utf-8"))
    ref_day = reference_date or dt.date.today()
    cutoff = ref_day - dt.timedelta(days=cooldown_days)

    cooled_clips: Set[str] = set()
    cooled_groups: Set[str] = set()
    cooled_sources: Set[str] = set()

    for rec in data.get("records", []):
        state = rec.get("state")
        if state == "released":
            continue
        rdate = _record_date(rec)
        # Active reservation always cools; dated published/rendered records cool if >= cutoff
        in_window = (state == "reserved") or (rdate is not None and rdate >= cutoff)
        if not in_window:
            continue
        for c in rec.get("clips", []):
            if c.get("clip_id"):
                cooled_clips.add(str(c["clip_id"]))
            if c.get("group_id"):
                cooled_groups.add(str(c["group_id"]))
            if c.get("source_file"):
                cooled_sources.add(str(c["source_file"]).lower())

    return cooled_clips, cooled_groups, cooled_sources


def filter_clips(
    items: List[Dict[str, Any]],
    blocked_clips: Dict[str, str],
    blocked_patterns: List[Dict[str, str]],
    cooled_clips: Set[str],
    cooled_groups: Set[str],
    cooled_sources: Set[str],
    exclude_source_files: bool = False,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Filter candidate clips by blocklist, 30-day ledger cooldown, and group_id mutual exclusion."""
    eligible: List[Dict[str, Any]] = []
    filtered_out: List[Dict[str, Any]] = []

    for clip in items:
        cid = str(clip.get("id") or clip.get("clip_id") or "")
        gid = clip.get("group_id")
        mname = str(clip.get("media_name") or "")
        reason: Optional[str] = None

        if cid in blocked_clips:
            reason = f"blocklist:{blocked_clips[cid]}"
        else:
            for pat in blocked_patterns:
                token = str(pat.get("pattern") or "")
                if token and token.lower() in mname.lower():
                    reason = f"blocked_source_pattern:{pat.get('reason_code', 'BLOCKED')}:{token}"
                    break

        if reason is None and cid in cooled_clips:
            reason = "ledger_cooldown:clip_id"
        elif reason is None and gid and str(gid) in cooled_groups:
            reason = f"ledger_cooldown:group_id:{gid}"
        elif reason is None and exclude_source_files and mname and mname.lower() in cooled_sources:
            reason = f"ledger_cooldown:source_file:{mname}"

        if reason is not None:
            filtered_out.append({"id": cid, "group_id": gid, "media_name": mname, "reason": reason})
        else:
            eligible.append(clip)

    return eligible, filtered_out


def build_search_request(
    merchant_id: str,
    query: Optional[str] = None,
    status: Optional[str] = "APPROVED",
    role: Optional[str] = None,
    vertical_crop: Optional[str] = None,
    has_speech: Optional[bool] = None,
    media_id: Optional[str] = None,
    shot_from: Optional[str] = None,
    shot_to: Optional[str] = None,
    skip: int = 0,
    limit: int = 100,
    api_key: Optional[str] = None,
) -> Tuple[Dict[str, str], Dict[str, Any]]:
    """Build exact HTTP headers and JSON payload for PUT {VIDEO_API_BASE_URL}/api/video/clips/search."""
    headers = C.build_video_api_headers(merchant_id=merchant_id, api_key=api_key)
    payload: Dict[str, Any] = {
        "merchant_id": merchant_id,
        "skip": max(0, int(skip)),
        "limit": max(1, min(200, int(limit))),
    }
    if query:
        payload["query"] = query
    if status:
        payload["status"] = status
    if role:
        payload["role"] = role
    if vertical_crop:
        payload["vertical_crop"] = vertical_crop
    if has_speech is not None:
        payload["has_speech"] = bool(has_speech)
    if media_id:
        payload["media_id"] = media_id
    if shot_from:
        payload["shot_from"] = shot_from
    if shot_to:
        payload["shot_to"] = shot_to
    return headers, payload


def resolve_pagination_plan(
    skip: Optional[int],
    limit: Optional[int],
    fetch_all: bool,
) -> Tuple[bool, int, int]:
    """Resolve (auto_paginate, start_skip, page_size) with backward-compatible single-page override."""
    explicit_pagination = (skip is not None) or (limit is not None)
    auto_paginate = bool(fetch_all or not explicit_pagination)
    start_skip = max(0, int(skip)) if skip is not None else 0
    if auto_paginate:
        raw_limit = DEFAULT_AUTO_PAGE_SIZE if limit is None else int(limit)
    else:
        raw_limit = DEFAULT_SINGLE_PAGE_LIMIT if limit is None else int(limit)
    page_size = max(1, min(200, raw_limit))
    return auto_paginate, start_skip, page_size


def fetch_from_api(base_url: str, headers: Dict[str, str], payload: Dict[str, Any], timeout: float = 30.0) -> Dict[str, Any]:
    req_headers = {
        k: v
        for k, v in headers.items()
        if not (k.lower() == "x-video-api-key" and not str(v or "").strip())
    }
    url = C.build_video_clips_search_url(base_url)
    resp = C.request_with_proxy_fallback("PUT", url, headers=req_headers, json=payload, timeout=timeout)
    if resp.status_code != 200:
        raise RuntimeError(f"PUT {url} failed with HTTP {resp.status_code}: {resp.text[:300]}")
    return resp.json()


def fetch_all_from_api(
    base_url: str,
    headers: Dict[str, str],
    base_payload: Dict[str, Any],
    *,
    timeout: float = 30.0,
    max_pages: int = DEFAULT_MAX_PAGES,
    max_items: int = DEFAULT_MAX_ITEMS,
    fetcher: Optional[Callable[[str, Dict[str, str], Dict[str, Any], float], Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Auto-paginate PUT /api/video/clips/search until all matching clips are fetched or safety cap is hit."""
    call_api = fetcher or fetch_from_api
    safe_max_pages = max(1, int(max_pages))
    safe_max_items = max(1, int(max_items))
    page_size = max(1, min(200, int(base_payload.get("limit", DEFAULT_AUTO_PAGE_SIZE))))
    start_skip = max(0, int(base_payload.get("skip", 0)))

    current_skip = start_skip
    all_items: List[Dict[str, Any]] = []
    seen_ids: Set[str] = set()
    pages_fetched = 0
    total_remote: Optional[int] = None
    truncated = False
    truncated_reason: Optional[str] = None

    while True:
        if pages_fetched >= safe_max_pages:
            truncated = True
            truncated_reason = f"max_pages_reached:{safe_max_pages}"
            break
        remaining_cap = safe_max_items - len(all_items)
        if remaining_cap <= 0:
            truncated = True
            truncated_reason = f"max_items_reached:{safe_max_items}"
            break

        req_limit = min(page_size, remaining_cap)
        page_payload = dict(base_payload)
        page_payload["skip"] = current_skip
        page_payload["limit"] = req_limit

        resp = call_api(base_url, headers, page_payload, timeout)
        pages_fetched += 1

        resp_total = resp.get("total")
        if isinstance(resp_total, int):
            total_remote = resp_total

        page_items = resp.get("items") or []
        if not page_items:
            break

        added_this_page = 0
        id_items_this_page = 0
        for item in page_items:
            cid = str(item.get("id") or item.get("clip_id") or "")
            if cid:
                id_items_this_page += 1
                if cid in seen_ids:
                    continue
                seen_ids.add(cid)
            all_items.append(item)
            added_this_page += 1
            if len(all_items) >= safe_max_items:
                break

        current_skip += len(page_items)

        if id_items_this_page > 0 and added_this_page == 0:
            truncated = True
            truncated_reason = "duplicate_page_detected"
            break

        if total_remote is not None and current_skip >= total_remote:
            break
        if total_remote is None and len(page_items) < req_limit:
            break

        if len(all_items) >= safe_max_items:
            if total_remote is None or current_skip < total_remote:
                truncated = True
                truncated_reason = f"max_items_reached:{safe_max_items}"
            break

    if total_remote is None:
        total_remote = len(all_items)

    return {
        "total": total_remote,
        "items": all_items,
        "pages_fetched": pages_fetched,
        "truncated": truncated,
        "truncated_reason": truncated_reason,
    }


def main(argv: Optional[List[str]] = None) -> int:
    C.ensure_utf8_stdio()
    parser = argparse.ArgumentParser(
        description="Search SEE JOY video clips via PUT {VIDEO_API_BASE_URL}/api/video/clips/search and apply 30-day ledger + blocklist filtering."
    )
    parser.add_argument("--base-url", default=None, help="Override VIDEO_API_BASE_URL (default: https://social-media.connexup-uat.net).")
    parser.add_argument("--merchant-id", default=None, help="Override SEEJOY_MERCHANT_ID.")
    parser.add_argument("--query", default=None, help="Optional search keywords (e.g. 'beef', 'sushi', 'dessert').")
    parser.add_argument("--status", default="APPROVED", choices=["APPROVED", "REVIEW_NEEDED", "EXCLUDED"], help="Clip status filter (default: APPROVED).")
    parser.add_argument("--role", default=None, choices=["COMPLETE", "OPENING", "MOVEMENT", "RESULT", "DETAIL", "CONTEXT", "DISPLAY", "TRANSITION"], help="Optional clip role.")
    parser.add_argument("--vertical-crop", default=None, choices=["NATIVE_VERTICAL", "FIXED_CROP", "TRACK_CROP", "LANDSCAPE_ONLY", "PENDING"], help="Optional vertical crop mode.")
    parser.add_argument("--has-speech", default=None, choices=["true", "false"], help="Optional speech filter.")
    parser.add_argument("--media-id", default=None, help="Optional specific media_id.")
    parser.add_argument("--shot-from", default=None, help="Optional ISO-8601 shot_from filter.")
    parser.add_argument("--shot-to", default=None, help="Optional ISO-8601 shot_to filter.")
    parser.add_argument(
        "--all",
        action="store_true",
        help="Auto-paginate across all pages (default when neither --limit nor --skip is specified; can be combined with --limit/--skip).",
    )
    parser.add_argument(
        "--skip",
        type=int,
        default=None,
        help="Pagination offset. If specified without --all, fetches a single page starting at this offset.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Page size 1..200. If specified without --all, fetches a single page (default: 200 in auto-paginate mode, 100 if only --skip is set).",
    )
    parser.add_argument(
        "--max-pages",
        type=int,
        default=DEFAULT_MAX_PAGES,
        help=f"Safety cap on max pages fetched during auto-pagination (default: {DEFAULT_MAX_PAGES}).",
    )
    parser.add_argument(
        "--max-items",
        type=int,
        default=DEFAULT_MAX_ITEMS,
        help=f"Safety cap on max total clips fetched during auto-pagination (default: {DEFAULT_MAX_ITEMS}).",
    )
    parser.add_argument("--cooldown-days", type=int, default=30, help="Ledger cooldown window in days (default: 30).")
    parser.add_argument("--reference-date", default=None, help="Override today's date (YYYY-MM-DD) for deterministic cooldown testing.")
    parser.add_argument("--exclude-source-files", action="store_true", help="Also exclude clips whose media_name matches a cooled source_file in ledger.")
    parser.add_argument("--mock-response", default=None, help="Path to mock JSON response file for offline testing (skips HTTP request).")
    parser.add_argument("--out", default=None, help="Output JSON file path (prints summary to stdout either way).")
    args = parser.parse_args(argv)

    auto_paginate, start_skip, page_size = resolve_pagination_plan(
        skip=args.skip,
        limit=args.limit,
        fetch_all=args.all,
    )

    merchant_id = C.get_merchant_id(args.merchant_id)
    has_speech = None if args.has_speech is None else (args.has_speech == "true")
    headers, payload = build_search_request(
        merchant_id=merchant_id,
        query=args.query,
        status=args.status,
        role=args.role,
        vertical_crop=args.vertical_crop,
        has_speech=has_speech,
        media_id=args.media_id,
        shot_from=args.shot_from,
        shot_to=args.shot_to,
        skip=start_skip,
        limit=page_size,
    )

    is_auto_paginated = False
    pages_fetched = 1
    truncated = False
    truncated_reason: Optional[str] = None

    if args.mock_response:
        raw_resp = json.loads(Path(args.mock_response).read_text(encoding="utf-8"))
        source_mode = f"mock:{args.mock_response}"
    else:
        base_url = C.get_video_api_base_url(args.base_url)
        source_mode = f"PUT {C.build_video_clips_search_url(base_url)}"
        if auto_paginate:
            is_auto_paginated = True
            raw_resp = fetch_all_from_api(
                base_url,
                headers,
                payload,
                max_pages=args.max_pages,
                max_items=args.max_items,
            )
            pages_fetched = int(raw_resp.get("pages_fetched", 1))
            truncated = bool(raw_resp.get("truncated", False))
            truncated_reason = raw_resp.get("truncated_reason")
        else:
            raw_resp = fetch_from_api(base_url, headers, payload)

    ref_date = dt.date.fromisoformat(args.reference_date) if args.reference_date else None
    blocked_clips, blocked_patterns = load_blocklist()
    cooled_clips, cooled_groups, cooled_sources = collect_cooldown_sets(
        cooldown_days=args.cooldown_days,
        reference_date=ref_date,
    )

    raw_items = raw_resp.get("items", [])
    total_remote = raw_resp.get("total", len(raw_items))
    eligible, filtered_out = filter_clips(
        raw_items,
        blocked_clips=blocked_clips,
        blocked_patterns=blocked_patterns,
        cooled_clips=cooled_clips,
        cooled_groups=cooled_groups,
        cooled_sources=cooled_sources,
        exclude_source_files=args.exclude_source_files,
    )

    result = {
        "source": source_mode,
        "merchant_id": merchant_id,
        "request": payload,
        "auto_paginated": is_auto_paginated,
        "pages_fetched": pages_fetched,
        "truncated": truncated,
        "total_remote": total_remote,
        "fetched_count": len(raw_items),
        "eligible_count": len(eligible),
        "filtered_out_count": len(filtered_out),
        "cooldown_days": args.cooldown_days,
        "items": eligible,
        "filtered_out": filtered_out,
    }
    if truncated_reason:
        result["truncated_reason"] = truncated_reason

    mode_label = "auto-paginated" if is_auto_paginated else "single-page"
    trunc_note = f", truncated={truncated_reason}" if truncated else ""
    print(
        f"[fetch_clips] mode={mode_label} pages={pages_fetched} "
        f"fetched={len(raw_items)} total_remote={total_remote} "
        f"eligible={len(eligible)} filtered_out={len(filtered_out)}{trunc_note}",
        file=sys.stderr,
    )

    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(
            f"Saved {len(eligible)} eligible clips "
            f"(pages={pages_fetched}, fetched={len(raw_items)}, total_remote={total_remote}, "
            f"filtered={len(filtered_out)}/{len(raw_items)}) -> {out_p}"
        )
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
