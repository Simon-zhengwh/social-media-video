# SEE JOY 独立无记忆盲审清单（双向门禁：防错红线 + 完整度下限）

> **设计背景（2026-12-26 教训沉淀）**：如果审查清单只列“防错红线”，会形成单向惩罚，诱导剪辑方靠“删光字幕、砍掉转场、保平安但平庸空洞”来换取 PASS。因此本盲审强制采用 **双向门禁**——必须同时通过 **Part A（防错零容忍红线）**、**Part B（完整度与精彩度下限）**、**Part C（技术客观硬指标）**，方可给出 `PASS`。

---

## 盲审执行纪律（严格隔离）

- **盲审者身份**：全新无记忆（fresh context）的只读审片裁判，**严禁看到剪辑师的辩解过程或历史对话**。
- **唯一允许读取的输入**：
  1. 本清单（`references/blind-qa-checklist.md`）与品牌规范（`references/brand-style-dna.md`）
  2. 白名单授权模特参考照（`assets/authorized_models/model_male_black_tee.jpg`、`model_female_plaid_shawl.jpg`）
  3. 本次渲染产物：`qa_sheet_54.jpg`、`frames/` 中全部高清放大帧（字幕帧、转场峰帧、人脸模糊帧、落版帧）、`qa_metrics.json`、`timeline.json`
  4. 本次策划目标（标题/玩法/平台/脚本大纲）
- **先看图、再看指标、最后写裁决**：严禁只看 `qa_metrics.json` 不看图就放行！

---

## Part A：防错零容忍红线（任一触发 → 直接 `REVISE_REQUIRED`）

| 编号 | 审查维度 | 必须核查的画面/数据证据 | 退回条件 |
| :---: | :--- | :--- | :--- |
| **A1** | **三档人脸合规** | 逐帧对照 54 帧拼图 + 高清放大帧 + 两张白名单照 | ① 出现任意真实穿制服/明档员工正侧脸（含杜师傅）；② 出现非白名单普通顾客/路人/儿童清晰可辨正侧脸（含玻璃/镜面反光）未做软椭圆模糊；③ 人脸模糊呈硬矩形方块、漏帧或盖住筷子食物 |
| **A2** | **食材与场景禁区** | 重点放大检查所有寿司、海鲜台、大厅、桌面边角 | ① 任何螃蟹腿、雪蟹腿或寿司中红白仿蟹柳（`SJ.CRAB`）；② 任何空厅、空桌、空卡座、未上锅的空黑炉口（`SJ.EMPTY`）；③ 残盘脏桌、穿帮器材、原片水印、意外节庆杂物/竞品罐装饮料 |
| **A3** | **画质与色域** | 核查每镜清晰度、曝光、旋转与 `qa_metrics.json` | ① 明显失焦糊片或急甩残影；② 10-bit HLG 未转 SDR 导致过曝泛白/发灰；③ 非 `1080×1920`、`30fps` 或缺失 `bt709` 三项色域标；④ 正片区间内存在意外/非计划突兀黑帧或静帧卡顿（**严禁将 2.30s 官方落版末尾约 0.3–0.7s 含 `outro_03_end` 向 `#0C0B0D` 的柔和余弦淡出判为黑帧缺陷，`black_events` 已排除该收尾区**） |
| **A4** | **字幕与品牌视觉** | 核查所有含字高清放大帧 | ① 出现粗黑硬描边、硬矩形阴影盒、右上常驻小 Logo 或硬顶黑条；② 字幕左右乱飘不居中或超出安全区（`x<87`/`x>907`/`y<269`/`y>1460`）；③ 字幕遮挡人脸五官或核心食物动作点；④ 英文拼写/语法错误、违背事实真值（乱写过期价格 `$56.99`/`$49.99`、臆测和牛/辣度）；⑤ 片尾虚化前 `0.40s` 字幕未退净；⑥ 固定锚位（如 `LOWER_CENTER`）下方落在大面积亮白锅沿/白瓷碗反光区导致对比度不足、难以一眼看清（应优先切换至另一固定居中锚位如 `UPPER_CENTER`，或在保持零黑描边前提下适当加深柔影） |
| **A5** | **转场与落版** | 核查转场峰帧与落版三帧（起虚/Logo 停留/末帧） | ① 转场出现纯白爆闪（`max_white_clip_pct > 0.5%`）、边角镜像撕裂或花哨廉价特效；② 片尾不是 2.30s 高斯虚化 + 居中完整 `SEEJOY_White.png`（Logo 被裁切、变形或被文字压挡）。**注意**：2.30s 落版末尾（最后约 0.3–0.7s，含末尾帧 `outro_03_end`）按 `brand-style-dna.md` 规范柔和余弦淡出至深暗背景 `#0C0B0D`，属于品牌正常落版收尾，**严禁判为黑帧或 Logo 缺失缺陷** |
| **A6** | **音画与双版本一致性** | 核查 `qa_metrics.json` | ① `framemd5_identical != true`（有/无 BGM 视频流非逐帧一致）；② 集成响度超出 `-15.0 ± 1.0 LUFS` 或 `True Peak >= -1.0 dBTP`；③ 正文出现异常数字静音断轨（`min_body_200ms_dbfs < -48` 且无明确冷场定格表演） |

