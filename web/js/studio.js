const state = {
  dimensions: null,
  presets: [],
  actions: [],
  packs: [],
  providerStatus: null,
  selectedPresetId: "midnight-warm-companion",
  selectedActionIds: [],
  actionPackSize: "starter_1usd",
  compiledBlueprint: null,
};

const el = (id) => document.getElementById(id);

async function api(url, opts = {}) {
  const res = await fetch(url, opts);
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || res.statusText);
  }
  return res.json();
}

function initTabs() {
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      el(`tab-${btn.dataset.tab}`).classList.add("active");
    });
  });
}

function fillSelect(selectEl, items, labelFn, includeAll = false, allLabel = "All") {
  selectEl.innerHTML = "";
  if (includeAll) {
    const o = document.createElement("option");
    o.value = "";
    o.textContent = allLabel;
    selectEl.appendChild(o);
  }
  for (const item of items) {
    const o = document.createElement("option");
    o.value = item.id;
    o.textContent = labelFn(item);
    selectEl.appendChild(o);
  }
}

function renderPresets() {
  const sc = el("filterScenario").value;
  const st = el("filterStyle").value;
  const fr = el("filterFraming").value;
  const q = el("filterSearch").value.trim().toLowerCase();

  const filtered = state.presets.filter((p) => {
    if (sc && p.scenario !== sc) return false;
    if (st && p.style !== st) return false;
    if (fr && p.framing !== fr) return false;
    if (q) {
      const hay = `${p.id} ${p.name_zh} ${p.name_en} ${p.description_zh} ${(p.tags || []).join(" ")}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const grid = el("presetGrid");
  grid.innerHTML = "";
  for (const p of filtered) {
    const card = document.createElement("div");
    card.className = `preset-card ${state.selectedPresetId === p.id ? "selected" : ""}`;
    card.innerHTML = `
      <div class="preset-top">
        <span class="preset-title">${p.name_zh}</span>
        ${p.badge ? `<span class="badge">${p.badge}</span>` : ""}
      </div>
      <div class="preset-sub">${p.name_en} · ${p.description_zh}</div>
      <div class="tag-row">
        <span class="tag">${p.scenario}</span>
        <span class="tag">${p.style}</span>
        <span class="tag">${p.topology}</span>
      </div>
    `;
    card.addEventListener("click", () => selectPreset(p.id));
    grid.appendChild(card);
  }
}

async function selectPreset(presetId) {
  state.selectedPresetId = presetId;
  renderPresets();
  const payload = { preset_id: presetId };
  if (state.selectedActionIds.length > 0) {
    payload.action_ids = state.selectedActionIds;
  } else if (state.actionPackSize) {
    payload.action_pack_size = state.actionPackSize;
  }
  const bp = await api("/api/templates/compile", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  renderBlueprint(bp);
  renderActions();
}

async function compileCustom() {
  const payload = {
    scenario_id: el("dimScenario").value,
    style_id: el("dimStyle").value,
    framing_id: el("dimFraming").value,
    topology_id: el("dimTopology").value,
    persona_id: el("dimPersona").value,
    skin_id: el("dimSkin").value,
    subject_prompt: el("customSubject").value.trim() || null,
    pack_id: el("customPackId").value.trim() || null,
  };
  if (state.selectedActionIds.length > 0) {
    payload.action_ids = state.selectedActionIds;
  } else if (state.actionPackSize) {
    payload.action_pack_size = state.actionPackSize;
  }
  const bp = await api("/api/templates/compile", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  state.selectedPresetId = null;
  renderPresets();
  renderBlueprint(bp);
  renderActions();
}

async function recompileActive() {
  if (state.selectedPresetId) {
    await selectPreset(state.selectedPresetId);
  } else {
    await compileCustom();
  }
}

function getActiveBlueprintActionIds() {
  const knownIds = new Set((state.actions || []).map((a) => a.id));
  return (state.compiledBlueprint?.clips || [])
    .map((c) => c.id)
    .filter((id) => knownIds.has(id));
}

function renderActions() {
  const cat = el("actionFilterCat").value;
  const tier = el("actionFilterTier").value;
  const kind = el("actionFilterKind").value;
  const q = el("actionFilterSearch").value.trim().toLowerCase();
  const compatOnly = el("actionCompatOnly").checked;
  const curScenario = state.compiledBlueprint?.scenario?.id || el("dimScenario").value;

  const filtered = state.actions.filter((a) => {
    if (cat && a.category !== cat) return false;
    if (tier && a.tier !== tier) return false;
    if (kind && a.kind !== kind) return false;
    if (compatOnly && curScenario && !a.compatible_scenarios.includes("*") && !a.compatible_scenarios.includes(curScenario)) {
      return false;
    }
    if (q) {
      const hay = `${a.id} ${a.name_zh} ${a.name_en} ${a.category} ${(a.tags || []).join(" ")}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const grid = el("actionGrid");
  grid.innerHTML = "";
  const effectiveIds = state.selectedActionIds.length > 0 ? state.selectedActionIds : getActiveBlueprintActionIds();
  const checkedSet = new Set(effectiveIds);
  for (const a of filtered) {
    const isChecked = checkedSet.has(a.id);
    const card = document.createElement("label");
    card.className = `action-card ${isChecked ? "checked" : ""}`;
    card.innerHTML = `
      <div class="action-head">
        <span>${a.name_zh}</span>
        <input type="checkbox" ${isChecked ? "checked" : ""} />
      </div>
      <div style="font-size:0.76rem;color:var(--muted)">${a.name_en}</div>
      <div class="action-meta">
        <span class="tier-pill tier-${a.tier}">${a.tier}</span>
        <span>${a.kind}</span>
        <span>w=${a.weight}</span>
        <span>cd=${a.cooldown_sec}s</span>
        <code>${a.start_anchor}→${a.end_anchor}</code>
      </div>
    `;
    card.querySelector("input").addEventListener("change", async (e) => {
      if (state.selectedActionIds.length === 0) {
        state.selectedActionIds = getActiveBlueprintActionIds();
      }
      state.actionPackSize = null;
      document.querySelectorAll(".size-btn").forEach((b) => b.classList.remove("active"));
      if (e.target.checked) {
        if (!state.selectedActionIds.includes(a.id)) state.selectedActionIds.push(a.id);
      } else {
        state.selectedActionIds = state.selectedActionIds.filter((id) => id !== a.id);
      }
      updateSelectedActionBadge();
      await recompileActive();
    });
    grid.appendChild(card);
  }
}

function updateSelectedActionBadge() {
  const badge = el("selectedActionCount");
  if (state.selectedActionIds.length > 0) {
    badge.textContent = `Custom Pick: ${state.selectedActionIds.length} motions`;
  } else if (state.actionPackSize) {
    badge.textContent = `Bundle Mode: ${state.actionPackSize.toUpperCase()}`;
  } else {
    badge.textContent = "Using scenario default";
  }
}

function renderBlueprint(bp) {
  state.compiledBlueprint = bp;
  el("bpTitle").textContent = `${bp.persona.name_zh} · ${bp.pack_id}`;
  el("bpRatio").textContent = `${bp.framing.ratio} · ${bp.framing.width}x${bp.framing.height}`;

  const anchorsHtml = bp.anchors
    .map((a) => `<span class="anchor-pill">${a.id} (${a.label_zh})</span>`)
    .join("");
  const ratio = bp.framing?.ratio || "9:16";
  const skinLayout = bp.skin?.layout_mode || "phone_vertical";
  let compatWarn = "";
  if (
    (ratio === "16:9" && skinLayout === "phone_vertical") ||
    (ratio === "9:16" && (skinLayout === "landscape" || skinLayout === "widget_square")) ||
    (ratio === "1:1" && (skinLayout === "phone_vertical" || skinLayout === "landscape"))
  ) {
    compatWarn = `<div style="margin-top:6px;color:var(--warm);font-size:0.75rem">⚠️ 提示：当前画幅（${ratio}）与皮肤（${bp.skin.name_zh}）比例不一致，建议在 6 维度里选择匹配皮肤或 OBS 纯净源。</div>`;
  }
  el("graphDiagram").innerHTML = `
    <div class="anchor-pills">${anchorsHtml}</div>
    <div style="color:var(--muted)">
      State Loop: <code>${bp.anchors.map((a) => a.id).join(" ↔ ")}</code> ·
      ${bp.clips.length} clips (${bp.cost_estimate.total_video_sec}s total) ·
      Idle Burn: <strong>$0.00 / hr</strong>
    </div>
    ${compatWarn}
  `;

  el("costBox").innerHTML = bp.cost_estimate.estimates
    .map(
      (e) => `
      <div class="cost-row">
        <span>${e.provider_label}</span>
        <strong>~$${e.total_build_usd.toFixed(2)} build · $${e.per_live_reply_usd.toFixed(2)}/reply</strong>
      </div>`
    )
    .join("");

  el("clipList").innerHTML = bp.clips
    .map(
      (c) => `
      <div class="clip-item">
        <span><span class="tier-pill tier-${c.tier || 'calm'}">${c.tier || 'calm'}</span> <strong>[${c.kind}]</strong> ${c.label_zh} <code>${c.start_anchor}→${c.end_anchor}</code></span>
        <span style="color:var(--muted)">w=${c.weight || 25} · ${c.duration_sec}s</span>
      </div>`
    )
    .join("");
}

async function buildCurrentPack() {
  const bp = state.compiledBlueprint;
  if (!bp) return;
  const dryRun = el("chkDryRun").checked;
  const log = el("buildLog");
  log.textContent = dryRun
    ? `Running dry-run compilation for ${bp.pack_id}...`
    : `Building pack ${bp.pack_id} via configured providers (this may take a few minutes)...`;
  try {
    const res = await api("/api/packs/build", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        preset_id: bp.preset_id,
        scenario_id: bp.scenario.id,
        style_id: bp.style.id,
        framing_id: bp.framing.id,
        topology_id: bp.topology.id,
        persona_id: bp.persona.id,
        skin_id: bp.skin.id,
        subject_prompt: bp.subject_prompt,
        pack_id: bp.pack_id,
        action_ids: state.selectedActionIds.length > 0 ? state.selectedActionIds : null,
        action_pack_size: state.selectedActionIds.length === 0 ? state.actionPackSize : null,
        dry_run: dryRun,
      }),
    });
    log.textContent = JSON.stringify(res, null, 2);
    await loadPacks();
  } catch (err) {
    log.textContent = `Error: ${err.message}`;
  }
}

