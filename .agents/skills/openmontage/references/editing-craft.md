# 企业级剪辑技法与 `assemble.py` 引擎全解（editing-craft）

一线商业剪辑师剪片有一条铁律：**Audio first, rhythm second, visuals third（先立声音，再定节奏，最后铺画面）**。本指南规定如何把 `assemble.py` v2.0、`beat_detect.py`、`voice_audition.py`、`animatic.py` 组合成真正专业级的商业后期流水线。

---

## 1. 0 元动态预演铁律（Animatic First，彻底告别盲目烧视频费）

任何新项目在花 1 分钱生成 AI 视频前，必须完成 3 步零成本门禁：
1. **成熟商业音色试听（`voice_audition.py audition`）**：严禁盲选二次元/Vtuber 公共音色！先生成 2–3 条 5 秒成熟播音试听样音，由人耳选定后再生成全篇旁白。
2. **精选商用曲库定曲 + 节拍分析（`music_library/` + `beat_detect.py`）**：严禁盲用 Freesound 业余循环当商业 BGM！从仓库 `music_library/`（30+ 首 Mixkit/BGMer 免署名录音室曲目）中按情绪定曲，用 `beat_detect.py` 测出真实 BPM 与强拍（`downbeats`）。
3. **0 元动态预演（`animatic.py`）**：用首帧图 + 已确认旁白 + 曲库 BGM + 真实转场和音效，10 秒渲染 `review/animatic_preview.mp4`。**配音、BGM、节奏、信息密度全在花视频费前锁定！**

---

## 2. 专业转场克制法则（告别“实习生全硬切”与“廉价花字转场”）

`assemble.py` v2.0 支持在 `edit.json` 的每个 segment 上声明 `transition`（通过 FFmpeg `xfade` 帧级精确烘焙进 `master.mp4`，且 `marks` 时间锚点自动扣除重叠，音画零漂移）：

| 转场类型 (`transition.type`) | 推荐时长 | 专业使用场景 | 占比建议 |
|---|---|---|---|
| `cut` | 0s | **踩音乐强拍/鼓点、动作衔接（Match on Action）、快节奏痛点切入** | **50–60%** |
| `dissolve` / `fade` | `0.24–0.35s` | 温和的时间流逝、同环境光影微变、结尾柔过渡 | **15–20%** |
| `smooth_left` / `slide_left` / `blur` | `0.20–0.28s` | 功能切换、高能量产品演示推进（配极轻 `whoosh` 气声） | **15%** |
| `zoom_in` | `0.22–0.28s` | **手部触屏/按键 → 瞬间冲进全屏高清画面** | 按需 1–2 次 |
| `dip_white` / `dip_black` | `0.32–0.42s` | **仅用于大幕转折**：痛点 → 解决方案揭晓；功能演示 → 结尾品牌定格 | **全片 1–2 次** |

**铁律**：绝不连续 3 个镜头用同一种花哨转场；转场时长控制在 `0.20–0.38s`，绝不拖泥带水。

---

## 3. 声音设计四总线架构（为什么专业广告听着高级？）

`assemble.py` v2.0 内置 4 条独立广播级音轨总线：

1. **Bus 1：成熟商业人声（Voiceover / Dialogue，−16 LUFS）**
   - `voice_audition.py` 自动裁掉首尾死寂并做广播级人声润色（85Hz 高通去闷、2.8kHz 清晰度微提、平滑压缩）。
   - 监控对讲/电话传声直接加 `"effect": "speaker"`，自动套用真实 340Hz–3.2kHz 扬声器带通滤波 + 微反射。
2. **Bus 2：真实环境音与 Foley 音效（Sound-First 呼吸窗）**
   - **绝对不要全片静音又把 Foley 埋在 −18 dB 下听不见！**
   - **J-cut / L-cut（音画错位）**：在雨镜（IP66 防水）、门铃、触屏点击前，让音效**提前 `0.25–0.55s` 进场**（或在镜头开头留出 **`0.5–0.8s` 无旁白纯环境音呼吸窗**），再进人声！
   - 使用 `"target_lufs"` 精准控制 Foley 响度（如大雨声设 `"target_lufs": -19`，门铃声 `"target_lufs": -17`），保证人耳一听就真、绝不被旁白淹没；也可以对单个环境音优秀的视频镜头设 `"audio_mode": "bed"` + `"audio_lead": 0.35` 保留原声做 J-cut！
