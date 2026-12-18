# 渠道、配音、音乐和模型细节

## 渠道选择与切换

**相同首尾帧不是外观锁定器。** 它要求回到开场构图，可能造成推近后倒退、动作回放或变形返回。默认只用首帧；原稿确需循环或同构图终点时才用相同尾帧，在镜头 same_end_frame_reason 说明依据，仍须验中间完整过程。

各渠道并存，图片和视频分别选择；持久化默认值以仓库 `relay_providers.yaml` 的 `routing.default_tools` 为准，不以本文件的历史示例代替当前配置。当前约定：

- 图片：默认 **tokenshop Nano Banana 2.1**（`relay_tststs_nano_banana_2_1`，模型 `gemini-nano-banana-2.1`，¥0.08/张实测直接输出 2752×1536 2K+，支持最多 6 张多参考图 `image_to_image` 高保真图生图）；同站保留 `relay_tststs_gpt_image_2_6`（¥0.006–0.008/张，适合纯场景/概念草图），OmniaKey 保留 `relay_omniakey_nano_banana_2_1`（1K \$0.019 / 2K \$0.029）作为备用。**铁律：所有带真实商品的镜头首帧，必须走多图参考 `image_to_image`（传入真机正/侧/安装等参考图），绝不允许靠纯文字描述文生图！**
- 视频：默认 **tokenshop Grok 1.5**（`relay_tststs_grok_video_1_5`，模型 `grok-imagine-video-1.5`，1080p ¥0.11/秒、720p ¥0.09/秒、480p ¥0.07/秒，密钥变量 `TSTSTS_MEDIA_API_KEY`，支持文生 / 首帧 / 首尾帧，1–15 秒）；同仓库保留 **PoYo MAGI-2**（`relay_poyo_magi_2`，1080p \$0.08/秒，支持多图参考）、**Wan 3.0**（`relay_poyo_wan3_0_i2v` / `t2v` / `ref` / `prime_i2v`）与 **OmniaKey MiniMax H3**（`relay_omniakey_minimax_h3`），用户点名时按需切换。
- 配音：Fish Audio 直连（非中转站），工具 `fish_audio_tts`，密钥变量 `FISH_AUDIO_API_KEY`，详见下方「配音（Fish Audio）」。
- 密钥只放在仓库 `.env` 或环境变量中；不写入技能、YAML、示例、日志或交付物。

用户明确要求切换渠道（包括按“站点 + 模型 ID”指定，如“默认用 eva 的 `tj-sd2.5-flash-720p`”“切回 tokenshop 的 `grok-imagine-video-1.5`”）就是该项本机默认渠道切换的授权，无需重复询问。每个同事本机的 `relay_providers.yaml` 独立保存个人默认路由，`update.cmd` 增量合并团队新模型时不会覆盖个人默认渠道。支持两种切换命令：

```powershell
# 方式 1：按站点（支持别名 tokenshop / eva / omniakey / poyo）+ 模型 ID 切换（推荐）
.venv/Scripts/python.exe -X utf8 -m tools.relay route --kind video --relay eva --model tj-sd2.5-flash-720p
.venv/Scripts/python.exe -X utf8 -m tools.relay route --kind video --relay tokenshop --model grok-imagine-video-1.5

# 方式 2：按已注册工具名切换
.venv/Scripts/python.exe -X utf8 -m tools.relay route --kind video --tool relay_tststs_grok_video_1_5
```

若用户报的是**已有站点上刚上线、但本地尚未登记的新模型 ID**：先用只读 `--verify`（免费 `GET /v1/models`）核验该模型确实在线，再用 `add-model` 克隆同站同系列协议模板并可顺手 `--set-default`（不传单价参数时默认清空价格标为未定价，绝不照搬旧模型单价，真实生成前仍走费用确认）：

```powershell
.venv/Scripts/python.exe -X utf8 -m tools.relay add-model --relay eva --model <新模型ID> --from relay_eva_tj_sd2_5_flash_720p --verify --set-default
```

`--kind image` 同样可单独切换图片默认工具。切换不删除旧渠道或密钥，不移动历史任务，也不发起生成。用户明确要求撤回某渠道时，删除该渠道配置与对应本地密钥，并将默认值恢复到保留的渠道。用 `relay route` 和 `relay check` 核验结果。