async function loadPacks() {
  const data = await api("/api/packs");
  state.packs = data.packs || [];
  const list = el("packList");
  list.innerHTML = "";
  const showcase = el("starterShowcase");
  if (showcase) showcase.innerHTML = "";
  const swapSel = el("swapSourcePack");
  swapSel.innerHTML = "";

  const starterNotes = {
    "demo-midnight-linxi": "深夜暖灯治愈美女 · F_home ↔ F_listen 零跳变陪伴演示 · 可直接做 Fablun $1.00 额度 7 动作起播",
    "demo-beauty-joanne": "清透美妆带货美女 · 含磨砂精华瓶手势 · 支持 H3 Pro preserve_scene 一键换手中商品",
    "demo-gamer-kiko": "赛博霓虹电竞美女 · 猫耳耳机/欢呼互动 · 支持 H3 Pro character_swap 单图换角",
  };

  for (const p of state.packs) {
    const opt = document.createElement("option");
    opt.value = p.pack_id;
    opt.textContent = `${p.pack_id} (${p.title})`;
    swapSel.appendChild(opt);

    if (showcase && starterNotes[p.pack_id]) {
      const isJoanne = p.pack_id === "demo-beauty-joanne";
      const swapBtnLabel = isJoanne ? "换手中商品 ($0.86)" : "换脸 ($0.86)";
      const sc = document.createElement("div");
      sc.className = "starter-card";
      sc.innerHTML = `
        <img class="starter-thumb" src="${p.thumb_url}" alt="${p.title}" />
        <div class="starter-body">
          <h4>${p.title}</h4>
          <p>${starterNotes[p.pack_id]}</p>
          <div class="starter-btns">
            <a class="btn btn-primary" href="/stage?pack=${encodeURIComponent(p.pack_id)}&mode=preset_only">模式 1 · 直接玩</a>
            <a class="btn btn-ghost" href="/stage?pack=${encodeURIComponent(p.pack_id)}&mode=live_model">模式 2 · 自由弹幕</a>
            <button class="btn btn-ghost" data-swap-pack="${p.pack_id}">${swapBtnLabel}</button>
          </div>
        </div>
      `;
      sc.querySelector("[data-swap-pack]").addEventListener("click", () => {
        openSwapModal({
          packId: p.pack_id,
          targetPackId: `${p.pack_id}-custom`,
          mode: isJoanne ? "preserve_scene" : "character_swap",
          targetObject: isJoanne ? "serum bottle" : "",
        });
      });
      showcase.appendChild(sc);
    }

    const card = document.createElement("div");
    card.className = "pack-card";
    card.innerHTML = `
      <div style="display:flex;align-items:center;gap:12px">
        ${p.thumb_url ? `<img src="${p.thumb_url}" alt="${p.pack_id}" style="width:44px;height:78px;border-radius:8px;object-fit:cover;border:1px solid var(--border)" />` : ""}
        <div>
          <div style="font-weight:700">${p.title} <code>${p.pack_id}</code></div>
          <div style="font-size:0.8rem;color:var(--muted)">
            ${p.ratio} (${p.width}x${p.height}) · ${p.idle_count} idles · ${p.instant_count} instants ·
            QA: ${p.qa_passed ? `PASS (max MAD ${p.qa_max_mad})` : "Pending"}
          </div>
        </div>
      </div>
      <div style="display:flex;gap:8px">
        <a class="btn btn-primary" href="/stage?pack=${encodeURIComponent(p.pack_id)}">Open in Stage</a>
        <button class="btn btn-ghost" data-qa="${p.pack_id}">Run QA</button>
      </div>
    `;
    card.querySelector("[data-qa]").addEventListener("click", async () => {
      const rep = await api(`/api/packs/${encodeURIComponent(p.pack_id)}/qa`, { method: "POST" });
      el("buildLog").textContent = JSON.stringify(rep, null, 2);
      await loadPacks();
    });
    list.appendChild(card);
  }
}

