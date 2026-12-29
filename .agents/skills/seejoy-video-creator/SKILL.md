---
name: seejoy-video-creator
description: End-to-end local video planning, visual clip scouting, data-driven rendering, dual-master audio mastering, independent blind QA, and ledger recording for SEE JOY 喜聚 (see-joy-nyc) Instagram Reels & TikTok videos. Supports both title/topic-only briefs and title + reference video replication.
---

# SEE JOY 短视频复刻与生产主 SOP（`seejoy-video-creator`）

> **跨平台铁律**：全流程严禁硬编码绝对路径（无 `D:\`、`C:\Windows\Fonts\`、`/Users/`），所有资产均通过 `scripts/_common.py` 相对仓库根自动解析。**严禁修改或提交 `.env` / `.cache/` / `outputs/` / 大视频文件**。

---

## 一、核心硬规红线（开工前必读，违反即退稿）

1. **先拉台账防重**：开工第一步必须执行 `git pull --rebase` 拉取团队最新 `ledger/seejoy_used_ledger.json` 与 `ledger/blocked_clips.json`；严格遵守 **30 天素材冷却**、`group_id` 互斥、跨平台独立出片（TikTok 与 Reels 绝不一稿多发）。
2. **必须亲眼看图选片**：严禁盲信 `summary`/文本标签！必须用 `make_scout_sheets.py` 生成带时间戳拼图并**逐张查看图像**，对照 `assets/authorized_models/` 两张参考照核验人脸，严查边角仿蟹柳与空桌。
3. **三档人脸合规（2026-12-28 定案）**：
   - **白名单授权模特（2 位）** → 直接清晰放行（见 `assets/authorized_models/model_male_black_tee.jpg` 与 `model_female_plaid_shawl.jpg`；后景若穿入路人仍须裁除或模糊）；
   - **穿店员服装的员工（含杜师傅）** → **一期一律跳过/避开**，即使 UAT 旧标 `APPROVED` 也拦截（仅允许纯手部不露脸操作）；
   - **其余未授权顾客/儿童/路人（含玻璃镜面反光）** → 施加 `render_seejoy.py` **余弦羽化软椭圆高斯模糊**（严禁硬矩形方块、严禁近景路人当主角）。
4. **画面与事实零容忍红线**：
   - **禁 `SJ.CRAB`**：零螃蟹腿、雪蟹腿、蟹棒及寿司内仿蟹柳（含背景/边角）；
   - **禁 `SJ.EMPTY`**：零空厅、空桌、空卡座、空吧凳、未上锅的空黑炉口；
   - **禁无真值乱写**：`references/merchant-facts.json` 中 `publishable_prices` 为空，未获当期书面确认绝不写 `$56.99` / `$49.99` / 折扣 / 臆测和牛或辣度；严守「一人一锅（One pot per person）」事实与文图字面一致。
5. **字幕密度与 SEE JOY 品牌规范（2026-12-25 定案）**：
   - **密度下限**：14–16s 菜品/巡礼/聚餐/节庆片固定 **4–6 句完整叙事字幕**，正文（`0s` 至 `T_outro - 0.40s`）**连续无字空窗 `≤ 4.5s`**（仅 `style_mode: "cinematic_ambient"` 氛围片允许 2–3 句）；严禁为避让餐盘边缘而删空字幕；
   - **排版与配色**：固定水平居中锚位（`UPPER_CENTER` `y>=270` 或 `LOWER_CENTER` 底边 `<=1460`，全片不左右乱飘，单行宽 `<=680px`）；使用仓内开源字体 `PlusJakartaSans-Bold.ttf` + `Lora-BoldItalic.ttf`，**奶油白 `#FFF8E0` + 浅金 `#FFD974` + 柔和深棕影 `#170B04`，零粗黑硬描边**；当固定锚位（如 `LOWER_CENTER`）下方恰好落在大面积亮白锅沿/白瓷碗反光区时，优先切换至另一固定居中锚位（`UPPER_CENTER`）或适当加深柔和深棕影（保持零黑描边）以确保一眼清晰可读；片尾虚化前 `0.40s` 全部退净。
