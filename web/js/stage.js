import { AnchorGraphPlayer } from "/static/js/anchor_player.js";

const el = (id) => document.getElementById(id);
const params = new URLSearchParams(window.location.search);
const isObsMode = window.location.pathname === "/obs" || params.get("skin") === "obs_clean";

const stageState = {
  activeMode: params.get("mode") === "live_model" ? "live_model" : "preset_only",
  providerStatus: null,
  currentManifest: null,
  selectingPackId: "",
};

const player = new AnchorGraphPlayer({
  videoA: el("vidA"),
  videoB: el("vidB"),
  onTelemetry: (t) => {
    el("hudAnchor").textContent = t.anchor;
    el("hudNode").textContent = t.node;
    el("hudKind").textContent = t.kind;
    el("hudTier").textContent = t.tier || "calm";
    el("hudCooldowns").textContent = String(t.cooldownActiveCount || 0);
    el("hudPending").textContent = t.pendingAction;
    el("hudDock").textContent = String(t.inDock);
    el("hudCut").textContent = `${t.lastCutMs} ms`;
    el("stageTag").textContent = t.inDock
      ? "T_dock → F_listen"
      : t.busySpeaking
      ? `Speaking (${t.kind})`
      : t.waitingBackend
      ? "Thinking (waiting LLM/Video)..."
      : `Idle · ${t.anchor}`;
  },
  onSubtitle: (txt) => {
    const box = el("subtitleBox");
    if (txt) {
      box.textContent = txt;
      box.classList.add("visible");
    } else {
      box.textContent = "";
      box.classList.remove("visible");
    }
  },
});

function emitHearts(count = 1) {
  if (isObsMode) return;
  const layer = el("heartsLayer");
  if (!layer) return;
  const colors = ["#fe2c55", "#fb7185", "#f472b6", "#fbbf24", "#c084fc"];
  for (let i = 0; i < count; i++) {
    const span = document.createElement("span");
    span.className = "floating-heart";
    span.textContent = "❤";
    span.style.color = colors[Math.floor(Math.random() * colors.length)];
    span.style.right = `${4 + Math.floor(Math.random() * 28)}px`;
    span.style.setProperty("--drift", `${Math.floor(Math.random() * 26) - 18}px`);
    span.style.animationDelay = `${i * 110}ms`;
    layer.appendChild(span);
    setTimeout(() => span.remove(), 2300);
  }
}

function appendChat(user, text, isHost = false, tagText = "") {
  const feed = el("chatFeed");
  const div = document.createElement("div");
  div.className = `chat-bubble ${isHost ? "host" : ""}`;
  const badge = document.createElement("span");
  if (isHost) {
    badge.className = "lvl-badge vip";
    badge.textContent = "主播";
  } else {
    const lv = 16 + ((user.length * 7 + text.length * 3) % 23);
    badge.className = lv >= 32 ? "lvl-badge vip" : "lvl-badge";
    badge.textContent = `Lv.${lv}`;
  }
  const strong = document.createElement("strong");
  strong.textContent = user;
  const span = document.createElement("span");
  span.textContent = text;
  div.append(badge, strong);
  if (tagText) {
    const tag = document.createElement("span");
    tag.className = "fallback-tag";
    tag.textContent = tagText;
    div.appendChild(tag);
  }
  div.appendChild(span);
  feed.appendChild(div);
  while (feed.children.length > 8) {
    feed.removeChild(feed.firstChild);
  }
  feed.scrollTop = feed.scrollHeight;
}

function applySkin(skinId) {
  document.body.className = `skin-${skinId}`;
  if (isObsMode || skinId === "obs_clean") {
    document.body.classList.add("is-obs");
  }
  el("skinSelect").value = skinId;
}

const PRESET_CLIP_META = {
  instant_hello: { icon: "👋", label: "晚上好 (0ms)", sample: "哈喽晚上好呀！" },
  instant_gift: { icon: "🎁", label: "送玫瑰比心 (0ms)", sample: "送你一朵小玫瑰！" },
  instant_goodnight: { icon: "🌙", label: "温柔道晚安 (0ms)", sample: "早点休息晚安啦" },
  instant_cta: { icon: "🛒", label: "问1号链接 (0ms)", sample: "一号链接精华多少钱？" },
  instant_hype_gg: { icon: "🔥", label: "夸技术好6 (0ms)", sample: "这波操作太强了 GG！" },
};