const STUDIO_IMAGE_DEFAULTS = {
  fablun: "flux-3",
  fal: "fal-ai/flux-pro/v1.1",
  openai: "gpt-image-1",
  gemini: "gemini-2.5-flash-image",
  comfyui: "flux_anchor",
};

const STUDIO_VIDEO_DEFAULTS = {
  fablun: "h3-pro",
  fal: "fal-ai/wan-flf2v",
  wavespeed: "wan-2.1/i2v-480p",
  kling: "kling-v2-master",
  minimax: "video-01",
  vidu: "vidu-2.0",
  gemini: "gemini-omni-1.2-flash",
  comfyui: "wan22_flf2v",
};

const STUDIO_LLM_DEFAULTS = {
  openai_compat: { base: "https://api.deepseek.com/v1", model: "deepseek-chat" },
  gemini: { base: "https://generativelanguage.googleapis.com/v1beta", model: "gemini-2.5-flash" },
};

const STUDIO_TTS_DEFAULTS = {
  edge_tts: "zh-CN-XiaoxiaoNeural",
  gemini_tts: "Aoede",
  openai: "alloy",
  elevenlabs: "Rachel",
  fish: "default",
  indextts2: "clone-ref",
};

function syncStudioProviderFields() {
  const tp = el("cfgTtsProvider")?.value;
  const lp = el("cfgLlmProvider")?.value;
  if (el("cfgTtsKeyWrap")) el("cfgTtsKeyWrap").hidden = tp === "edge_tts";
  if (el("cfgLlmBase")) el("cfgLlmBase").disabled = lp === "gemini";
}

