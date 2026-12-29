#!/usr/bin/env python3
"""Unit tests for fetch_clips.py auto-pagination, single-page compatibility, and filtering."""

from __future__ import annotations

import datetime as dt
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / ".agents" / "skills" / "seejoy-video-creator" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import fetch_clips as fc  # noqa: E402


def _make_dataset(total: int) -> list[dict]:
    return [
        {
            "id": f"clip_{i:04d}",
            "group_id": f"grp_{i // 2:04d}",
            "media_name": f"MVI_{i:04d}.MP4",
            "status": "APPROVED",
        }
        for i in range(total)
    ]


class TestFetchClipsPagination(unittest.TestCase):
    def test_resolve_pagination_plan_defaults_and_overrides(self) -> None:
        # Default (no --limit, no --skip): auto-paginate from 0 with page_size=200
        self.assertEqual(fc.resolve_pagination_plan(None, None, False), (True, 0, 200))
        # Explicit --all with defaults
        self.assertEqual(fc.resolve_pagination_plan(None, None, True), (True, 0, 200))
        # Explicit --limit without --all -> single page
        self.assertEqual(fc.resolve_pagination_plan(None, 50, False), (False, 0, 50))
        # Explicit --skip without --all -> single page with backward-compatible default limit=100
        self.assertEqual(fc.resolve_pagination_plan(200, None, False), (False, 200, 100))
        # Explicit --skip + --limit without --all -> single page
        self.assertEqual(fc.resolve_pagination_plan(200, 150, False), (False, 200, 150))
        # Explicit --all with custom --skip + --limit -> auto-paginate with custom page size
        self.assertEqual(fc.resolve_pagination_plan(40, 80, True), (True, 40, 80))

    def test_fetch_all_from_api_merges_multiple_pages(self) -> None:
        dataset = _make_dataset(488)
        calls: list[dict] = []

        def fake_fetcher(_base_url: str, _headers: dict, payload: dict, _timeout: float) -> dict:
            calls.append(dict(payload))
            skip = int(payload["skip"])
            limit = int(payload["limit"])
            return {"total": len(dataset), "items": dataset[skip : skip + limit]}

        headers, base_payload = fc.build_search_request(merchant_id="m1", skip=0, limit=200)
        res = fc.fetch_all_from_api("https://example.invalid", headers, base_payload, fetcher=fake_fetcher)

        self.assertEqual(res["total"], 488)
        self.assertEqual(len(res["items"]), 488)
        self.assertEqual(res["pages_fetched"], 3)
        self.assertFalse(res["truncated"])
        self.assertIsNone(res["truncated_reason"])
        self.assertEqual([(c["skip"], c["limit"]) for c in calls], [(0, 200), (200, 200), (400, 200)])
        self.assertEqual([x["id"] for x in res["items"]], [x["id"] for x in dataset])

    def test_fetch_all_from_api_respects_max_pages_and_max_items_safety_caps(self) -> None:
        dataset = _make_dataset(500)

        def fake_fetcher(_base_url: str, _headers: dict, payload: dict, _timeout: float) -> dict:
            skip = int(payload["skip"])
            limit = int(payload["limit"])
            return {"total": len(dataset), "items": dataset[skip : skip + limit]}

        headers, base_payload = fc.build_search_request(merchant_id="m1", skip=0, limit=100)

        res_pages = fc.fetch_all_from_api(
            "https://example.invalid", headers, base_payload, max_pages=2, fetcher=fake_fetcher
        )
        self.assertEqual(res_pages["pages_fetched"], 2)
        self.assertEqual(len(res_pages["items"]), 200)
        self.assertTrue(res_pages["truncated"])
        self.assertEqual(res_pages["truncated_reason"], "max_pages_reached:2")

        res_items = fc.fetch_all_from_api(
            "https://example.invalid", headers, base_payload, max_pages=50, max_items=250, fetcher=fake_fetcher
        )
        self.assertEqual(res_items["pages_fetched"], 3)
        self.assertEqual(len(res_items["items"]), 250)
        self.assertTrue(res_items["truncated"])
        self.assertEqual(res_items["truncated_reason"], "max_items_reached:250")

    def test_fetch_all_from_api_stops_on_duplicate_page_loop(self) -> None:
        fixed_page = _make_dataset(5)

        def broken_fetcher(_base_url: str, _headers: dict, _payload: dict, _timeout: float) -> dict:
            return {"total": 9999, "items": fixed_page}

        headers, base_payload = fc.build_search_request(merchant_id="m1", skip=0, limit=5)
        res = fc.fetch_all_from_api("https://example.invalid", headers, base_payload, fetcher=broken_fetcher)
        self.assertEqual(res["pages_fetched"], 2)
        self.assertEqual(len(res["items"]), 5)
        self.assertTrue(res["truncated"])
        self.assertEqual(res["truncated_reason"], "duplicate_page_detected")

    def test_cli_default_auto_paginates_and_explicit_limit_skip_stays_single_page(self) -> None:
        dataset = _make_dataset(450)
        calls: list[dict] = []

        def fake_fetch(_base_url: str, _headers: dict, payload: dict, timeout: float = 30.0) -> dict:
            calls.append(dict(payload))
            skip = int(payload["skip"])
            limit = int(payload["limit"])
            return {"total": len(dataset), "items": dataset[skip : skip + limit]}

        with tempfile.TemporaryDirectory() as tmpdir:
            out_all = Path(tmpdir) / "all.json"
            out_single = Path(tmpdir) / "single.json"

            with mock.patch.object(fc, "fetch_from_api", side_effect=fake_fetch), \
                mock.patch.object(fc, "load_blocklist", return_value=({"clip_0005": "SJ.CRAB: test"}, [])), \
                mock.patch.object(fc, "collect_cooldown_sets", return_value=({"clip_0010"}, {"grp_0010"}, set())):
                # 1) Default CLI (no --limit/--skip): auto-paginates all 450 in 3 pages (200+200+50)
                stdout_buf, stderr_buf = io.StringIO(), io.StringIO()
                with redirect_stdout(stdout_buf), redirect_stderr(stderr_buf):
                    rc = fc.main(["--out", str(out_all)])
                self.assertEqual(rc, 0)
                data_all = json.loads(out_all.read_text(encoding="utf-8"))
                self.assertTrue(data_all["auto_paginated"])
                self.assertEqual(data_all["pages_fetched"], 3)
                self.assertEqual(data_all["total_remote"], 450)
                self.assertEqual(data_all["fetched_count"], 450)
                # Filtered: clip_0005 (blocklist), clip_0010 (cooled clip), clip_0020 & clip_0021 (grp_0010)
                self.assertEqual(data_all["filtered_out_count"], 4)
                self.assertEqual(data_all["eligible_count"], 446)
                self.assertIn("pages=3", stderr_buf.getvalue())
                self.assertIn("total_remote=450", stderr_buf.getvalue())
                self.assertIn("eligible=446", stderr_buf.getvalue())
                self.assertEqual([(c["skip"], c["limit"]) for c in calls], [(0, 200), (200, 200), (400, 200)])

                # 2) Explicit --skip 200 --limit 50 (no --all): strictly single page
                calls.clear()
                stdout_buf, stderr_buf = io.StringIO(), io.StringIO()
                with redirect_stdout(stdout_buf), redirect_stderr(stderr_buf):
                    rc = fc.main(["--skip", "200", "--limit", "50", "--out", str(out_single)])
                self.assertEqual(rc, 0)
                data_single = json.loads(out_single.read_text(encoding="utf-8"))
                self.assertFalse(data_single["auto_paginated"])
                self.assertEqual(data_single["pages_fetched"], 1)
                self.assertEqual(data_single["fetched_count"], 50)
                self.assertEqual(data_single["total_remote"], 450)
                self.assertEqual([(c["skip"], c["limit"]) for c in calls], [(200, 50)])

    def test_filter_clips_blocklist_pattern_and_cooldown(self) -> None:
        items = [
            {"id": "c1", "group_id": "g1", "media_name": "ok_1.mp4"},
            {"id": "c2", "group_id": "g2", "media_name": "ok_2.mp4"},
            {"id": "c3", "group_id": "g3", "media_name": "C8094_raw.mp4"},
            {"id": "c4", "group_id": "g4", "media_name": "ok_4.mp4"},
            {"id": "c5", "group_id": "g_cool", "media_name": "ok_5.mp4"},
            {"id": "c6", "group_id": "g6", "media_name": "used_src.mp4"},
        ]
        eligible, filtered = fc.filter_clips(
            items,
            blocked_clips={"c2": "SJ.CRAB: imitation crab"},
            blocked_patterns=[{"pattern": "C8094", "reason_code": "SJ.BLOCK"}],
            cooled_clips={"c4"},
            cooled_groups={"g_cool"},
            cooled_sources={"used_src.mp4"},
            exclude_source_files=True,
        )
        self.assertEqual([x["id"] for x in eligible], ["c1"])
        reasons = {x["id"]: x["reason"] for x in filtered}
        self.assertTrue(reasons["c2"].startswith("blocklist:SJ.CRAB"))
        self.assertTrue(reasons["c3"].startswith("blocked_source_pattern:SJ.BLOCK"))
        self.assertEqual(reasons["c4"], "ledger_cooldown:clip_id")
        self.assertEqual(reasons["c5"], "ledger_cooldown:group_id:g_cool")
        self.assertEqual(reasons["c6"], "ledger_cooldown:source_file:used_src.mp4")

    def test_collect_cooldown_sets_respects_window_and_released(self) -> None:
        ledger = {
            "records": [
                {
                    "state": "published",
                    "published_date": "2026-12-20",
                    "clips": [{"clip_id": "recent_c", "group_id": "recent_g", "source_file": "R.MP4"}],
                },
                {
                    "state": "published",
                    "published_date": "2026-10-01",
                    "clips": [{"clip_id": "old_c", "group_id": "old_g", "source_file": "OLD.MP4"}],
                },
                {
                    "state": "released",
                    "published_date": "2026-12-25",
                    "clips": [{"clip_id": "rel_c", "group_id": "rel_g", "source_file": "REL.MP4"}],
                },
                {
                    "state": "reserved",
                    "clips": [{"clip_id": "res_c", "group_id": "res_g"}],
                },
            ]
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            lp = Path(tmpdir) / "ledger.json"
            lp.write_text(json.dumps(ledger), encoding="utf-8")
            clips, groups, sources = fc.collect_cooldown_sets(
                ledger_path=lp, cooldown_days=30, reference_date=dt.date(2026, 12, 29)
            )
            self.assertEqual(clips, {"recent_c", "res_c"})
            self.assertEqual(groups, {"recent_g", "res_g"})
            self.assertEqual(sources, {"r.mp4"})


if __name__ == "__main__":
    unittest.main()
