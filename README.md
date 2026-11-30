# AnchorLive

**Zero-Seam Anchor-Graph AI Live-Avatar Engine & 6-Dimension Template Hub**

[中文文档 (README_ZH.md)](README_ZH.md) · [Contributing Templates](CONTRIBUTING.md)

---

### Why AnchorLive?

Traditional streaming digital-human APIs charge per second even when your livestream is sitting idle (~$20–$25/hr burn) and lock avatars into stiff talking-head loops. **AnchorLive** replaces continuous streaming burn with a **pixel-locked Anchor-Graph State Machine (`F_home ↔ F_listen + T_dock`)**:

- **$0.00 / hr Idle Cost**: Pre-built idle motions, instant greetings, gift celebrations, and CTAs loop smoothly at zero per-second cost. You only pay for bespoke live danmaku replies (~$0.12–$0.26 per reply).
- **Zero-Seam, Zero-Mid-Clip Cuts**: Every clip starts and ends on exact anchor frames (`F_home` or `F_listen`). Incoming danmaku never interrupts mid-gesture—it completes cleanly to `F_home`, docks via `T_dock` (`F_home → F_listen`), preloads the live reply during `T_dock`, and cuts in at `0ms` using `requestVideoFrameCallback`.
- **1-Minute Zero-Key Demo**: Ships with 3 built-in Douyin-live beauty starter hosts (`demo-midnight-linxi`, `demo-beauty-joanne`, `demo-gamer-kiko`) so you can experience the complete anchor-graph player, 6 stage skins, and OBS browser source without spending a cent or entering any API key (plus `anchorlive demo --render-gemini` to upgrade all 3 starters with `Gemini Omni 1.2 Flash + Gemini TTS`).
- **Pluggable 4-Layer Providers + First-Class Fablun API**: Bring your own models (`fal.ai`, `OpenAI`, `Gemini`, `WaveSpeed`, `Kling`, `MiniMax`, `Vidu`, or local **$0 ComfyUI**), OR use **1 key via [Fablun](https://fablun.com)** (`npx -y fablun login` gives **$1.00 free H3 Pro credit**) to access 19+ frontier models plus **1-photo H3 Pro Character/Product Swap**.

```mermaid
flowchart LR
    M["Idle Pool (F_home -> F_home, 4+ non-repeating clips)"] -->|Gift / Hi / CTA regex hit| I["Instant Preset (F_home -> F_home, 0ms)"]
    I --> M
    M -->|Custom Danmaku -> Finish to F_home| D["T_dock (F_home -> F_listen)"]
    D -->|Preload complete -> 0ms exact cut| L["Live Reply (F_listen -> F_home)"]
    L --> M
```

---

### Zero-Key Quickstart

Requirements: **Python 3.10+** and **`ffmpeg` / `ffprobe`**. First-run installs dependencies and prepares the 3 beauty starter packs (~15–30s cold start; instant on subsequent runs).

```bash
git clone https://github.com/Crimson-Pass/AnchorLive.git
cd AnchorLive
./start.sh   # On Windows: start.bat
```

Then open:
- **3-Mode Studio & Template Hub**: `http://127.0.0.1:8780/`
- **Interactive Live Stage (6 Switchable Skins)**: `http://127.0.0.1:8780/stage`
- **OBS Clean Browser Source**: `http://127.0.0.1:8780/obs?skin=obs_clean`

---

### 3 Progressive Modes (Zero-Key -> Bring Your Own Model -> Full Custom)

| Mode | Goal | Setup Required | Experience |
|---|---|---|---|
| **Mode 1 (Recommended) · Pure Preset Demo** | Try the live avatar loop & triggers right away | **$0 · Zero API Keys** | Open `/stage?mode=preset_only`. All 3 beauty hosts stream continuously; click per-host preset reaction buttons or send common danmaku for 0ms instant replies. |
| **Mode 2 · Preset Host + Your Model** | Keep a built-in host, enable free-form live AI chat | **Video + LLM Key** (via in-stage `Connect Model` dialog) | Reuse any built-in host with zero pack rebuilds. Paste your Fablun (`$1.00` free credit ≈ 8 real 480p replies) or BYO Video/LLM key in `/stage` without editing `config.yaml`, then switch to `Live Model` mode. |
| **Mode 3 · Full Custom Studio** | Create bespoke avatars, motions & branding | **Image + Video + LLM Keys** (or `$0` ComfyUI) | Combine 6 dimensions + pick from 188+ motions (including `$0.863` `starter_1usd` 7-clip pack) or swap any photo via Fablun H3 Pro, then output cleanly to `/obs?skin=obs_clean`. |

---

### 6-Dimension Template Matrix, 188+ Motion Library & 16 Curated Presets

Mix and match across 6 orthogonal dimensions plus the 188+ atomic motion library, or pick from **16 ready-to-compile presets** in `templates/presets.yaml`:

| Dimension | Coverage |
|---|---|
| **1. Scenarios (8)** | `companion_night`, `ecommerce_live`, `gaming_vtuber`, `knowledge_host`, `brand_concierge`, `radio_music`, `global_en_stream`, `mascot_ip` |
| **2. Visual Styles (7)** | `cinematic_warm`, `airy_natural`, `commercial_studio`, `anime_25d`, `pixar_3d_toy`, `cyber_neon_y2k`, `plush_mascot` |
| **3. Framing & Ratio (5)** | `vertical_9_16`, `landscape_16_9`, `square_1_1`, `green_screen_9_16`, `green_screen_16_9` |
| **4. Graph Tiers (3)** | `lite_star` (1 anchor, ~5 clips), `standard_dual` (`F_home ↔ F_listen + T_dock`, ~9 clips), `pro_tri_anchor` (3 anchors, ~13 clips) |
| **5. Personas & Voice (16)** | 2 curated CN/EN/bilingual personas per scenario with system prompts, anti-timeout char limits, moderation rules, and TTS presets |
| **6. Stage Skins (6)** | `douyin_mobile`, `tiktok_mobile`, `ecommerce_card`, `landscape_studio`, `corner_widget`, `obs_clean` |

**Atomic Motion Library (188+ Actions)**: 8 categories (`calm_micro`, `daily_life`, `thinking_listen`, `greeting_farewell`, `emotion_gift`, `commerce_props`, `niche_studio`, `mascot_ip`) with **Weighted Natural Pacing (`calm` 65% / `medium` 25% / `rare` 10%) + Cooldowns** and Starter ($0.86 / 7 motions) / Lite (6) / Standard (12) / Ultra (22) bundle picker.

#### Included 16 One-Click Presets

| Preset ID | Scenario | Style | Framing | Tier |
|---|---|---|---|---|
| `midnight-warm-companion` | Midnight Companion | Cinematic Warm | 9:16 | Standard Dual |
| `asmr-sleep-whisper` | Sleep / ASMR | Airy Natural | 9:16 | Standard Dual |
| `beauty-ecommerce-host` | E-Commerce Live | Commercial Studio | 9:16 | Pro Tri-Anchor |
| `3c-gadget-reviewer` | 3C Tech Showcase | Commercial Studio | 16:9 | Standard Dual |
| `anime-gamer-vtuber` | Gaming & VTuber | 2.5D Anime | 16:9 | Pro Tri-Anchor |
| `kawaii-desktop-pet` | Desktop Companion | 2.5D Anime | 1:1 | Standard Dual |
| `english-speaking-coach` | Bilingual English Coach | Airy Natural | 9:16 | Standard Dual |
| `finance-morning-brief` | AI & Tech Briefing | Cinematic Warm | 16:9 | Standard Dual |
| `saas-product-concierge` | 24/7 SaaS Concierge | Commercial Studio | 1:1 | Lite Star |
| `luxury-auto-advisor` | Auto & Real Estate | Commercial Studio | 9:16 | Pro Tri-Anchor |
| `lofi-radio-dj` | Vinyl Lo-Fi Radio | Cinematic Warm | 16:9 | Standard Dual |
| `cyberpunk-dj-host` | Synthwave FM (EN) | Cyber Neon Y2K | 16:9 | Standard Dual |
| `tiktok-en-lifestyle` | TikTok LIVE Creator | Airy Natural | 9:16 | Standard Dual |
| `indie-podcast-cohost` | Indie Maker AMA | Cinematic Warm | 16:9 | Standard Dual |
| `orange-cat-streamer` | Orange Cat Mascot IP | 3D Stylized Toy | 9:16 | Standard Dual |
| `pet-shop-shiba-host` | Plush Shiba Shopkeeper | Cozy Plush | 9:16 | Pro Tri-Anchor |

---

### Provider Matrix (BYO Models or 1-Key Fablun)

| Layer | Supported Providers |
|---|---|
| **Image (Anchors)** | **Fablun** (`flux-3`, `gpt-image-2`, `nano-banana-2.1`, `nano-banana-pro`, `seedream-5.5`, `h3-image`) · `fal` · `openai` · `gemini` · `comfyui` (local $0) |
| **Video (Graph + Live)** | **Fablun** (`h3-pro`, `magi-2`, `seedance-2.5`, `kling-4.0`, `veo-3.1`, `gemini-omni-1.2-flash`) · `fal` · `wavespeed` · `kling` · `minimax` · `vidu` · `gemini` · `comfyui` (Wan 2.2 FLF2V local $0) |
| **LLM (Brain)** | `openai_compat` (OpenAI / DeepSeek / local Ollama / vLLM) · `gemini` |
| **TTS (Voice)** | `edge_tts` (free zero-key default) · `indextts2` · `elevenlabs` · `fish` · `openai` · `gemini_tts` |

#### 3 Built-In Beauty Starter Packs + Fablun `$1.00` Free Credit + Google Colab Wan 2.1

AnchorLive ships with **3 photorealistic beauty starter packs** (`assets/starter_anchors/`):
1. **`demo-midnight-linxi`** (Linxi · Midnight Warm Companion)
2. **`demo-beauty-joanne`** (Joanne · Beauty E-Commerce Host — ideal for H3 Pro `preserve_scene` product swap)
3. **`demo-gamer-kiko`** (Kiko · Cyberpunk Esports Streamer — ideal for H3 Pro `character_swap`)

```bash
# Option A: Fast Cloud Path via Fablun ($1.00 free starter credit — no card required)
npx -y fablun login
# Build a full 7-clip starter_1usd pack at 480p ($0.863 total, leaving $0.137 for a real live reply!):
anchorlive build --preset midnight-warm-companion --pack-size starter_1usd --pack-id my-midnight-host

# OR swap your own character/product onto an existing beauty pack in 1 command:
anchorlive swap --source demo-gamer-kiko --target-pack-id my-avatar --ref ./portrait.png --mode character_swap

# Option B: $0 API Cost via Google Colab Wan 2.1 FLF2V Notebook
# Open colab/AnchorLive_Wan21_FLF2V_Beauty_Builder.ipynb in Google Colab to render full AI video clips free!

# Option C: Upgrade the 3 starter anchors to real dynamic AI video + speech with Gemini Omni 1.2 Flash + Gemini TTS
GEMINI_API_KEY="..." anchorlive demo --render-gemini --generate-only
```

---

### OBS & Danmaku WebSocket Integration

1. Add a **Browser Source** in OBS Studio pointing to `http://127.0.0.1:8780/obs?pack=<your_pack>&skin=obs_clean` (width/height matching your framing, e.g. `768×1344` or `1280×720`).
2. Push live comments/gifts from any external relay (Douyin, Bilibili, YouTube, Twitch) over WebSocket `ws://127.0.0.1:8780/ws/danmaku`:
   ```json
   {"user": "Alex", "text": "Love this setup!", "event": "chat"}
   ```
3. Run boundary pixel seam QA anytime:
   ```bash
   anchorlive qa packs/my-midnight-host
   ```

---

### License

MIT License — see [LICENSE](LICENSE).
