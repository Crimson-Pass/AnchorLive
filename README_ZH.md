# AnchorLive · 零跳变锚点状态图 AI 直播引擎 & 全维度模板库

[English README](README.md) · [贡献新模板指南](CONTRIBUTING.md)

---

### 为什么做 AnchorLive？

传统实时数字人方案在直播间挂机空播时也要**按秒计费**（约 ¥150–¥170/小时），而且主播往往只能端坐原地小幅晃动。**AnchorLive** 采用经过实战打磨的 **双锚点零跳变状态图引擎（`F_home ↔ F_listen + T_dock`）**：

- **挂机零成本（¥0/小时）**：丰富的待机动作池、秒回打招呼、礼物比心、带货引导报价全部提前建包本地复用；仅对自定义弹幕按次实时生成回复视频。
- **全链路 0ms 无缝衔接、绝不中途强切**：任何动作严格起止于像素级对齐的锚点帧（`F_home` / `F_listen`）。观众发弹幕后，当前动作自然落回 `F_home`，经 `T_dock` 平滑前倾凑近镜头，并在播放 `T_dock` 期间后台预加载实时视频，在 `F_listen` 边界 `0ms` 切入开口说话，说完平滑回到 `F_home`。
- **1 分钟免 API Key 开箱体验**：仓库自带 3 位抖音直播风美女示范主播（`demo-midnight-linxi` 林汐、`demo-beauty-joanne` 乔安、`demo-gamer-kiko` 星瞳 Kiko），clone 后一条命令即可在浏览器体验完整状态机、6 套直播间皮肤与 OBS 纯净推流源（支持用 `GEMINI_API_KEY` 一键把 3 位主播升级为 `Gemini Omni 1.2 Flash + Gemini TTS` 真动态有声包）。
- **4 层模型完全开放 + 原生支持 Fablun 一键接入**：可自由接自己手里的 `fal.ai` / `OpenAI` / `Gemini` / `WaveSpeed` / `Kling` / `MiniMax` / `Vidu` 或本地 **0 成本 ComfyUI**；也可以直接用 **[Fablun](https://fablun.com)** 一个 Key 调通 19+ 前沿模型，并支持 **`H3 Pro` 单图无损换角/换品**。

---

### 免 Key 极速启动

前置依赖：**Python 3.10+** 与 **`ffmpeg` / `ffprobe`**（macOS 可用 `brew install ffmpeg`）。首次启动会自动安装依赖并准备 3 位示范主播包（离线冷生成约 15–30 秒，二次启动秒开）。

```bash
git clone https://github.com/Crimson-Pass/AnchorLive.git
cd AnchorLive
./start.sh   # Windows 用户双击或运行 start.bat
```

启动后直接打开：
- **三模式控制台 & 模板工坊**：`http://127.0.0.1:8780/`
- **抖音风交互式直播间舞台**：`http://127.0.0.1:8780/stage`
- **OBS 纯净浏览器推流源**：`http://127.0.0.1:8780/obs?skin=obs_clean`

---

### 3 种渐进玩法（从零配置到全定制）

1. **模式 1（推荐）· 纯预设零模型即玩（`¥0` · 零配置）**
   - 运行 `./start.sh` 后直接打开 `http://127.0.0.1:8780/stage?mode=preset_only`。
   - 3 位预设美女主播（林汐 / 乔安 / 星瞳 Kiko）直接开播循环；点击专属预设互动按钮或发送常见弹幕即可 **0ms 瞬时响应**，全程无需任何 API Key 或外部模型。
2. **模式 2 · 预设形象 + 自接模型自由弹幕（复用预设 · 任意聊天）**
   - 无需花钱重新制作整套动作底包，直接复用内置的 3 位预设美女形象。
   - 在 `/stage` 顶部点击 **「⚙️ 连接模型」**（无需手改 `config.yaml`），填入 **Fablun**（新账号送 **`$1.00` 免费额度**，480p 档约够 **8 轮**真实自由弹幕 AI 回复）或你自己的 `fal` / `Kling` / `MiniMax` / `Vidu` / `WaveSpeed` / `Gemini` / 本地 `ComfyUI` Key + LLM（可选，默认自带免费 `edge-tts`），切到 **「模式 2 · 自由弹幕」** 即可发任意内容实时生成说话回复视频。
3. **模式 3 · 全定制主播与 188 动作库（自定形象 + 动作 + 模型）**
   - 在 `http://127.0.0.1:8780/` 自由搭配 **6 大正交维度 + 188 动作库**（支持 `starter_1usd` 7 动作 `$0.863` 起播档、Lite / Standard / Ultra 或逐条勾选），或用 **Fablun `H3 Pro`** 上传 1 张照片把现成动作图无损换成你自己的主播或商品，构建后一键推流至 OBS（`/obs?skin=obs_clean`）。

---

### 6 大正交维度模板库 & 188+ 动作库（开箱覆盖全直播赛道）

1. **8 大业务场景（Scenarios）**：深夜陪伴情感/ASMR、电商带货（美妆/3C/服饰）、游戏陪玩/二次元 VTuber、知识口播/外语私教、24h 企业 SaaS/汽车房产客服、黑胶/Lo-Fi 点歌电台、海外 TikTok/YouTube 英文直播、零肖像风险萌宠/潮玩 IP。
2. **7 大视觉画风（Styles）**：电影暖灯写实、清透日韩自然光、商业棚拍柔光、2.5D 日系二次元、3D 皮克斯/潮玩、赛博霓虹 Y2K、温暖毛绒绘本风。
3. **5 种画幅与机位（Framings）**：`9:16` 竖屏（预留抖音/TikTok 安全区）、`16:9` 横屏演播室、`1:1` 悬浮桌宠/官网小窗、`9:16` 绿幕抠像、`16:9` 绿幕抠像。
4. **3 档状态图拓扑（Topologies）**：`lite_star`（单锚点省预算）、`standard_dual`（`F_home ↔ F_listen + T_dock` 黄金双锚点）、`pro_tri_anchor`（三锚点带专属 `F_action` 举品/引导位）。
5. **16 套完整人设与防超时台词约束（Personas）**：每个场景配 2 套中/英/双语人设，内置防冷场暖场话题池、黑粉过滤正则、零延迟高频意图规则、以及免费 `Edge-TTS` / `Gemini TTS` / `IndexTTS-2` / `ElevenLabs` / `Fish Audio` 音色预设。
6. **6 套直播间皮肤（Skins）**：抖音竖屏、TikTok 海外、带货悬浮商品卡、横屏演播室、1:1 角落小窗、OBS 零 UI 纯净推流源。

**配套 188+ 原子动作库 & 真人权重冷却调度（Actions）**：覆盖 `calm_micro` 极克制微动（65% 主导权重，压住多动感）、`daily_life` 日常习惯（25%）、`thinking_listen` 思考倾听、`greeting_farewell` 迎宾晚安、`emotion_gift` 分级礼物与微表情（小/中/嘉年华大礼）、`commerce_props` 带货举品/开箱/小黄车、`niche_studio` 游戏/电台/知识动作、`mascot_ip` 萌宠专属动作；支持在 Studio 像点菜单一样自由勾选或一键切换 **Starter ($0.86 / 7 动作) / Lite (6) / Standard (12) / Ultra (22)** 动作包。

---

### 用自己的模型 vs 用 Fablun 一键打通

- **自带任意模型（BYO Keys）**：编辑 `config.yaml` 或直接在 Web Studio 右上角 `Providers` 弹窗里分别配置生图、生视频、LLM（支持 DeepSeek / OpenAI / Gemini / 本地 Ollama）、TTS（默认免费 Edge-TTS）。本地有 GPU 也可直接使用 `templates/comfyui/` 下的 `flux_anchor.json` 和 `wan22_flf2v.json` 跑 **¥0 本地建包**。
- **3 位高清美女示范主播 + Gemini Omni 1.2 Flash 升级 + Google Colab Wan 2.1 + Fablun \$1.00 免费额度**：
  仓库 `assets/starter_anchors/` 内置 3 位高颜值美女主播（`demo-midnight-linxi` 深夜陪伴林汐、`demo-beauty-joanne` 美妆带货乔安、`demo-gamer-kiko` 赛博电竞星瞳 Kiko），并提供三套真实 AI 视频方案：
  1. **Gemini Omni 1.2 Flash + Gemini TTS 一键升级示范包**（有 `GEMINI_API_KEY` 即可运行）：
     ```bash
     GEMINI_API_KEY="..." anchorlive demo --render-gemini --generate-only
     ```
  2. **Google Colab 零 API 费用渲染**：直接用 [colab/AnchorLive_Wan21_FLF2V_Beauty_Builder.ipynb](colab/AnchorLive_Wan21_FLF2V_Beauty_Builder.ipynb) 跑 `Wan2.1-FLF2V` 首尾帧生成；
  3. **Fablun `$1.00` 免费额度 7 动作起播档（`starter_1usd`，仅 `$0.863`）**：
  ```bash
  # 1. 浏览器授权登录并领取 $1.00 H3 Pro 免费额度（无需绑卡）
  npx -y fablun login

  # 2. 一键构建 7 动作起播包（480p $0.025/s × 34.5s = $0.863，还余 $0.137 足够实测 1 条实时弹幕回复！）
  anchorlive build --preset midnight-warm-companion --pack-size starter_1usd --pack-id my-host

  # 3. 或者：只上传 1 张人物/商品图，用 H3 Pro 把整套无缝动作库无损替换成你的形象或商品！
  anchorlive swap --source demo-beauty-joanne --target-pack-id my-product --ref ./my_product.png --mode preserve_scene
  ```

---

### 接缝质检与外部弹幕接入

- **像素级接缝体检**：`anchorlive qa packs/<pack_id>` 自动对每条视频跑 `ffprobe` 校验与首尾帧 `MAD` 误差核算，确保 0 跳变。
- **外部弹幕桥（WebSocket）**：向 `ws://127.0.0.1:8780/ws/danmaku` 推送 `{"user": "观众", "text": "晚上好", "event": "chat"}` 即可联动抖音/B站/YouTube/Twitch 弹幕采集器。

---

### 开源协议

本项目基于 **MIT License** 开源，欢迎自由商用、二次开发与提交新模板 PR。