function renderQuickTriggers(manifest) {
  const wrap = el("quickTriggers");
  if (!wrap) return;
  wrap.innerHTML = "";
  const clips = manifest?.instant_clips || [];
  const seenIntents = new Set();
  for (const clip of clips) {
    const intentKey = clip.intent || clip.id;
    if (seenIntents.has(intentKey)) continue;
    seenIntents.add(intentKey);
    const baseKey = clip.id.replace(/_\d+$/, "");
    const meta = PRESET_CLIP_META[clip.id] || PRESET_CLIP_META[baseKey] || {};
    const icon = meta.icon || (clip.event === "gift" ? "🎁" : clip.event === "cta" ? "🛒" : "💬");
    const label = meta.label || `${clip.label_zh || clip.intent || clip.id} (0ms)`;
    const sample = meta.sample || clip.text || clip.label_zh || "哈喽！";
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "qbtn";
    btn.textContent = `${icon} ${label}`;
    btn.addEventListener("click", () =>
      sendDanmaku({
        user: el("chatUser").value || "Viewer",
        text: sample,
        event: clip.event || "chat",
        mode: "preset_only",
        clipId: clip.id,
      })
    );
    wrap.appendChild(btn);
  }
}

function updateModeUi(customHint = "") {
  const btnPreset = el("modeSwitchPreset");
  const btnLive = el("modeSwitchLive");
  const banner = el("modeBanner");
  const bannerText = el("modeBannerText");
  const bannerAction = el("btnBannerConnect");
  const ready2 = Boolean(stageState.providerStatus?.ready_for_mode2);

  if (btnPreset) btnPreset.classList.toggle("active", stageState.activeMode === "preset_only");
  if (btnLive) btnLive.classList.toggle("active", stageState.activeMode === "live_model");
  if (!banner || !bannerText) return;

  if (customHint) {
    banner.classList.toggle("is-warn", stageState.activeMode === "live_model" && !ready2);
    bannerText.textContent = customHint;
    if (bannerAction) bannerAction.hidden = ready2;
    return;
  }

  if (stageState.activeMode === "preset_only") {
    banner.classList.remove("is-warn");
    bannerText.innerHTML =
      "当前为 <strong>模式 1（纯预设零模型体验）</strong>：点下方预设按钮或发弹幕即可 0ms 瞬时互动。";
    if (bannerAction) {
      bannerAction.hidden = false;
      bannerAction.textContent = ready2 ? "已连模型 · 切到模式 2 →" : "连接模型解锁模式 2 →";
    }
  } else if (ready2) {
    banner.classList.remove("is-warn");
    const v = stageState.providerStatus?.video || {};
    bannerText.innerHTML = `当前为 <strong>模式 2（自由弹幕实时 AI 生成）</strong>：正在使用 <code>${v.provider}/${v.model}</code>，发送任意内容主播实时生成视频回复。`;
    if (bannerAction) bannerAction.hidden = true;
  } else {
    banner.classList.add("is-warn");
    bannerText.innerHTML =
      "当前处于 <strong>模式 2 试运行（未填视频模型 Key）</strong>：暂用预设倾听动画演示流程；连接 Fablun ($1 免费额度) 或自备视频 Key 即刻解锁真生成！";
    if (bannerAction) {
      bannerAction.hidden = false;
      bannerAction.textContent = "立即填入视频 Key →";
    }
  }
}

const VIDEO_DEFAULTS = {
  fablun: { model: "h3-pro", base: "https://fablun.com" },
  fal: { model: "fal-ai/wan-flf2v", base: "" },
  wavespeed: { model: "wan-2.1/i2v-480p", base: "" },
  kling: { model: "kling-v2-master", base: "" },
  minimax: { model: "video-01", base: "" },
  vidu: { model: "vidu-2.0", base: "" },
  gemini: { model: "gemini-omni-1.2-flash", base: "" },
  comfyui: { model: "wan22_flf2v", base: "http://127.0.0.1:8188" },
};

const LLM_DEFAULTS = {
  openai_compat: { base: "https://api.deepseek.com/v1", model: "deepseek-chat" },
  gemini: { base: "https://generativelanguage.googleapis.com/v1beta", model: "gemini-2.5-flash" },
};

const TTS_DEFAULTS = {
  edge_tts: "zh-CN-XiaoxiaoNeural",
  gemini_tts: "Aoede",
  openai: "alloy",
  elevenlabs: "Rachel",
  fish: "default",
  indextts2: "clone-ref",
};