6. **简约转场 + 速度铁律 + 2.30s 官方落版**：
   - 15s 成片加 **1–2 处对标 `010` 简约转场**：`warm_gold_light_leak` / `rose_gold_light_leak`（6–10 帧，0% 纯白裁剪，配 `-18dB` 柔和气感呼啸）或 `motion_blur_push`（4–6 帧同向轻推微动模糊）；
   - 默认 `1.0x` 自然速度，**仅源片实测真帧率 `>= 50fps` 才允许慢放（`<0.95x`）**；严禁加速倒汤/下肉/提肉/蘸酱等核心食物动作；
   - 片尾固定 **2.30s 全屏渐进高斯虚化 + 居中 `SEEJOY_White.png`**（可选 Logo 下方单行 CTA，严禁压 Logo，正片零右上常驻水印）。
7. **商业 BGM 与双版本无损交付**：
   - 仅用仓内 `assets/bgm/` 核验免费商用纯器乐（Mixkit），严禁混入 INS 版权原声；严禁在无冷场定格表演时硬插数字静音断轨；
   - 每次交付同步输出至 `outputs/<YYYY-MM-DD>_<slug>/`：
     - `final_with_bgm.mp4`（`-15.0 ± 1.0 LUFS`、`True Peak < -1.0 dBTP`、`bt709`）
     - `final_no_bgm.mp4`（`-c:v copy` 无损复制视频流 + 静音 AAC，逐帧 `framemd5` 100% 一致）
     - `qa_sheet_54.jpg` + `frames/` + `qa_metrics.json` + `timeline.json` + `blind_qa_report.md`
8. **强制独立无记忆盲审闭环**：渲染并运行 `verify_and_sheet.py` 后，按 `references/blind-qa-checklist.md` 的双向门禁（防错红线 + 完整度下限）审查，未通过原地外科返修（最多 2 轮）。

---

## 二、双入口标准作业流程（Step 0 → Step 8）

### Step 0：环境自检与同步共享台账
```bash
git pull --rebase
python .agents/skills/seejoy-video-creator/scripts/doctor.py
```
若需线上拉素材，补跑 `doctor.py --check-api` 确认连通 `PUT /api/video/clips/search`（默认零配置免 `.env` 直连 `https://social-media.connexup-uat.net` 与 SEE JOY 默认商户 ID；`.env` 与 `VIDEO_API_KEY` 均为可选项，仅在 `VIDEO_API_KEY` 非空时附带 `x-video-api-key` 请求头）。

### Step 1：需求拆解与创意策划（支持双入口）

先阅读 `references/brand-style-dna.md`、`references/face-and-taboos.md`、`references/merchant-facts.json` 与 `ledger/seejoy_used_ledger.json`（核对近 30 天已发题材与动作结构，严防撞题）。

- **入口 ①：只给标题 / 主题**
  1. 根据平台（`Reels` / `TikTok`）与主题，从 4 大主力玩法中择一（与近期已发轮换）：
     - `pov_lifestyle`（温柔 `POV:` 动线叙事，14–20s）
     - `crowd_buffet` / `daily_dishes`（满座/菜品卡拍阵列，12–16s）
     - `visual_gimmick`（三宫格/急拉缩小/动感节奏，10–16s）
     - `holiday_festive`（暖金节庆包装，前 2s 必见热锅美食，14–18s）
  2. 规划 5–8 个镜头槽位、4–6 句自然美式英文短句（逐句核对 `merchant-facts.json` 无过期价格/无脑补）、1–2 处简约转场与 1 首 `assets/bgm/bgm_catalog.json` 商业纯器乐。