新项目按当前默认值提案，获批后仍以 `preferred_tool` 锁定；用户显式指定的渠道优先于默认值。已有 `.relay-job.json` 始终使用记录中的原工具恢复，不能把旧任务 ID 交给新渠道。默认渠道失败时如实报告，不自动改走另一家。渠道切换不等于授权重做失败视频或新增付费调用。

新增渠道时用只读 `GET /v1/models` 核验 Key 与精确模型 ID，按该渠道协议登记提交、查询和下载映射；模型列表可用不等于生成链路实测通过。先做本地 Mock 测试和 `dry_run`，真实生成仍走费用批准。新渠道费率未知时明确说明，不能照搬旧渠道报价；未经明确授权不传 `allow_unpriced: true`。

## 配音（Fish Audio）

Fish Audio 是团队默认配音渠道，密钥在本机仓库 `.env`。默认值：

- 模型：`s2.1-pro-free`（团队默认）；付费版为 `s2.1-pro`。免费期截止前后先核对是否仍可用。
- 音色：官方 Sarah，`voice_id: 933563129e564b19a115bedd57b7406a`（作者 `Fish Official`，英文女声）。同名公开音色很多，不要按名称重新搜索后随意替换。

通过 `tts_selector` 调用，必须同时传下列参数：

```python
{
    "preferred_provider": "fish_audio",
    "model": "s2.1-pro-free",
    "voice_id": "933563129e564b19a115bedd57b7406a",
    "allow_non_relay_paid": True,  # relay_only 策略下不传会被拦截
    "text": "...",
    "output_path": "projects/<id>/assets/audio/<name>.mp3",
}
```

2026-11-06 已实测：选择器、音色和音频下载全链路通过；英文 84 字符生成 4.94 秒 MP3；余额调用前后不变。工具返回的 `cost_usd` 仍按代码中过期的促销日期估算，实际费用以 `GET https://api.fish.audio/wallet/self/api-credit` 的余额变化为准，该接口只读。

免费模型的限制：官方开发者页写明免费至 2026-11-30（博客同时出现 8 月 31 日，日期曾多次变动），无 SLA，请求可能用于改进模型，部分商用场景受限。仓库的 `fish-audio-tts` 技能要求生产或客户旁白不走免费模型；用于商业成片时，提案中要提醒用户并给出 `s2.1-pro` 选项（$15/百万字节），由用户决定。免费期结束或调用失败时如实报告，不自动改用付费模型或其他供应商。

同一段英文用付费 `s2.1-pro` 时比免费版更慢（84 字符为 5.64 秒，免费版 4.94 秒）。写分镜时按每秒约 2.4 个英文词估算，生成后逐句用 `ffprobe` 核对时长；超出时交给用户决定改时长、改词或调语速，不擅自处理。`prosody: {"speed": 1.1}` 能传到 Fish，但 2026-11-06 实测各句时长变化从 -17% 到 +2%，不能当作精确的倍速；每句首尾约有 0.15 秒静音，核算时长时用 `silencedetect` 扣除。

## 背景音乐（精选商用曲库优先，严禁盲用 Freesound 与外挂假音效）

- **背景音乐（BGM）铁律：** **严禁**让 Agent 从 Freesound/Openverse 盲搜业余循环乐直接当商业成片 BGM（尤其是 `"corporate"` / `"uplifting"` 罐头词）。默认**必须从仓库精选曲库 `music_library/`**（已收录 30 首 Mixkit Stock Music Free License & 日本 BGMer 录音室级免署名可商用曲目，分类清单见 `music_library/CATALOG.md`）中按片子风格挑选 2–3 首候选供用户确认，并用 `scripts/beat_detect.py` 提取节拍做卡点剪辑。
- **环境音、动作声与转场气声边界：** **严禁**后期外挂硬塞画面内的场景/物理音效（雨声、门铃、点击声、脚步声等），这类声音一律写进视频提示词交由视频模型原生同步发挥、后期默认保留原声底床（仅对有杂音或乱入外语的单镜静音）；仅剪辑层动感转场可按需保留极轻 `transition_sfx` 转场专用气声（如 `music_library/sfx/whoosh_soft.mp3`，`-24 dB`）。

```powershell
# 查看精选商用曲库目录并测 BGM 节拍
.venv/Scripts/python.exe -X utf8 <SKILL>/scripts/beat_detect.py music_library/technology_digital_clouds.mp3 --start 4 --duration 45
```