> **A3 / A5 片尾淡出防误报口径**：官方 2.30s 落版末尾（最后约 0.3–0.7s，含末尾帧 `outro_03_end`）按 `brand-style-dna.md` 规范柔和余弦淡出至深暗背景 `#0C0B0D`，**属于品牌正常落版收尾，严禁判为黑帧缺陷（`black_events` 已排除该收尾区）**；只有正片区间内或非计划的突兀黑帧才算 A3 缺陷。

---

## Part B：完整度与精彩度下限门禁（防“删光字/太素/水片”，任一不达标 → `REVISE_REQUIRED`）

| 编号 | 审查维度 | 必须满足的下限标准 | 退回条件 |
| :---: | :--- | :--- | :--- |
| **B1** | **字幕完整叙事密度** | 14–16s 菜品/巡礼/聚餐/节庆片须有 **4–6 句完整叙事字幕**（覆盖开场钩子 + 中段推进 + 结尾收束），正文连续无字空窗 **`≤ 4.5s`**（仅纯电影氛围片 `cinematic_ambient` 允许 2–3 句） | 字幕 `< 4` 句（非氛围特例）、最大无字空窗 `> 4.5s`、或靠删空字幕逃避遮挡 |
| **B2** | **前 2 秒黄金开场** | 0–2s 必须有强视觉食欲或满座热气冲击 + 清晰首屏 Hook 文案 | 开场空洞静态、无食物/热气吸引力、或画面与首句文案脱节 |
| **B3** | **文图严格对应** | 每一句字幕描述的卖点都在当镜画面中肉眼直接可见 | 写 `AYCE` 只有单盘孤碗、写 `drinks` 却没看到饮品、写 `one pot per person` 看不出个人锅位 |
| **B4** | **简约转场与动感节奏** | 12–20s 成片具备 **1–2 处简约高级转场**（暖金漏光或同向微动模糊，对标 `010`），镜头切换利落不拖沓、不重复同一素材/互斥组 | 零转场且节奏呆板如 PPT、或同一动作结构（下肉+夹肉）机械重复超过 2 次 |
| **B5** | **观众视角整体观感** | 像真实纽约食客刷 Reels/TikTok 一样通看 54 帧连贯故事线 | 开头平淡、中段跳戏、结尾戛然而止没有收束感、或节庆片毫无节日视觉氛围 |

---

## Part C：盲审输出模板（必须落盘至 `outputs/<run>/blind_qa_report.md`）

```markdown
# Blind QA Report — <episode_slug> (Round <N>)

- **Verdict**: `PASS` | `REVISE_REQUIRED`
- **Platform / Playstyle**: <Reels/TikTok> · <playstyle>
- **Visual Evidence Reviewed**: `qa_sheet_54.jpg`, `<N> key frames`, `qa_metrics.json`, `timeline.json`, `2 authorized model refs`

## Part A — Red-Line Audit (A1–A6)
- [PASS/FAIL] A1 Face compliance: <具体看到的人物、帧号/秒数、是否匹配白名单或已软椭圆模糊>
- [PASS/FAIL] A2 Food & scene taboos: <具体检查了哪些寿司/桌面/大厅边角>
- [PASS/FAIL] A3 Technical quality & bt709: <分辨率/帧率/色域/清晰度/黑帧静帧结论>
- [PASS/FAIL] A4 Brand typography & facts: <锚位、配色、零描边、安全区、文案事实核查>
- [PASS/FAIL] A5 Transitions & 2.30s outro: <转场帧号、纯白裁剪率、Logo 落版完整性>
- [PASS/FAIL] A6 Audio & dual-master sync: <LUFS / True Peak / framemd5 一致性>

## Part B — Completeness & Quality Floor (B1–B5)
- [PASS/FAIL] B1 Subtitle density & max gap: <句数、最大空窗秒数>
- [PASS/FAIL] B2 First-2s hook: <首屏画面与文案吸睛度评估>
- [PASS/FAIL] B3 Text-visual alignment: <逐句核对文图一致>
- [PASS/FAIL] B4 Minimalist transitions & pacing: <转场数量、镜头节奏与防同质化>
- [PASS/FAIL] B5 Viewer perspective: <完整观众体验一句话评价>

## Required Surgical Fixes (only if REVISE_REQUIRED)
1. [A?/B?] <精确到 shot_id / 帧号 / 秒数 / 坐标的可执行修改指令>
```