function updateSwapCostNotice() {
  const srcId = el("swapSourcePack")?.value;
  const res = el("swapResolution")?.value || "480p";
  const rate = res === "720p" ? 0.052 : 0.025;
  const pack = (state.packs || []).find((p) => p.pack_id === srcId);
  const dur = Number(pack?.total_duration_sec || 0);
  const est = dur > 0 ? `$${(dur * rate).toFixed(2)}` : "~$0.86–$1.50";
  const costEl = el("swapCostText");
  if (costEl) {
    costEl.innerHTML = dur > 0
      ? `源包时长 <strong>${dur.toFixed(1)}s</strong> · 当前档位 <code>${res} ($${rate}/s)</code> · 预计整包换装约 <strong>${est}</strong>`
      : `当前档位 <code>${res} ($${rate}/s)</code> · 预计约 <strong>${est}</strong>`;
  }
  const chip = el("swapFablunChip");
  if (chip) {
    const ok = Boolean(state.providerStatus?.fablun?.configured);
    chip.textContent = ok
      ? `Fablun Ready (${state.providerStatus.fablun.key_preview})`
      : "未检测到 Fablun Key · 请先点右上角 Providers";
    chip.style.color = ok ? "var(--accent)" : "var(--warm)";
  }
}

function openSwapModal({ packId = "demo-beauty-joanne", targetPackId = "my-swapped-avatar", mode = "character_swap", targetObject = "" } = {}) {
  if (el("swapSourcePack") && packId) el("swapSourcePack").value = packId;
  if (el("swapTargetPack")) el("swapTargetPack").value = targetPackId;
  if (el("swapMode")) el("swapMode").value = mode;
  if (el("swapTargetObj")) el("swapTargetObj").value = targetObject;
  updateSwapCostNotice();
  el("modalSwap").showModal();
}