下载时会写入 `<output>.license.json`，记录标题、作者、授权和来源页，随项目保留。Agent 听不到音频，不能声称听感合适：提供 1–2 首候选，由用户试听后决定。商用前让用户到来源页复核授权；CC0 由上传者声明，不能保证绝对无版权争议。Freesound 文件是 hq 预览 MP3，音质可用但不是无损原文件。

需要署名也可接受时才传 `--license by`，并把 `.license.json` 的 `attribution` 提供给用户放进发布文案。用户自有曲目优先：放在仓库 `music_library/`。

## MiniMax H3（OmniaKey）

使用精确工具 `preferred_tool: relay_omniakey_minimax_h3`、模型 `minimax-h3`。它使用 OmniaKey Media Tasks 协议，不是 MiniMax 官方 v2 地址，也不是 Grok 的 `/videos/generations`。接入模板见仓库 `relay_providers.omniakey.example.yaml`；最新限制和报价以该站视频文档 `https://docs.omniakey.com/en/media/video` 及运行时 registry 为准。

| 用法 | operation | 本地素材参数 |
|---|---|---|
| 文生视频 | `text_to_video` | `prompt`；不传图片 |
| 首帧图生视频 | `image_to_video` | `reference_image_path` |
| 首尾帧图生视频 | `image_to_video` | `reference_image_path` + `last_frame_path` |
| 参考图生视频 | `reference_to_video` | `reference_image_paths: [...]` |

首帧决定开场，参考图仅引导主体或风格，不能互相替代；首尾帧和参考图不得混传。当前适配器的参考模式接收图片，不能据此声称已支持参考音频或视频输入。参考图数量以工具限制为准。

时长为整数 4–15 秒；最低档是 `768P`，另有 `2K`，不要沿用其他渠道的 1 秒、480p 参数。文生视频用具体画幅；图生视频一般跟随首帧形状，不能仅凭 aspect_ratio 保证输出尺寸。H3 自带音轨，默认保留原片，静音仍需用户明确要求。

2026-11-05 的首帧实测已通过提交、查询、下载、SHA-256 比对和完整解码；请求 4 秒/768P，返回 4.458 秒/768×960，带音轨。文生视频、参考图和首尾帧的本地契约测试、dry_run 通过，但尚未分别真实生成；不要把这些测试等同于线上实测。

2026-11-06 的 9:16 首帧模式实测：2K 输出 1440×2560，768P 输出 768×1344，都是 24fps；请求 4/5/6 秒分别返回约 4.46/5.17/6.58 秒，按分镜裁剪即可。原声响度约 -9 到 -11 LUFS，合成时要统一。

提示词要点（实测）：视频提示词必须描述首帧的实际构图，不能要求与首帧不同的景别；首帧是完整产品而提示词写“特写”时，模型在 1.17 秒处自行硬切，特写中产品天线消失。结尾写明 one continuous take、no cuts、no sudden zoom 后，同一镜头未再检出切镜。批量后用 ffmpeg `select='gt(scene,0.2)'` 检查切镜。

动作实测（2026-11-12，同一个“老人被地毯绊倒”镜头）：Grok Imagine 1.5 连续三次把摔倒演软了（自己慢慢坐下、站直晃一阵、扔出的篮子悬在空中）；换 H3 后第一次就演出了往前扑倒，但下落偏慢（约 1.5 秒）、镜头往右下漂；首帧改为产品可见、提示词写明固定机位和重力后，第二次约 1 秒落地，机位固定。H3 自带响亮的原声（峰值接近 0 dB），剪辑时要静音或单独处理。单个镜头换渠道：在镜头里写 `video_tool` 和该渠道支持的 `resolution`、`duration`（H3 为 768P、4–15 秒），单独用 `--only` 生成，需要用户同意。

并发（2026-11-05 实测）：同时提交 7 段时，4 段成功，3 段返回 `The generation service is busy`。批量脚本默认把所有镜头一次并发提交；某个渠道再出现 busy 时，在该模型配置的 `limits` 里加 `max_concurrent: <数量>` 限流（或临时传 `--workers`）。失败重试属于新的付费提交，需用户批准并传 `confirm_resubmit: true`。`gpt-image-2` 并发 12 张（6 路）未被限流，但可能忽略 9:16，实测文生图和图生图都返回过其他比例（1024×1536、1458×1536），出图后要核对尺寸，再做视频。

