# 分镜、声音与合成

## 把脚本拆成镜头

- 按 Seedance 等多镜头模型写的脚本，在单镜头模型（如 H3、Grok）上逐镜头生成。H3 单次请求最短 4 秒，短镜头生成后再裁短。
- 先按台词算时长，不要只看脚本标称时间。英文约每秒 2.5–2.8 个词，西语约每秒 2.5–3 个词（4 秒约 10 个西语词，更长台词用 6 秒）；放不下时提前在提案里告诉用户总时长会变长，不切断台词。
- **手机屏幕与 App 界面原则：** 默认不用 HTML 手工重画通用 App，也不要让生成模型直接画手机屏幕小字（极易乱码，仅在用户明确知情接受风险时才生成）。优先级：① 用户提供的真实 App 录屏或截图，原样使用；② 提案阶段向用户索取真实素材；③ 无真实素材时，人物镜头让手机背面朝向观众，并说明因此调整的画面；④ 若属安防监控类且用户批准“监控画面嵌进标准 App 界面”，使用 `scripts/app_feed.py` 渲染（参数与规范见 `references/categories/security-camera.md`）。
- 用户给的原始截图若本身是 AI 生成、带错字或水印，在提案里指出并请用户换真机素材，不要自行改字或重画。

## 首帧提示词（实测）

- 每个镜头写清人物服装和商品关键结构，逐项写明固定特征并限制多余部件（不超过三条核心禁止项）。
- 参考图的内容会被照搬：带人物的场景图当地点参考时，模型可能把人一起复制进去。需要无人画面时改用文生图或纯空景参考；需要近景时不传全身远景图。
- 想让人物面向观众时写明 `face clearly visible, never from behind`（只写“看着镜头”可能得到背影）。
- 出图后逐张查比例。尺寸不是 9:16 时保留原图，经用户同意后再裁切，或在剪辑里用 `"fit": "contain"` 完整放入加黑边。

## 视频提示词（实测）

- 开头写 `Starting exactly from the supplied first frame, one continuous take with no cuts.`，动作必须和首帧构图衔接。
- 对白写成引号内原文，注明语言、口音和说话人。单人说话写 `Only the man speaks`，结尾写 `no music, no narrator, no subtitles`。
- 缩写和数字按目标语种读音展开写（如西语 `IP65` 写 `I P sesenta y cinco`，`100%` 写 `cien por ciento`）。
- 画外音明确写 `off-screen`（无人镜头同时写明镜内空无一人）。强水声/环境声可能盖住人声的镜头，提醒用户重点试听。
- 商品局部活动而主体静止的动作，模型可能做成整体旋转或变形，提案时按 `batch.md` 1.05 提前说明风险与替代拍法。

## 声音与角色配音（全片统一真值源）

### 1. 画外旁白（成熟商业播音锁定，严禁盲选二次元音色）
- **优先使用成熟商业音色并先试听确认：** 严禁在公共音色池按热门度盲选（日语音色热门榜充斥动漫/Vtuber 腔，极易出戏）。开工前必须先运行 `<PY> <SKILL>/scripts/voice_audition.py audition --lang <ja|en|es|de> --out projects/<id>/review/voice_auditions` 生成 2–3 条 5 秒成熟商业试听样音，由用户亲耳选定后再用 `voice_audition.py synthesize` 批量合成（已内置去静音、85Hz 高通、2.8kHz 清晰度与平滑压缩的广播级润色，支持 `"effect": "speaker"` 对讲机滤波）。若用户指定 Fish Audio 付费版（`s2.1-pro`）及已验证的成熟商业 `reference_id`，同样必须锁定唯一音色全片及同系列不变。
- **整段生成或统一样本切分：** 保持整片音色、语速与响度完全一致，最后可跑 `<PY> <SKILL>/scripts/voice_check.py` 复核。

### 2. 镜头内人物对白（一人一音）
视频模型自带原声在多镜头间极易每镜换一个说话人（音高可相差一倍以上）。有角色对白时，提案阶段必须说清并选定以下一种方案，生成后对每个角色跑 `voice_check.py`：
1. **锁音色模型：** 使用明确支持跨镜头锁定角色声音的模型。
2. **静音配固定 TTS：** 将视频原声静音（`"clip_audio": false` 或单镜 `"mute": true`），为每个角色分配固定的 TTS `reference_id` 重新配音，同时在分镜阶段把说话画面安排成看不清口型的拍法（背影、侧脸、画外音、手部/手机特写）。
3. **只用视频模型原声（不接外部 TTS）时的集中声源法：**
   - **画外台词集中生成：** 把同一角色的全部画外台词按顺序写进 1–2 段 10–15 秒“该角色对镜头说话”的视频里，一次生成后只提取音频，用 `split_narration.py` 按句切开铺到各镜头，保证画外音天然来自同一把声音；
   - **出镜说话挑选：** 画面内开口说话的镜头，每个视频提示词里的角色声音描述（年龄、音高、口音、语气）必须逐字一致，并挑选音高与集中声源最接近的一版，不一致则重抽。