function syncStageModalFieldVisibility() {
  const vp = el("stVidProvider")?.value;
  const lp = el("stLlmProvider")?.value;
  const tp = el("stTtsProvider")?.value;
  if (el("stVidBaseWrap")) el("stVidBaseWrap").hidden = vp !== "comfyui";
  if (el("stTtsKeyWrap")) el("stTtsKeyWrap").hidden = tp === "edge_tts";
  if (el("stLlmBase")) el("stLlmBase").disabled = lp === "gemini";
}

async function refreshStageProviders(autoSelectMode = false) {
  try {
    const st = await fetch("/api/providers/status").then((r) => r.json());
    stageState.providerStatus = st;
    const btn = el("btnStageProviders");
    if (btn) {
      if (st.ready_for_mode2) {
        btn.textContent = `⚙️ 已连接: ${st.video.provider}/${st.video.model}`;
        btn.classList.add("connected");
      } else {
        btn.textContent = "⚙️ 连接模型 (未连接)";
        btn.classList.remove("connected");
      }
    }
    if (el("stFablunTip")) {
      el("stFablunTip").textContent = st.fablun?.configured
        ? `Fablun 已检测到 Key (${st.fablun.key_preview})`
        : "未登录 Fablun（可跑 npx -y fablun login 领 $1）";
    }
    if (el("stVidProvider")) {
      el("stVidProvider").value = st.video.provider;
      el("stVidModel").value = st.video.model;
      el("stVidRes").value = st.video.resolution || "480p";
      if (el("stVidBase")) el("stVidBase").value = st.video.base_url || "http://127.0.0.1:8188";
      el("stLlmProvider").value = st.llm.provider;
      el("stLlmBase").value = st.llm.base_url;
      el("stLlmModel").value = st.llm.model;
      el("stTtsProvider").value = st.tts.provider;
      el("stTtsVoice").value = st.tts.voice;
      syncStageModalFieldVisibility();
    }
    if (autoSelectMode && !params.get("mode") && st.ready_for_mode2) {
      stageState.activeMode = "live_model";
    }
    updateModeUi();
  } catch (_) {}
}

async function testStageProviderConfig() {
  const log = el("stProviderTestLog");
  if (!log) return;
  log.hidden = false;
  log.textContent = "正在检测配置与连通性（0 消费）...";
  try {
    const res = await fetch("/api/providers/test", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        video_provider: el("stVidProvider").value,
        video_model: el("stVidModel").value.trim(),
        video_base_url: el("stVidBase")?.value.trim() || undefined,
        video_api_key: el("stVidKey").value,
        llm_provider: el("stLlmProvider").value,
        llm_base_url: el("stLlmBase").value.trim(),
        llm_model: el("stLlmModel").value.trim(),
        llm_api_key: el("stLlmKey").value,
        tts_provider: el("stTtsProvider").value,
        tts_voice: el("stTtsVoice").value.trim(),
        tts_api_key: el("stTtsKey")?.value || undefined,
      }),
    });
    const data = await res.json();
    log.innerHTML = (data.checks || [])
      .map((c) => `<div>${c.ok ? "✅" : "⚠️"} <strong>[${c.layer}]</strong> ${c.message}</div>`)
      .join("");
  } catch (err) {
    log.textContent = `测试失败: ${err.message}`;
  }
}

async function saveStageProviderConfig() {
  const vp = el("stVidProvider").value;
  const res = await fetch("/api/config", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      video_provider: vp,
      video_model: el("stVidModel").value.trim() || VIDEO_DEFAULTS[vp]?.model || "h3-pro",
      video_base_url: vp === "comfyui" ? el("stVidBase")?.value.trim() || "http://127.0.0.1:8188" : VIDEO_DEFAULTS[vp]?.base || undefined,
      video_resolution: el("stVidRes").value,
      video_api_key: el("stVidKey").value,
      llm_provider: el("stLlmProvider").value,
      llm_base_url: el("stLlmBase").value.trim(),
      llm_model: el("stLlmModel").value.trim(),
      llm_api_key: el("stLlmKey").value,
      tts_provider: el("stTtsProvider").value,
      tts_voice: el("stTtsVoice").value.trim(),
      tts_api_key: el("stTtsKey")?.value || undefined,
    }),
  });
  if (!res.ok) return;
  el("stageProviderModal").close();
  await refreshStageProviders(false);
  if (stageState.providerStatus?.ready_for_mode2) {
    stageState.activeMode = "live_model";
    updateModeUi();
  }
}