3. **Bus 3：克制转场气声（`transition_sfx`）**
   - 可在 `edit.json` 配 `"transition_sfx": {"file": "music_library/sfx/whoosh_soft.mp3", "volume_db": -22}`，自动在非 `cut`/`dissolve` 的动感转场点轻垫一层高级空气感（切忌过大喧宾夺主）。
4. **Bus 4：录音室商用 BGM（Vocal-Pocket EQ + 智能人声侧链避让）**
   - `assemble.py` 会自动给 BGM 切出 **人声声学槽（−3.5 dB @ 2.4 kHz `vocal_pocket_eq: true`）**，保留低音律动与高频光泽，却绝不跟人声打架；
   - 侧链避让（`"duck": true`）采用**电影级平缓参数（`attack=180ms, release=1400ms, ratio=2.2, knee=6`）**，绝不使用快抽蓄参数，杜绝句间配乐乱跳/抽搐感；
   - **人声零重叠硬门禁（`min_vo_gap: 0.25`）**：`assemble.py` 会逐句实测时长并打印 `Voiceover Timing Audit` 表，只要任意两句人声重叠、间距 `< 0.25s` 或超出片尾总长，脚本直接强制报错中止，绝不带病渲染！

---

## 4. 全片统一调色与去 AI 塑料感（Color Grade + Film Grain）

在 `edit.json` 顶层开启：
- `"grade": "clean_jp_commercial"`（日系清新商业片）/ `"crisp_tech"`（数码科技）/ `"warm_lifestyle"`（温暖家居）/ `"natural_ugc"`（原片实拍）；
- `"grain": true`：叠加极细微 35mm 有机颗粒（`noise=alls=3:allf=t+u`），能把 10 多个独立生成的 AI 镜头瞬间融合成“同一台物理摄影机拍出来的统一质感”，显著削弱 AI 平滑塑料感。

---

## 5. `edit.json` v2.0 专业模板速查

```json
{
  "width": 1920,
  "height": 1080,
  "grade": "clean_jp_commercial",
  "grain": true,
  "clip_audio": false,
  "segments": [
    { "clip": "s01a", "in": 0.0,  "out": 1.4, "label": "hook_pain" },
    { "clip": "s01b", "in": 0.35, "out": 3.4, "label": "sol_wide",
      "transition": { "type": "dip_white", "duration": 0.32 } },
    { "clip": "s03",  "in": 0.25, "out": 1.9, "label": "touch_tap", "speed": 1.15,
      "transition": { "type": "smooth_left", "duration": 0.24 } },
    { "clip": "s04",  "in": 0.2,  "out": 4.2, "label": "plate_4mp",
      "ken_burns": { "from": 1.0, "to": 1.24, "cx": 0.45, "cy": 0.62 },
      "transition": { "type": "zoom_in", "duration": 0.24 } },
    { "clip": "s08",  "in": 0.2,  "out": 4.0, "label": "rain_ip66",
      "transition": { "type": "dissolve", "duration": 0.28 } }
  ],
  "voiceover": [
    { "file": "assets/audio/vo01.wav", "at": "hook_pain", "offset": 0.15 },
    { "file": "assets/audio/vo08.wav", "at": "rain_ip66", "offset": 0.70 }
  ],
  "sfx": [
    { "file": "music_library/sfx/rain.mp3", "at": "rain_ip66", "offset": -0.30,
      "in": 0.5, "out": 4.8, "target_lufs": -18.5, "fade_in": 0.35, "fade_out": 0.45 }
  ],
  "transition_sfx": { "file": "music_library/sfx/whoosh_soft.mp3", "volume_db": -22 },
  "bgm": {
    "file": "music_library/technology_digital_clouds.mp3",
    "in": 4.0, "target_lufs": -25.5, "fade_in": 0.7, "fade_out": 1.8,
    "vocal_pocket_eq": true, "duck": true
  },
  "overlay_html": "overlay.html",
  "overlay_js": "overlay.js"
}
```