async function refreshProviderStatus() {
  const st = await api("/api/providers/status");
  state.providerStatus = st;
  const chip = el("fablunStatusChip");
  chip.textContent = st.fablun.configured
    ? `Connected (${st.fablun.key_preview})`
    : "Not Logged In";
  chip.style.color = st.fablun.configured ? "var(--accent)" : "var(--warm)";

  const m2Badge = el("mode2StatusBadge");
  if (m2Badge) {
    m2Badge.textContent = st.ready_for_mode2
      ? `已就绪 · ${st.video.provider}/${st.video.model}`
      : "未连接视频模型";
    m2Badge.style.color = st.ready_for_mode2 ? "var(--accent)" : "var(--warm)";
  }

  el("cfgImgProvider").value = st.image.provider;
  el("cfgImgModel").value = st.image.model;
  el("cfgVidProvider").value = st.video.provider;
  el("cfgVidModel").value = st.video.model;
  el("cfgVidRes").value = st.video.resolution || "480p";
  el("cfgLlmProvider").value = st.llm.provider;
  el("cfgLlmBase").value = st.llm.base_url;
  el("cfgLlmModel").value = st.llm.model;
  el("cfgTtsProvider").value = st.tts.provider;
  el("cfgTtsVoice").value = st.tts.voice;
  syncStudioProviderFields();
  updateSwapCostNotice();
}

async function testProviderConfig() {
  const log = el("providerTestLog");
  if (!log) return;
  log.hidden = false;
  log.textContent = "Testing configured providers ($0 spend)...";
  try {
    const res = await api("/api/providers/test", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        video_provider: el("cfgVidProvider").value,
        video_model: el("cfgVidModel").value.trim(),
        video_api_key: el("cfgVidKey").value,
        llm_provider: el("cfgLlmProvider").value,
        llm_base_url: el("cfgLlmBase").value.trim(),
        llm_model: el("cfgLlmModel").value.trim(),
        llm_api_key: el("cfgLlmKey").value,
        tts_provider: el("cfgTtsProvider").value,
        tts_voice: el("cfgTtsVoice").value.trim(),
        tts_api_key: el("cfgTtsKey")?.value || undefined,
      }),
    });
    log.textContent = (res.checks || []).map((c) => `${c.ok ? "[OK]" : "[WARN]"} ${c.layer} (${c.provider}): ${c.message}`).join("\n");
  } catch (err) {
    log.textContent = `Test failed: ${err.message}`;
  }
}