- **入口 ②：给标题 + 参考视频（本地视频文件或官号编号）**
  1. 若给的是本地参考视频：先用 FFmpeg 按 0.5s 抽帧生成参考拼图 + `ffprobe` 测时长与切镜节奏，拆解其**前 2 秒 Hook、镜头景别序列、单镜时长、字幕出现节拍、转场手法**；
  2. 若给的是近期官号编号（如 `#04`, `#07`, `#10`）：直接查阅 `references/brand-style-dna.md` 与 `references/ins-style-playbook.md` 对应配方；
  3. **品牌合规覆写**：无论参考片原样如何，落地时**100% 强制套用 SEE JOY 品牌规范**（开源衬线+无衬线奶油白/浅金零描边字幕、三档人脸合规、仓内商业 BGM、2.30s 虚化白圆 Logo 落版）。

### Step 2：检索素材池（自动分页拉全 + 自动过滤冷却、互斥组与黑名单）
默认零配置直连 `PUT https://social-media.connexup-uat.net/api/video/clips/search`（带 `x-merchant-id`；`.env` 与 `VIDEO_API_KEY` 均为可选项，仅当 `VIDEO_API_KEY` 非空时附带 `x-video-api-key`，支持 `--base-url` 或 `.env` 中 `VIDEO_API_BASE_URL` 覆盖）：
```bash
python .agents/skills/seejoy-video-creator/scripts/fetch_clips.py \
  --status APPROVED \
  --out outputs/<run>/candidates.json
```
- **自动分页拉全**：未显式指定 `--limit` 且未指定 `--skip` 时（或显式加 `--all`），脚本默认按每页 `200` 条自动循环翻页拉齐线上全部符合条件的切片（一条命令直接拉全全部 488 条，无需手写 `--skip 200/400`；内置安全上限默认 50 页 / 10,000 条防死循环，并在 stderr 与摘要打印总页数、远程总数与过滤后可用条数）；
- **单页兼容模式**：若显式传入 `--limit N` 或 `--skip K`（且未带 `--all`），则严格按单页参数请求；
- 可选按需追加 `--query`、`--role`（`OPENING`/`MOVEMENT`/`RESULT`/`DETAIL`/`CONTEXT`/`DISPLAY`）、`--vertical-crop`（`NATIVE_VERTICAL`/`FIXED_CROP`）等筛选。脚本会自动剔除：
  - `ledger/blocked_clips.json` 黑名单（含 4 条漏网仿蟹柳 + `C8094`）
  - `ledger/seejoy_used_ledger.json` 中 30 天冷却期内已用 `clip_id` 与同 `group_id` 互斥片段。

### Step 3：拉 540p 预览生成探查拼图并**亲眼看图选片**
```bash
python .agents/skills/seejoy-video-creator/scripts/make_scout_sheets.py \
  --candidates outputs/<run>/candidates.json \
  --max-clips 30 \
  --out-dir outputs/<run>/scout
```
- 优先拉 `preview_video_url`（缺失回退 `media_url`）缓存至 `.cache/previews/`，输出 `<=1440px`、`<1MB` 带时间戳拼图 JPEG；
- **强制看图核查**：
  1. 同步查看 `assets/authorized_models/model_male_black_tee.jpg` 与 `model_female_plaid_shawl.jpg`；
  2. 逐镜排除 `SJ.CRAB`、`SJ.EMPTY`、`SJ.STAFF`、`SJ.THIN`、`SJ.SET`；
  3. 确保所有选中镜头 `clip_id`、`media_id`、`group_id` 三重互异，精准记录每镜干净的 `[src_in, duration_sec]`（避开首尾试机与路人穿入）以及未授权顾客的 `face_blur_regions` 坐标。

### Step 4：仅按需下载选中镜头的高清原片
```bash
python .agents/skills/seejoy-video-creator/scripts/download_masters.py \
  --candidates outputs/<run>/candidates.json \
  --clip-ids clip_id_1,clip_id_2,... \
  --out outputs/<run>/masters_probe.json
```
核对 `masters_probe.json` 中的真实帧率 `fps`、是否 10-bit HLG HDR、旋转角度与可用时长；记住：**实测 `fps < 50` 绝不设 `speed < 0.95`**！

