#!/usr/bin/env python3
"""One-click cross-platform environment, asset, ledger, and Video Clips API health check."""

from __future__ import annotations

import argparse
import importlib
import json
import subprocess
import sys
from pathlib import Path
from typing import List, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import _common as C


def check_item(results: List[Tuple[str, bool, str]], name: str, ok: bool, detail: str) -> None:
    status = "PASS" if ok else "FAIL"
    print(f"[{status}] {name:24s} | {detail}")
    results.append((name, ok, detail))


def main() -> int:
    C.ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="SEE JOY local video suite health check (macOS & Windows).")
    parser.add_argument(
        "--check-api",
        action="store_true",
        help="Also test live connectivity to PUT {VIDEO_API_BASE_URL}/api/video/clips/search using .env credentials.",
    )
    parser.add_argument(
        "--base-url",
        default=None,
        help="Override VIDEO_API_BASE_URL (default: https://social-media.connexup-uat.net).",
    )
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON summary at the end.")
    args = parser.parse_args()

    results: List[Tuple[str, bool, str]] = []

    # 1. Python version
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    check_item(results, "python", sys.version_info >= (3, 9), f"Python {py_ver} (need >= 3.9)")

    # 2. FFmpeg & ffprobe
    for bin_name in ("ffmpeg", "ffprobe"):
        try:
            bpath = C.find_binary(bin_name)
            ver_line = subprocess.check_output([bpath, "-version"], text=True).splitlines()[0]
            check_item(results, bin_name, True, ver_line)
        except Exception as exc:
            check_item(results, bin_name, False, str(exc))

    # 3. Python dependencies
    for mod_name, pkg_label in [
        ("httpx", "httpx"),
        ("PIL", "pillow"),
        ("numpy", "numpy"),
        ("cv2", "opencv-python-headless"),
    ]:
        try:
            mod = importlib.import_module(mod_name)
            ver = getattr(mod, "__version__", "installed")
            check_item(results, f"pkg:{pkg_label}", True, f"v{ver}")
        except Exception as exc:
            check_item(results, f"pkg:{pkg_label}", False, f"Missing ({exc}); run: pip install -r requirements.txt")

    # 4. Bundled OFL fonts
    try:
        from PIL import ImageFont

        loaded = []
        for style, fname in C.FONT_FILES.items():
            fp = C.get_font_path(style)
            f = ImageFont.truetype(str(fp), 48)
            loaded.append(f"{fname}({f.getname()[0]} {f.getname()[1]})")
        lic_ok = (C.get_fonts_dir() / "FONTS_LICENSE.md").is_file()
        check_item(results, "bundled_fonts", lic_ok, f"{len(loaded)} OFL TTFs verified; FONTS_LICENSE.md={'ok' if lic_ok else 'MISSING'}")
    except Exception as exc:
        check_item(results, "bundled_fonts", False, str(exc))

    # 5. Official logo + SHA-256
    try:
        lp, digest = C.verify_official_logo()
        check_item(results, "official_logo", True, f"{lp.name} SHA-256={digest[:16]}...")
    except Exception as exc:
        check_item(results, "official_logo", False, str(exc))

    # 6. Authorized model reference images
    models_dir = C.get_authorized_models_dir()
    expected_models = ["model_male_black_tee.jpg", "model_female_plaid_shawl.jpg"]
    missing_models = [m for m in expected_models if not (models_dir / m).is_file()]
    check_item(
        results,
        "authorized_models",
        len(missing_models) == 0,
        f"2/2 reference photos present" if not missing_models else f"Missing: {missing_models}",
    )

    # 7. Commercial BGM catalog & MP3 integrity
    try:
        cat = C.load_bgm_catalog()
        tracks = cat.get("tracks", [])
        bad_tracks = []
        for t in tracks:
            mp3 = C.get_bgm_dir() / t["file"]
            if not mp3.is_file():
                bad_tracks.append(f"{t['id']}:missing")
            elif t.get("sha256") and C.sha256_file(mp3) != t["sha256"]:
                bad_tracks.append(f"{t['id']}:sha_mismatch")
        check_item(
            results,
            "bgm_catalog",
            len(tracks) >= 4 and not bad_tracks,
            f"{len(tracks)} commercial instrumental tracks verified" if not bad_tracks else f"Errors: {bad_tracks}",
        )
    except Exception as exc:
        check_item(results, "bgm_catalog", False, str(exc))

    # 8. Shared ledger, schema & blocked_clips.json
    try:
        ledger_p = C.get_ledger_dir() / "seejoy_used_ledger.json"
        schema_p = C.get_ledger_dir() / "seejoy_used_ledger.schema.json"
        blocked_p = C.get_ledger_dir() / "blocked_clips.json"
        ledger = json.loads(ledger_p.read_text(encoding="utf-8"))
        schema = json.loads(schema_p.read_text(encoding="utf-8"))
        blocked = json.loads(blocked_p.read_text(encoding="utf-8"))
        n_rec = len(ledger.get("records", []))
        n_blk = len(blocked.get("blocked_clips", []))
        ok = ledger.get("schema_version") == "seejoy.used.v1" and bool(schema) and n_blk >= 4
        check_item(
            results,
            "ledger_and_blocklist",
            ok,
            f"records={n_rec} (as_of={ledger.get('as_of')}), blocked_clips={n_blk}",
        )
    except Exception as exc:
        check_item(results, "ledger_and_blocklist", False, str(exc))

    # 9. References & SKILL.md
    skill_md = C.get_skill_dir() / "SKILL.md"
    ref_files = [
        "brand-style-dna.md",
        "face-and-taboos.md",
        "blind-qa-checklist.md",
        "ins-style-playbook.md",
        "merchant-facts.json",
        "timeline-schema.json",
    ]
    missing_refs = [rf for rf in ref_files if not (C.get_references_dir() / rf).is_file()]
    check_item(
        results,
        "skill_and_references",
        skill_md.is_file() and not missing_refs,
        f"SKILL.md + {len(ref_files)} references present" if not missing_refs else f"Missing: {missing_refs}",
    )

    # 10. .env status (informational unless --check-api)
    env_file = C.get_repo_root() / ".env"
    base_url = C.get_video_api_base_url(args.base_url)
    api_key = C.get_video_api_key()
    merchant_id = C.get_merchant_id()
    if args.check_api:
        if not base_url or not api_key or "replace-with" in api_key:
            check_item(
                results,
                "video_api_connectivity",
                False,
                "Missing valid VIDEO_API_BASE_URL or VIDEO_API_KEY in .env (legacy OA_API_BASE_URL/OA_VIDEO_API_KEY also supported)",
            )
        else:
            try:
                import httpx

                url = C.build_video_clips_search_url(base_url)
                headers = {
                    "x-video-api-key": api_key,
                    "x-merchant-id": merchant_id,
                    "Content-Type": "application/json",
                }
                payload = {
                    "merchant_id": merchant_id,
                    "status": "APPROVED",
                    "skip": 0,
                    "limit": 1,
                }
                resp = httpx.put(url, headers=headers, json=payload, timeout=15.0)
                if resp.status_code == 200:
                    body = resp.json()
                    check_item(
                        results,
                        "video_api_connectivity",
                        True,
                        f"PUT {url} -> 200 OK (total={body.get('total')}, returned={len(body.get('items', []))})",
                    )
                else:
                    check_item(
                        results,
                        "video_api_connectivity",
                        False,
                        f"PUT {url} -> HTTP {resp.status_code}: {resp.text[:160]}",
                    )
            except Exception as exc:
                check_item(results, "video_api_connectivity", False, f"Request error: {exc}")
    else:
        env_msg = ".env configured" if env_file.is_file() else ".env not created yet (copy .env.example -> .env when ready for live API)"
        print(f"[INFO] {'env_config':24s} | {env_msg} (use --check-api to test live {C.build_video_clips_search_url(base_url)})")

    all_ok = all(ok for _, ok, _ in results)
    if args.json:
        print(json.dumps({"ok": all_ok, "checks": [{"name": n, "ok": o, "detail": d} for n, o, d in results]}, ensure_ascii=False, indent=2))
    print("\nRESULT:", "ALL CHECKS PASSED" if all_ok else "SOME CHECKS FAILED")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