async function saveProviderConfig() {
  await api("/api/config", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      image_provider: el("cfgImgProvider").value,
      image_model: el("cfgImgModel").value,
      image_api_key: el("cfgImgKey").value,
      video_provider: el("cfgVidProvider").value,
      video_model: el("cfgVidModel").value,
      video_resolution: el("cfgVidRes").value,
      video_api_key: el("cfgVidKey").value,
      llm_provider: el("cfgLlmProvider").value,
      llm_base_url: el("cfgLlmBase").value,
      llm_model: el("cfgLlmModel").value,
      llm_api_key: el("cfgLlmKey").value,
      tts_provider: el("cfgTtsProvider").value,
      tts_voice: el("cfgTtsVoice").value,
      tts_api_key: el("cfgTtsKey")?.value || undefined,
    }),
  });
  await refreshProviderStatus();
  el("modalProviders").close();
}

async function runSwap() {
  const file = el("swapFile").files[0];
  if (!file) {
    el("swapLog").textContent = "Please choose a reference photo first.";
    return;
  }
  const fd = new FormData();
  fd.append("source_pack_id", el("swapSourcePack").value);
  fd.append("target_pack_id", el("swapTargetPack").value.trim() || "my-swapped-avatar");
  fd.append("mode", el("swapMode").value);
  fd.append("target_object", el("swapTargetObj").value);
  fd.append("resolution", el("swapResolution")?.value || "480p");
  fd.append("reference_image", file);
  el("swapLog").textContent = "Submitting swap jobs to Fablun H3 Pro...";
  try {
    const res = await api("/api/packs/swap", { method: "POST", body: fd });
    el("swapLog").textContent = JSON.stringify(res, null, 2);
    await loadPacks();
  } catch (err) {
    el("swapLog").textContent = `Swap error: ${err.message}`;
  }
}