function applyPackManifest(manifest) {
  if (!manifest) return;
  const prevPackId = stageState.currentManifest?.pack_id || "";
  stageState.currentManifest = manifest;

  if (prevPackId && prevPackId !== manifest.pack_id) {
    const feed = el("chatFeed");
    if (feed) feed.innerHTML = "";
    const sub = el("subtitleBox");
    if (sub) {
      sub.textContent = "";
      sub.classList.remove("visible");
    }
  }

  el("hostTitle").textContent = manifest.title;
  const avatar = el("hostAvatar");
  if (avatar) {
    avatar.src = `/packs/${encodeURIComponent(manifest.pack_id)}/anchors/F_home.png`;
    avatar.onerror = () => { avatar.style.visibility = "hidden"; };
    avatar.onload = () => { avatar.style.visibility = "visible"; };
  }
  el("packSelect").value = manifest.pack_id;
  if (!params.get("skin") && !isObsMode) {
    applySkin(manifest.skin_id || "douyin_mobile");
  }
  renderQuickTriggers(manifest);
  player.loadManifest(manifest);
}

async function selectPack(packId) {
  if (!packId || stageState.selectingPackId === packId) return;
  stageState.selectingPackId = packId;
  try {
    const res = await fetch("/api/live/select", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pack_id: packId }),
    });
    if (!res.ok) return;
    const data = await res.json();
    applyPackManifest(data.manifest);
  } finally {
    if (stageState.selectingPackId === packId) {
      stageState.selectingPackId = "";
    }
  }
}

async function sendDanmaku({ user = "Viewer", text = "", event = "chat", forceLive = false, mode = null, clipId = "" }) {
  player.unlockAudio();
  if (text) appendChat(user, text, false);
  emitHearts(event === "gift" ? 6 : 2);
  const res = await fetch("/api/live/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      user,
      text,
      event,
      force_live: forceLive,
      mode: mode || stageState.activeMode,
      clip_id: clipId || "",
    }),
  });
  if (!res.ok) return;
  const payload = await res.json();
  if (payload.upgrade_hint) {
    updateModeUi(payload.upgrade_hint);
  }
  handleRuntimeEvent(payload);
}

function handleRuntimeEvent(ev) {
  if (ev.type === "live_thinking") {
    player.setWaitingBackend(true);
    return;
  }
  if (ev.type === "instant_action") {
    if (ev.reply_text) {
      appendChat("Host", ev.reply_text, true, ev.mode === "preset_fallback" ? "预设兜底" : "");
    }
    player.enqueueInstantAction(ev);
    return;
  }
  if (ev.type === "live_reply") {
    if (ev.reply_text) appendChat("Host", ev.reply_text, true);
    player.enqueueLiveReply(ev);
    return;
  }
  if (ev.type === "moderation_blocked") {
    appendChat("Host", ev.reply_text, true);
  }
}

