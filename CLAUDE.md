# Claude Code Instructions — `social-media-video` (SEE JOY Video Production Suite)

This repository is a cross-platform (macOS + Windows) AI video production toolkit for **SEE JOY 喜聚 (`see-joy-nyc`)**.

- **Primary Skill SOP**: Always read and strictly follow `.agents/skills/seejoy-video-creator/SKILL.md` for every video creation, reference-video replication, or QA request.
- **Bundled references**:
  - Brand style, subtitles, transitions & 2.30s outro: `.agents/skills/seejoy-video-creator/references/brand-style-dna.md`
  - Three-tier face compliance & visual/factual red lines: `.agents/skills/seejoy-video-creator/references/face-and-taboos.md`
  - Independent blind QA two-way gate: `.agents/skills/seejoy-video-creator/references/blind-qa-checklist.md`
  - Merchant factual truth table: `.agents/skills/seejoy-video-creator/references/merchant-facts.json`
  - Render timeline contract: `.agents/skills/seejoy-video-creator/references/timeline-schema.json`
- **Video Clips API (zero-config by default)**: Works out of the box without `.env` using `https://social-media.connexup-uat.net` and `SEEJOY_MERCHANT_ID=f0750173-0113-464d-bb90-cbebb9c08ba7`, calling `PUT /api/video/clips/search` with `x-merchant-id`. `.env` (`VIDEO_API_BASE_URL`, `VIDEO_API_KEY`, `SEEJOY_MERCHANT_ID`) is completely optional; `x-video-api-key` is attached only when `VIDEO_API_KEY` is non-empty.
- **Hard guardrails**: Never hardcode local paths, never mix copyrighted social-media audio into `assets/bgm/`, never commit `.env`/`.cache/`/`outputs/`, and always run `doctor.py` + visual scouting + `verify_and_sheet.py` + blind QA before delivery.
