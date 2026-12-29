# Agent Instructions — `social-media-video` (SEE JOY Video Production Suite)

When working in this repository to plan, scout, edit, render, QA, or record a SEE JOY short-form video (Instagram Reels / TikTok):

1. **Always read and follow** `.agents/skills/seejoy-video-creator/SKILL.md` before doing any planning, clip selection, rendering, or QA.
2. **Never commit secrets or rendered videos** (`.env`, `.cache/`, `outputs/` are strictly gitignored). Only `ledger/seejoy_used_ledger.json` is committed and pushed by team members after a video is approved.
3. **Cross-platform rule**: Never hardcode machine-specific paths (`D:\`, `C:\Windows\Fonts\`, `/Users/`). Always resolve assets via `.agents/skills/seejoy-video-creator/scripts/_common.py`.
4. **Latest rules win**: All brand, subtitle, face-compliance, transition, audio, and blind-QA rules inside `.agents/skills/seejoy-video-creator/` reflect the finalized 2026-12-25～28 production standards.
5. **Public Video Clips API endpoint**: Local scripts fetch clips via `PUT {VIDEO_API_BASE_URL}/api/video/clips/search` (default `https://social-media.connexup-uat.net/api/video/clips/search`, headers `x-video-api-key` + `x-merchant-id`, configured via `.env` `VIDEO_API_BASE_URL` / `VIDEO_API_KEY` / `SEEJOY_MERCHANT_ID`).