工具将素材映射为 `input.media[]` 的 `first_frame` / `last_frame` / `reference_image`，并为每次任务持久化独立的 `Idempotency-Key`。整个请求（包括 Base64）不超过 1 MiB。两个分辨率按各自 `per_second_by_resolution` 费率估算，不混用报价。区分文档声明、本地契约测试通过和逐模式真实生成通过，未实测的模式不得写成已实测。

## MAGI-2 与 Wan 3.0（PoYo）— 按模型能力差异化拍法

不能把 Grok / H3 那套“全靠单张首帧硬撑 4 秒”的老办法直接照搬到 MAGI-2 上。接入 PoYo 后，按模型强项选对模式：

### 1. MAGI-2（`relay_poyo_magi_2`，1080p 固定 \$0.08/秒，4–30 秒）
- **双模式分工（必须按镜头类型二选一，PoYo 接口禁止混传 `image_urls` 与 `reference_image_urls`）：**
  1. **多图参考模式（`operation: "reference_to_video"`，`reference_image_paths: [...]`，最多 10 张）—— MAGI-2 最大优势**：
     - **适用**：需要**多角度锁定商品结构**（把产品正面、侧面、安装图一起喂进去）、**跨镜锁定同一人物+场景+商品**、或**大动作/转角运镜**（单张首帧容易侧面穿帮的镜头）。
     - **优势**：不需要先硬画一张“完美构图首帧”，直接传真机多角度原图 + 场景/人物参考图，用提示词描述运镜与动作，MAGI-2 自己组织视角且结构一致性远高于单首帧。
  2. **首帧 / 首尾帧模式（`operation: "image_to_video"`，`reference_image_path` + 可选 `last_frame_path`）**：
     - **适用**：需要**精准锁死开场构图**（如特写慢推、固定机位监控视角、与上镜无缝衔接的画面）。使用首帧时 `aspect_ratio` 可传 `"auto"` 自动继承首帧比例。
- **长镜头与时间轴能力**：支持 4–30 秒单次生成，连贯动作或两段小剧情可以直接给 6–10 秒并用时间戳/分步提示词控制，不必像 Grok/H3 那样死拆成 4 秒硬切。
- **原生音画注意事项（2026-12-01 实测）：** MAGI-2 画质（真 1080p）与多图参考商品一致性出色，但若英文提示词里提及“语音/对讲”而未限定语种，会自动生成英语对白。**实操规范**：不需要人物开口的镜头一律写明 `no speech, no voices, natural realistic ambient sound only`，后期默认保留自然原生环境音，仅对乱入外语或有杂音的单镜静音（严禁后期硬贴外挂假音效）。

### 2. Wan 3.0（PoYo `relay_poyo_wan3_0_*`，2–30 秒）
- PoYo 将 Wan 3.0 按模式拆为 3 个工具：首帧/首尾帧 `relay_poyo_wan3_0_i2v`、文生 `relay_poyo_wan3_0_t2v`、多图参考 `relay_poyo_wan3_0_ref`（另有高速档 `relay_poyo_wan3_0_prime_i2v`）。
- 价格按分辨率阶梯（480p \$0.05/s、720p \$0.10/s、1080p \$0.20/s）：
  - **480p（\$0.05/s）**：适合极低成本快速试动作/测镜头节奏；
  - **720p/1080p**：适合纯刚体产品首帧保真对比；注意 1080p 下 MAGI-2（\$0.08/s）反而比 Wan 3.0（\$0.20/s）便宜一半以上。
- 本地图片均通过 PoYo 同源免费接口 `POST /api/common/upload/base64` 自动上传换取临时 HTTPS URL（72 小时有效，0 扣费），无需外部图床。

## Gemini Omni 1.2 Flash（EVA API 网关 · 按次一口价）

- **工具名 / 模型 ID**：`relay_eva_gemini_omni_1_2_flash` / `gemini-omni-1.2-flash`，网关 `https://api.eveapis.com`，密钥变量 `EVA_API_KEY`（须绑定 `default` 分组）。
- **计费与分辨率策略（核心省钱法则）**：360p / 480p / 720p / **1080p 均为 ¥1.00 / 条一口价**（4K 为 ¥1.50 / 条），时长 **3–15 秒同价**，帧率 24fps，仅支持 `16:9` / `9:16` / `auto`（不支持 `1:1`）。
  - **直接用 `1080p`**：不要浪费额度跑 360p/720p 草稿，一步到位出 1080p；
  - **吃满单条时长（一镜多切）**：适合把关联剧情（如痛点→特写、触发→反应、对话→收件）合成 1 条 8–10 秒多切镜 Prompt，¥1.00 顶过去 2 条按秒计费视频；
  - **先用 ¥0.08 Nano Banana 2.1 锁首帧，再传 `reference_images`**：支持最多 **10 张参考图**（不支持独立首尾帧）。传入已验收的 16:9 实景首帧（`@图片1`）+ 官方高清产品参考图（`@图片2`…），在提示词里按顺序显式用 `@图片1` / `@Image 1` 引用，防止硬件外观漂移。
  - **原声控制**：不需要 BGM 的纯视频素材必须在提示词写死 `no background music, natural synchronized ambient sound and SFX only`，把配乐统一留给后期 `assemble.py` 三总线混音。