## 剪辑

剪辑、配乐、排版与验收必须严格遵守 **`references/directing-playbook.md`**、**`references/editing-craft.md`**、**`references/motion-design.md`**、**`references/anti-ai-polish.md`** 与 **`references/director-qc.md`**。

1. **先 0 元预演再动真视频**：首帧和旁白就绪后，先跑 `scripts/beat_detect.py` 提取 `music_library/` 所选商曲的节拍，再用 `scripts/animatic.py` 生成 0 元动态预演片确认节奏、配音与转场。
2. **砍掉 AI 发呆帧、绝不强行慢放**：用 `qc_media.py` 与抽帧定动作有效入出点（通常从 `0.25–0.4s` 切入，严禁 `speed < 0.92` 慢放硬凑旁白）；单镜时长随情绪和信息量错落变化（1.2–5s），避免机械固定 4 秒。
3. **写 `edit.json` v2.0（详见 `references/editing-craft.md` 与 `scripts/assemble.py`）**：
   - 合理混用 `cut`（踩拍/动作匹配）、`dissolve`、`smooth_left`/`slide_left`、`zoom_in`、`dip_white`（仅大幕转折）；
   - 开启统一商业调色（如 `"grade": "clean_jp_commercial"`）与细微胶片颗粒（`"grain": true`）消除镜头割裂；
   - 默认开启 `"clip_audio": true` 保留 AI 视频模型自带的原生环境音与动作声（有旁白时自动走 `"bed"` 环境底床），支持 `"audio_lead"` / `"audio_trail"` 做 J-cut/L-cut，并在关键感官镜前留出 `0.4–0.7s` 声音呼吸窗；**严禁后期硬塞画面内场景/物理音效（雨声、门铃、点击等）**，仅在剪辑动感转场处可按需保留极轻 `transition_sfx` 转场气声（单个原片有杂音/乱入人声时才单独设 `"audio_mode": "mute"`）；
   - BGM 只选 `music_library/` 录音室商曲，自动开启 `"vocal_pocket_eq": true` 与 `"duck": true` 人声侧链避让。
4. **视觉克制排版（详见 `references/motion-design.md`）**：
   - **严禁满屏右上角胶囊模板**（至少 40% 镜头零角标纯画面，仅 3–4 个硬卖点用差异化极简大字/印章点题）；
   - **严禁代码画假追踪框**（HTML/CSS/OpenCV 均禁止）；
   - 字幕用柔和底部渐变 + 纯白无衬线字体 + 1 个关键词高亮，去掉笨重黑框。
5. **非 9:16 镜头**（如横屏亚马逊主图视频设 `"width": 1920, "height": 1080`；竖屏里插入 `16:9` 监控原片设 `"fit": "contain"`）。
6. 最终成片必须逐条通过 **`references/director-qc.md` 十项死刑门禁**后方可交付。

## 界面和文字层

`assemble.py` 负责音视频拼接与页面骨架；本片独有的字幕、箭头、下单按钮等放进 `overlay.html` 和 `overlay.js`，时间用 `{{<id>.start}}`、`{{<id>.duration}}`、`{{<id>.start+0.5}}` 占位符。

- 真实 App 录屏或截图放进 `hyperframes/assets/`，在 `overlay.html` 里用 `<video>` 或 `<img>` 放到对应 `insert` 时段，不篡改原图内容。
- 文字放在竖屏安全区内：上方约 240px、下方约 480–660px、左右约 120px 避开平台遮挡区；同时对照各镜头首帧留白处排布，绝不压住人脸和商品主体（结尾商品镜头首帧须预留放 CTA 按钮的空位）。
- 不加用户未要求的字幕、卖点或 AI 披露小字。

## 渲染与成片技术标准

```bash
<PY> <SKILL>/scripts/render.py --project <id>
```

先运行 `hyperframes_compose` 的 `check`，再用 `render_existing` 输出 `renders/final.mp4`（`--check-only` 仅检查）。`timeline_track_too_dense`、`nested_structure_needs_subcomposition` 属结构建议，错误数为 0 即可继续。768P 原片（768×1344）等比放大到 1080×1920 时左右各裁约 8 像素，属于正常输出缩放。

**成片验收硬指标：**
- 分辨率 1080×1920，实际总时长符合提案目标范围，解码错误为 0，单帧级全黑检测无闪黑帧；
- 响度约 −15.5 LUFS，真峰值不高于 −1.5 dBFS；
- 整片渲染后**再跑一次完整 ASR**，确认无单镜漏检的尾部多余生成语音；
- 有旁白时：句间最长空白 ≤ 0.9 秒，最后一句说完后的无声结尾 ≤ 2 秒；
- 每个镜头中间及每个插入界面、结尾各抽帧核对，确认文字与按钮高对比度且未遮挡人脸与商品。