function connectWebSocket() {
  const proto = window.location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${window.location.host}/ws/studio`);
  ws.onmessage = async (msg) => {
    try {
      const ev = JSON.parse(msg.data);
      if (ev.type === "pack_selected" && ev.pack_id) {
        if (ev.pack_id === stageState.currentManifest?.pack_id) return;
        const res = await fetch(`/api/packs/${encodeURIComponent(ev.pack_id)}/manifest`);
        if (res.ok) {
          applyPackManifest(await res.json());
        }
      } else if (ev.type === "live_thinking") {
        handleRuntimeEvent(ev);
      }
    } catch (_) {}
  };
}

async function bootstrap() {
  const [packsData, dimsData, stateData] = await Promise.all([
    fetch("/api/packs").then((r) => r.json()),
    fetch("/api/templates/dimensions").then((r) => r.json()),
    fetch("/api/live/state").then((r) => r.json()),
  ]);

  const packSel = el("packSelect");
  for (const p of packsData.packs || []) {
    const o = document.createElement("option");
    o.value = p.pack_id;
    o.textContent = p.title;
    packSel.appendChild(o);
  }
  const skinSel = el("skinSelect");
  for (const s of dimsData.skins || []) {
    const o = document.createElement("option");
    o.value = s.id;
    o.textContent = s.name_zh;
    skinSel.appendChild(o);
  }

  const reqPack = params.get("pack") || stateData.active_pack_id;
  if (reqPack) {
    await selectPack(reqPack);
  }
  const reqSkin = params.get("skin") || (isObsMode ? "obs_clean" : stateData.manifest?.skin_id || "douyin_mobile");
  applySkin(reqSkin);
  await refreshStageProviders(true);

  packSel.addEventListener("change", () => selectPack(packSel.value));
  skinSel.addEventListener("change", () => applySkin(skinSel.value));
  el("modeSwitchPreset")?.addEventListener("click", () => {
    stageState.activeMode = "preset_only";
    updateModeUi();
  });
  el("modeSwitchLive")?.addEventListener("click", () => {
    stageState.activeMode = "live_model";
    updateModeUi();
  });
  el("btnStageProviders")?.addEventListener("click", async () => {
    await refreshStageProviders(false);
    el("stageProviderModal").showModal();
  });
  el("btnBannerConnect")?.addEventListener("click", async () => {
    if (stageState.providerStatus?.ready_for_mode2) {
      stageState.activeMode = "live_model";
      updateModeUi();
    } else {
      await refreshStageProviders(false);
      el("stageProviderModal").showModal();
    }
  });
  el("stVidProvider")?.addEventListener("change", () => {
    const def = VIDEO_DEFAULTS[el("stVidProvider").value];
    if (def) {
      el("stVidModel").value = def.model;
      if (el("stVidBase") && def.base) el("stVidBase").value = def.base;
    }
    syncStageModalFieldVisibility();
  });
  el("stLlmProvider")?.addEventListener("change", () => {
    const def = LLM_DEFAULTS[el("stLlmProvider").value];
    if (def) {
      el("stLlmBase").value = def.base;
      el("stLlmModel").value = def.model;
    }
    syncStageModalFieldVisibility();
  });
  el("stTtsProvider")?.addEventListener("change", () => {
    const v = TTS_DEFAULTS[el("stTtsProvider").value];
    if (v) el("stTtsVoice").value = v;
    syncStageModalFieldVisibility();
  });
  el("btnTestStageProviders")?.addEventListener("click", testStageProviderConfig);
  el("btnSaveStageProviders")?.addEventListener("click", saveStageProviderConfig);
  el("btnUnlockAudio").addEventListener("click", () => {
    player.unlockAudio();
    el("btnUnlockAudio").textContent = "🔊 Audio Ready";
  });
  el("btnToggleHud").addEventListener("click", () => {
    const hud = el("telemetryHud");
    hud.classList.toggle("hidden");
    el("btnToggleHud").textContent = hud.classList.contains("hidden") ? "HUD: OFF" : "HUD: ON";
  });
  el("btnCopyObs").addEventListener("click", async () => {
    const obsUrl = `${window.location.origin}/obs?pack=${encodeURIComponent(packSel.value)}&skin=obs_clean`;
    await navigator.clipboard.writeText(obsUrl);
    el("btnCopyObs").textContent = "Copied OBS URL ✓";
    setTimeout(() => (el("btnCopyObs").textContent = "Copy OBS URL"), 1800);
  });

  el("btnTriggerCta").addEventListener("click", () =>
    sendDanmaku({ user: "Shopper", text: "一号链接多少钱？", event: "cta", mode: "preset_only" })
  );
  el("btnForceLive").addEventListener("click", () =>
    sendDanmaku({
      user: el("chatUser").value || "Viewer",
      text: el("chatInput").value.trim() || "今晚好累呀，陪我聊两句嘛～",
      event: "chat",
      forceLive: true,
      mode: "live_model",
    })
  );
  el("chatForm").addEventListener("submit", (e) => {
    e.preventDefault();
    const txt = el("chatInput").value.trim();
    if (!txt) return;
    el("chatInput").value = "";
    sendDanmaku({ user: el("chatUser").value || "Viewer", text: txt, event: "chat" });
  });

  el("btnQuickSay")?.addEventListener("click", () => el("chatInput")?.focus());
  el("btnQuickRose")?.addEventListener("click", () =>
    sendDanmaku({ user: el("chatUser").value || "Viewer", text: "送你一朵小玫瑰！", event: "gift" })
  );
  el("btnQuickGift")?.addEventListener("click", () =>
    sendDanmaku({ user: el("chatUser").value || "Viewer", text: "送出嘉年华 x1！", event: "gift" })
  );
  el("btnQuickHeart")?.addEventListener("click", () => emitHearts(5));

  if (!isObsMode) {
    setInterval(() => emitHearts(1), 3200);
  }

  connectWebSocket();
}

bootstrap();
