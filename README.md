# SEE JOY 本地视频复刻 Skill 套件（`social-media-video`）

面向 **SEE JOY 喜聚（`see-joy-nyc`）** 的跨平台（macOS + Windows）轻量短视频制作与复刻套件。随仓内置开源可商用字体、官方白圆 Logo、白名单模特参考照、经过核验的免费商用纯器乐 BGM、团队共享防重台账，以及开箱即用的选片/渲染/质检脚本。

> 打开本仓库的任意 Coding Agent（Claude Code / Codex / Orca / Antigravity）会自动发现 `AGENTS.md` / `CLAUDE.md` 并加载 `.agents/skills/seejoy-video-creator/SKILL.md`。

---

## 2 步极简上手（零 `.env` 配置，macOS / Windows 通用）

### 第 1 步：`git clone` 并安装 FFmpeg 与 Python 依赖

**macOS（Homebrew）**
```bash
git clone <repo-url> social-media-video && cd social-media-video
brew install ffmpeg python@3.12
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

**Windows（PowerShell）**
```powershell
git clone <repo-url> social-media-video; cd social-media-video
winget install Gyan.FFmpeg
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 第 2 步：一键环境体检即可开剪

```bash
# 本地离线体检（Python / FFmpeg / 依赖 / 字体 / Logo / 白名单照 / BGM / 台账）
python .agents/skills/seejoy-video-creator/scripts/doctor.py

# 带视频素材接口连通性体检（免 .env 默认直连 PUT https://social-media.connexup-uat.net/api/video/clips/search）
python .agents/skills/seejoy-video-creator/scripts/doctor.py --check-api

# 一条命令自动分页拉齐线上全部 APPROVED 素材（默认每页 200 条自动翻页，无需手写 --skip；自动过滤冷却/互斥组/黑名单）
python .agents/skills/seejoy-video-creator/scripts/fetch_clips.py --out outputs/candidates.json
```
全部项显示 `[PASS]` 即可直接开剪（`fetch_clips.py` 若显式传 `--limit N` 或 `--skip K` 且不加 `--all` 则按单页请求，保持完全向后兼容）。

> **零配置说明**：`.env` 与 `VIDEO_API_KEY` 均为**可选项**，平时无需配置。未创建 `.env` 时脚本默认直连 `https://social-media.connexup-uat.net` 与 SEE JOY 默认商户 ID（`f0750173-0113-464d-bb90-cbebb9c08ba7`），且不附带 `x-video-api-key` 请求头。仅当需要切换接口地址、商户 ID 或后续启用鉴权 Key 时，再执行 `cp .env.example .env` 按需覆盖（`.env` 已被 `.gitignore` 强忽略，绝不会被提交）。

---

## 日常出片口令（直接对 Agent 说）

**入口 A：只给标题 / 主题（自动匹配近期官号 4 大玩法 + 防重）**
> 「用 seejoy-video-creator 给 SEE JOY 做一条 15 秒 IG Reels：《下班后的治愈一人锅》，走温柔 POV 玩法。」
> 「帮 SEE JOY 出一条 15 秒 TikTok 菜品快切：《自助区不仅有火锅，甜品和寿司也无限》。」

**入口 B：给标题 + 参考视频（本地视频文件或官号编号，先拆解节奏再按 SEE JOY 规范复刻）**
> 「参考 `~/Downloads/ref_010.mp4` 的节奏和暖金漏光转场，按 SEE JOY 规范复刻一条 16 秒跨年/团建 Reels：《周五下班约喜聚》。」
> 「对标近期官号 #10（`Dgv-5OOD9kx`）满座卡拍节奏，给 SEE JOY 做一条 15 秒周五聚餐短片。」

---

## 交付物说明

每次制作的所有产物都会输出到本地 `outputs/<YYYY-MM-DD>_<slug>/`（已被 `.gitignore` 忽略，不进 Git）：
- `final_with_bgm.mp4` — 带免费商用纯器乐 BGM 成片（`-15.0 ± 1.0 LUFS`、`True Peak < -1.0 dBTP`）
- `final_no_bgm.mp4` — 无损复制视频流（`-c:v copy`，逐帧 `framemd5` 100% 一致）的无 BGM 净母版，方便直接进 TikTok/IG 客户端二次配乐
- `qa_sheet_54.jpg` — 54 帧全片总览拼图 + `frames/` 关键字幕/转场/落版高清放大帧
- `qa_metrics.json` — 客观硬指标报告（编码/色域 `bt709`/响度/静音/黑帧/闪白/字幕空窗）
- `timeline.json` — 可复现的数据驱动剪辑工程文件
- `blind_qa_report.md` — 独立无记忆双向盲审报告（防错红线 + 完整度下限）

---

## 团队共享防重台账提交（必须执行）

为防止多位同事撞素材、撞互斥组或撞选题，每次出片前后请执行：

1. **开工前拉最新台账**：
   ```bash
   git pull --rebase
   ```
2. **成片确认过审后，回写防重台账并推送**：
   ```bash
   python .agents/skills/seejoy-video-creator/scripts/record_ledger.py \
     --timeline outputs/2026-12-29_my_reel/timeline.json \
     --platform Reels \
     --state rendered \
     --title "周五下班一人锅" \
     --summary "POV 路线：取肉盘→涮煮→蘸料→满桌收尾"

   git add ledger/seejoy_used_ledger.json
   git commit -m "ledger: record 2026-12-29_my_reel"
   git push
   ```
   > 仅提交 `ledger/seejoy_used_ledger.json`（及必要时的 `ledger/blocked_clips.json`），切勿提交 `outputs/`、`.cache/` 或 `.env`。