### Step 5：编写 `timeline.json` 并一键渲染双版本母版
严格按 `references/timeline-schema.json` 写出 `outputs/<run>/timeline.json`（注意：**最后一镜的 `duration_sec` 须包含最后 `2.30s` 落版时长**，且最后一句正文 `t_out <= total_duration - 2.70`），执行渲染：
```bash
python .agents/skills/seejoy-video-creator/scripts/render_seejoy.py \
  --timeline outputs/<run>/timeline.json \
  --out-dir outputs/<run>
```
生成 `final_with_bgm.mp4`、`final_no_bgm.mp4` 及 `render_report.json`。

### Step 6：运行客观硬校验与 54 帧视觉图板
```bash
python .agents/skills/seejoy-video-creator/scripts/verify_and_sheet.py \
  --out-dir outputs/<run> \
  --timeline outputs/<run>/timeline.json
```
产出：
- `qa_metrics.json`（编码/分辨率/CFR 30fps/`bt709` 三标/`+faststart`/`framemd5` 一致性/LUFS/True Peak/黑帧/静帧/转场纯白裁剪率/字幕数量与最大无字空窗）
- `qa_sheet_54.jpg`（54 帧全片总览拼图）
- `frames/`（每个字幕卡、每个转场峰帧、每个人脸模糊镜、落版三阶段高清放大帧）

若 `qa_metrics.json` 中任一硬校验项 `hard_pass == false`，**立即修复 `timeline.json` 重跑 Step 5–6**，无需送审。

### Step 7：独立无记忆盲审闭环（双向门禁）
- **当当前 Agent 客户端支持子 Agent（Orca / Claude Code / Codex / Antigravity）时（强制执行）**：
  1. 启动一个**全新无记忆、只读权限**的盲审子 Agent；
  2. **仅喂以下材料**（绝不传递你的剪辑对话与辩解）：
     - `references/blind-qa-checklist.md` 与 `references/brand-style-dna.md`（必须一并给盲审角色对照品牌规范——含字幕锚位/亮白背景对比度与 2.30s 官方落版末尾余弦淡出至 `#0C0B0D` 的正常收尾定义，避免把正常片尾淡出误报为黑帧缺陷而多跑返修）
     - `assets/authorized_models/model_male_black_tee.jpg` 与 `model_female_plaid_shawl.jpg`
     - `outputs/<run>/qa_sheet_54.jpg`、`outputs/<run>/frames/*.jpg`、`outputs/<run>/qa_metrics.json`、`outputs/<run>/timeline.json`
     - 本次需求标题、目标平台与脚本大纲
  3. 要求子 Agent 按 `blind-qa-checklist.md` 的 Part A + Part B + Part C 逐项看图审查，返回 `PASS` 或 `REVISE_REQUIRED` 并写入 `outputs/<run>/blind_qa_report.md`；
  4. 若为 `REVISE_REQUIRED`：按精确修改指令对 `timeline.json` 做外科手术式返修，重跑 Step 5 → Step 6 → Step 7（**最多返修 2 轮**；2 轮仍不通过则如实向用户汇报阻塞项）。
- **当当前客户端不支持子 Agent 时（自动降级）**：
  1. 输出 `qa_metrics.json` 摘要、`qa_sheet_54.jpg` 与 `frames/` 路径；
  2. 生成 `outputs/<run>/blind_qa_report.md` 人工逐条复核清单，提示用户亲自核验 Part A + Part B 后确认放行。

### Step 8：确认过审后回写共享防重台账
用户审片确认满意后，执行回写：
```bash
python .agents/skills/seejoy-video-creator/scripts/record_ledger.py \
  --timeline outputs/<run>/timeline.json \
  --platform Reels \
  --state rendered \
  --title "<视频标题>" \
  --summary "<1 句防重摘要：核心镜头与叙事结构>"
```
最后提醒同事执行共享提交（切勿自行未经授权提交）：
```bash
git add ledger/seejoy_used_ledger.json
git commit -m "ledger: record <episode_slug>"
git push
```