- **上传与下载协议**：本地素材自动走 EVA 三步分片图床（`POST /v1/video/uploads` → `PUT .../chunks/{i}` + `X-Chunk-SHA256` → `POST .../complete`）换取临时 HTTPS URL；提交携带 `Idempotency-Key` 防重扣；成片优先走 `GET /v1/videos/{task_id}/content` 网关代理拉流（24 小时内有效，避免上游 CDN 403）。

## Seedance 2.5 Flash · 特价 720P 按秒线（EVA API 网关）

- **工具名 / 模型 ID**：`relay_eva_tj_sd2_5_flash_720p` / `tj-sd2.5-flash-720p`（共用 `EVA_API_KEY`，`default` 分组）。
- **计费与规格**：固定 `720p`，**¥0.196 / 秒**（按输出秒数计费，参考素材不另收费），时长 **4–30 整数秒**，比例支持 `16:9` / `9:16` / `1:1` / `4:3` / `3:4` / `21:9`，平均成片约 2 分 35 秒，无水印、自带原生音画。
- **素材模式与互斥约束**：通过 `reference_assets` 传参（本地图片自动走 EVA `chunked_sha256` 分片上传换 HTTPS 链接），**支持首帧 + 尾帧（`first_last_frame`），也支持最多 10 张参考图（`reference_to_video`），但首尾帧不能与其他参考素材混用**（代码已拦截混传）。
- **切换为本机默认视频**：`.venv/Scripts/python.exe -X utf8 -m tools.relay route --kind video --relay eva --model tj-sd2.5-flash-720p`。

## Seedance 2.5 Flash · 线路 L（EVA API 网关 · 按秒计费）

- **工具名 / 模型 ID**：`relay_eva_seedance_2_5_flash_line_l` / `seedance-2-5-flash-second-line-l`，共用 `EVA_API_KEY`（`default` 分组）。
- **计费与规格**：`480p` ¥0.145/秒、`720p` ¥0.26/秒，时长 **4–30 整数秒**，比例支持 `16:9` / `9:16` / `1:1` / `4:3` / `3:4`，最多 10 张参考图（通过 `reference_assets` 传参，不支持独立首尾帧，提示词按顺序用 `@图片1` / `@图片2` 引用），无平台水印、自带原生音画。平均耗时约 4–6 分钟。
- **最佳实践**：按秒计费下单价与单条长度无关，但拆成 **9–12 秒段落** 比单条 30 秒返工风险更低；优先做 1 段 8–10 秒 720p 样片验货后再批量跑其余段落。

## Veo 3.1 Lite HD（EVA API 网关 · ¥0.60/条 · 1080P，仅作备选）

- **工具名 / 模型 ID**：`relay_eva_veo3_1_lite_hd` / `veo3.1-lite-hd`（同站 `veo3.1-fast` 1080p 实测返回上游 404，仅 `veo3.1-lite-hd` 跑通 1080p），共用 `EVA_API_KEY`（`default` 分组）。固定 8 秒、`1920×1080`、**请求体禁止传 `seconds`**，以 `reference_images` 传首帧/参考图。
- **2026-12-16 团队基线与个人自选说明**：团队初始默认视频仍为 `tokenshop`（`relay_tststs_grok_video_1_5`），因早期 EVA 三条旧线（`gemini-omni-1.2-flash`、`seedance-2-5-flash-second-line-l`、`veo3.1-lite-hd`）实测抽卡瑕疵率偏高；但每位同事都可以随时通过 `tools.relay route --kind video --relay <站点> --model <模型ID>` 把自己本机默认切换到 `eva`（如 `tj-sd2.5-flash-720p`）或其他任意渠道，用户点名时一律按用户指定的站点与模型执行。