async function bootstrap() {
  initTabs();
  const [dims, presetsRes] = await Promise.all([
    api("/api/templates/dimensions"),
    api("/api/templates/presets"),
  ]);
  state.dimensions = dims;
  state.presets = presetsRes.presets || [];
  state.actions = dims.actions || [];

  fillSelect(el("filterScenario"), dims.scenarios, (s) => s.name_zh, true, "All Scenarios (8)");
  fillSelect(el("filterStyle"), dims.styles, (s) => s.name_zh, true, "All Styles (7)");
  fillSelect(el("filterFraming"), dims.framings, (f) => f.name_zh, true, "All Ratios (5)");
  fillSelect(
    el("actionFilterCat"),
    dims.action_categories || [],
    (c) => `${c.id} (${c.count})`,
    true,
    `All Categories (${(dims.action_categories || []).length})`
  );

  fillSelect(el("dimScenario"), dims.scenarios, (s) => `${s.name_zh} (${s.id})`);
  fillSelect(el("dimStyle"), dims.styles, (s) => `${s.name_zh} (${s.id})`);
  fillSelect(el("dimFraming"), dims.framings, (f) => `${f.name_zh}`);
  fillSelect(el("dimTopology"), dims.topologies, (t) => `${t.name_zh}`);
  fillSelect(el("dimPersona"), dims.personas, (p) => `${p.name_zh} [${p.scenario_id}]`);
  fillSelect(el("dimSkin"), dims.skins, (s) => `${s.name_zh}`);

  ["filterScenario", "filterStyle", "filterFraming"].forEach((id) =>
    el(id).addEventListener("change", renderPresets)
  );
  el("filterSearch").addEventListener("input", renderPresets);

  ["actionFilterCat", "actionFilterTier", "actionFilterKind", "actionCompatOnly"].forEach((id) =>
    el(id).addEventListener("change", renderActions)
  );
  el("actionFilterSearch").addEventListener("input", renderActions);

  document.querySelectorAll(".size-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      state.selectedActionIds = [];
      state.actionPackSize = btn.dataset.packSize;
      document.querySelectorAll(".size-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      updateSelectedActionBadge();
      await recompileActive();
    });
  });

  el("btnClearActions").addEventListener("click", async () => {
    state.selectedActionIds = [];
    state.actionPackSize = null;
    document.querySelectorAll(".size-btn").forEach((b) => b.classList.remove("active"));
    updateSelectedActionBadge();
    await recompileActive();
  });
  el("btnCompileCustom").addEventListener("click", compileCustom);
  ["dimScenario", "dimStyle", "dimFraming", "dimTopology", "dimPersona", "dimSkin"].forEach((id) =>
    el(id).addEventListener("change", compileCustom)
  );
  el("btnBuildPack").addEventListener("click", buildCurrentPack);
  el("btnOpenStageWithPreset").addEventListener("click", () => {
    const bp = state.compiledBlueprint;
    const skin = bp?.skin?.id || "douyin_mobile";
    window.location.href = `/stage?skin=${encodeURIComponent(skin)}`;
  });

  el("btnOpenProviders").addEventListener("click", async () => {
    await refreshProviderStatus();
    el("modalProviders").showModal();
  });
  el("btnMode2Connect")?.addEventListener("click", async () => {
    await refreshProviderStatus();
    el("modalProviders").showModal();
  });
  el("btnMode3Custom")?.addEventListener("click", () => {
    const ws = el("mode3Workspace");
    if (ws) ws.hidden = false;
    document.querySelector('.tab-btn[data-tab="custom"]')?.click();
    ws?.scrollIntoView({ behavior: "smooth" });
  });
  el("btnCollapseMode3")?.addEventListener("click", () => {
    const ws = el("mode3Workspace");
    if (ws) ws.hidden = true;
    el("threeModesStrip")?.scrollIntoView({ behavior: "smooth" });
  });
  el("btnToggleStarters")?.addEventListener("click", () => {
    const dr = el("starterDrawer");
    if (!dr) return;
    dr.hidden = !dr.hidden;
    el("btnToggleStarters").textContent = dr.hidden ? "查看 3 位预设主播 ▾" : "收起预设主播 ▴";
    if (!dr.hidden) dr.scrollIntoView({ behavior: "smooth" });
  });
  el("btnCloseStarters")?.addEventListener("click", () => {
    const dr = el("starterDrawer");
    if (dr) dr.hidden = true;
    if (el("btnToggleStarters")) el("btnToggleStarters").textContent = "查看 3 位预设主播 ▾";
  });
  el("cfgImgProvider")?.addEventListener("change", () => {
    const m = STUDIO_IMAGE_DEFAULTS[el("cfgImgProvider").value];
    if (m) el("cfgImgModel").value = m;
  });
  el("cfgVidProvider")?.addEventListener("change", () => {
    const m = STUDIO_VIDEO_DEFAULTS[el("cfgVidProvider").value];
    if (m) el("cfgVidModel").value = m;
  });
  el("cfgLlmProvider")?.addEventListener("change", () => {
    const def = STUDIO_LLM_DEFAULTS[el("cfgLlmProvider").value];
    if (def) {
      el("cfgLlmBase").value = def.base;
      el("cfgLlmModel").value = def.model;
    }
    syncStudioProviderFields();
  });
  el("cfgTtsProvider")?.addEventListener("change", () => {
    const v = STUDIO_TTS_DEFAULTS[el("cfgTtsProvider").value];
    if (v) el("cfgTtsVoice").value = v;
    syncStudioProviderFields();
  });
  el("btnTestProviders")?.addEventListener("click", testProviderConfig);
  el("btnSaveProviders").addEventListener("click", saveProviderConfig);
  el("btnOpenSwap")?.addEventListener("click", () =>
    openSwapModal({ packId: "demo-beauty-joanne", targetPackId: "my-swapped-avatar", mode: "character_swap", targetObject: "" })
  );
  el("swapSourcePack")?.addEventListener("change", updateSwapCostNotice);
  el("swapResolution")?.addEventListener("change", updateSwapCostNotice);
  el("btnRunSwap").addEventListener("click", runSwap);

  document.querySelectorAll(".size-btn").forEach((b) =>
    b.classList.toggle("active", b.dataset.packSize === state.actionPackSize)
  );
  updateSelectedActionBadge();
  renderPresets();
  await Promise.all([selectPreset(state.selectedPresetId), loadPacks(), refreshProviderStatus()]);
}

bootstrap();
