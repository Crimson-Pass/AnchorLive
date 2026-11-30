/**
 * AnchorGraphPlayer: Zero-seam dual-<video> state-graph runtime.
 *
 * Implements the proven v3 zero-cut architecture:
 * 1. Dual <video> layers (A/B) with standby preloading + requestVideoFrameCallback 0ms hard cut.
 * 2. Fisher-Yates shuffle bag over idle_nodes (never repeats the same action back-to-back).
 * 3. Zero mid-clip forced cuts: incoming instant/live actions wait in pendingHomeAction until
 *    the current clip cleanly finishes on F_home.
 * 4. For live replies: plays T_dock (F_home -> F_listen), preloads live_reply during T_dock,
 *    and swaps at T_dock's end frame (F_listen) into live_reply (F_listen -> F_home) at 0ms cut.
 */
export class AnchorGraphPlayer {
  constructor({ videoA, videoB, onTelemetry, onSubtitle }) {
    this.videos = [videoA, videoB];
    this.activeIdx = 0;
    this.manifest = null;

    this.onTelemetry = onTelemetry || (() => {});
    this.onSubtitle = onSubtitle || (() => {});

    this.idleNodes = [];
    this.lastPlayedAt = new Map();
    this.lastNodeId = "";
    this.recentIdleIds = [];
    this.idlesOnCurrentAnchor = 0;
    this.queuedNextIdle = null;
    this.pendingHomeAction = null;

    this.isBusySpeaking = false;
    this.inDockTransition = false;
    this.isWaitingBackend = false;
    this.currentAnchor = "F_home";
    this.currentNodeId = "";
    this.currentKind = "idle";
    this.currentTier = "calm";
    this.lastCutMs = 0;
    this.audioUnlocked = false;
    this._preloadUrl = "";
    this._preRollRafId = 0;
    this._fadeCleanupTimer = 0;
    this._boundaryTriggered = false;
  }

  _clearTimers() {
    if (this._preRollRafId) {
      cancelAnimationFrame(this._preRollRafId);
      this._preRollRafId = 0;
    }
    if (this._fadeCleanupTimer) {
      clearTimeout(this._fadeCleanupTimer);
      this._fadeCleanupTimer = 0;
    }
  }

  get activeVideo() {
    return this.videos[this.activeIdx];
  }

  get standbyVideo() {
    return this.videos[1 - this.activeIdx];
  }

  unlockAudio() {
    this.audioUnlocked = true;
    for (const v of this.videos) {
      if (this.currentKind !== "idle" && v === this.activeVideo) {
        v.muted = false;
      }
    }
  }

  loadManifest(manifest) {
    this._clearTimers();
    this.manifest = manifest;
    this.idleNodes = Array.isArray(manifest?.idle_nodes) ? manifest.idle_nodes : [];
    this.lastPlayedAt = new Map();
    this.lastNodeId = "";
    this.recentIdleIds = [];
    this.idlesOnCurrentAnchor = 0;
    this.queuedNextIdle = null;
    this.pendingHomeAction = null;
    this.isBusySpeaking = false;
    this.inDockTransition = false;
    this.isWaitingBackend = false;
    this.currentAnchor = manifest?.primary_anchor || "F_home";
    this._preloadUrl = "";
    for (const v of this.videos) {
      v.style.transition = "none";
      v.style.opacity = "0";
      try { v.pause(); } catch (_) {}
      v.removeAttribute("src");
    }

    if (this.idleNodes.length > 0) {
      const first = this.pickNextIdleNode(false);
      this.playClip(first, { kind: "idle", muted: true, exactCut: true });
    }
  }

  setWaitingBackend(waiting) {
    this.isWaitingBackend = Boolean(waiting);
    if (this.isWaitingBackend && !this.isBusySpeaking && !this.inDockTransition) {
      // Queue a thinking node on the current anchor for the next boundary while waiting
      const think = this.idleNodes.find(
        (n) => (n.start_anchor || this.manifest?.primary_anchor || "F_home") === this.currentAnchor &&
          n.role === "thinking" &&
          n.id !== this.lastNodeId
      );
      if (think) {
        this.queuedNextIdle = think;
        this.preloadIntoStandby(think.clip_url);
      }
    }
    this._emitTelemetry();
  }

  enqueueInstantAction(action) {
    this.pendingHomeAction = { type: "instant", action };
    const targetAnchor = action.start_anchor || this.manifest?.primary_anchor || "F_home";
    const dockEdge = this._findDockEdge(this.currentAnchor, targetAnchor);
    this.preloadIntoStandby(dockEdge ? dockEdge.clip_url : action.clip_url);
    this._emitTelemetry();
  }

  enqueueLiveReply(reply) {
    this.isWaitingBackend = false;
    this.pendingHomeAction = { type: "live", reply };
    const targetAnchor = reply.start_anchor || this.manifest?.listen_anchor || "F_home";
    const dockEdge = this._findDockEdge(this.currentAnchor, targetAnchor);
    if (dockEdge) {
      this.preloadIntoStandby(dockEdge.clip_url);
    } else {
      this.preloadIntoStandby(reply.clip_url);
    }
    this._emitTelemetry();
  }

  _findDockEdge(fromAnchor, toAnchor) {
    if (!this.manifest || !Array.isArray(this.manifest.dock_transitions)) return null;
    if (fromAnchor === toAnchor) return null;
    return (
      this.manifest.dock_transitions.find(
        (d) => d.from_anchor === fromAnchor && d.to_anchor === toAnchor
      ) || null
    );
  }

  _cooldownActiveCount(now = performance.now()) {
    let cnt = 0;
    for (const n of this.idleNodes) {
      const cd = Number(n.cooldown_sec || 0);
      const lastTs = this.lastPlayedAt.get(n.id);
      if (cd > 0 && lastTs !== undefined && (now - lastTs) / 1000 < cd) {
        cnt += 1;
      }
    }
    return cnt;
  }

  _pickIdleOrRoam(preferThinking = false) {
    if (!preferThinking && !this.isWaitingBackend && !this.pendingHomeAction && this.idlesOnCurrentAnchor >= 2) {
      const primary = this.manifest?.primary_anchor || "F_home";
      const edges = Array.isArray(this.manifest?.dock_transitions) ? this.manifest.dock_transitions : [];
      const outbound = edges.filter((d) => {
        if (d.from_anchor !== this.currentAnchor || d.to_anchor === this.currentAnchor) return false;
        const hasTargetIdle = this.idleNodes.some((n) => (n.start_anchor || primary) === d.to_anchor);
        const hasReturn = Boolean(this._findDockEdge(d.to_anchor, primary));
        return hasTargetIdle && (d.to_anchor === primary || hasReturn);
      });
      if (outbound.length > 0) {
        const roamChance = this.currentAnchor === primary ? 0.22 : 0.45;
        if (Math.random() < roamChance) {
          const edge = outbound[Math.floor(Math.random() * outbound.length)];
          return {
            id: edge.id,
            label: edge.id,
            tier: "roam",
            clip_url: edge.clip_url,
            start_anchor: edge.from_anchor,
            end_anchor: edge.to_anchor,
            _isRoamEdge: true,
          };
        }
      }
    }
    return this.pickNextIdleNode(preferThinking);
  }

  pickNextIdleNode(preferThinking = false) {
    if (this.idleNodes.length === 0) return null;
    const now = performance.now();
    const primary = this.manifest?.primary_anchor || "F_home";
    const sameAnchor = this.idleNodes.filter((n) => (n.start_anchor || primary) === this.currentAnchor);
    const pool = sameAnchor.length > 0 ? sameAnchor : [...this.idleNodes];

    const lruLimit = Math.min(3, Math.max(1, pool.length - 1));
    const recentBlock = new Set(this.recentIdleIds.slice(-lruLimit));

    const notLast = pool.length > 1 ? pool.filter((n) => n.id !== this.lastNodeId) : [...pool];
    const notRecent = pool.length > 2 ? pool.filter((n) => !recentBlock.has(n.id)) : notLast;

    const filterCooldown = (arr) =>
      arr.filter((n) => {
        const cd = Number(n.cooldown_sec || 0);
        if (cd <= 0) return true;
        const lastTs = this.lastPlayedAt.get(n.id);
        return lastTs === undefined || (now - lastTs) / 1000 >= cd;
      });

    let eligible = filterCooldown(notRecent);
    if (eligible.length === 0) eligible = filterCooldown(notLast);
    if (eligible.length === 0) eligible = notRecent.length > 0 ? notRecent : notLast;

    if (preferThinking) {
      const thinkNodes = eligible.filter((n) => n.role === "thinking");
      if (thinkNodes.length > 0) {
        return thinkNodes[Math.floor(Math.random() * thinkNodes.length)];
      }
    }

    // Weighted natural pacing: calm (~65%) > medium (~25%) > rare (~10%)
    let totalWeight = 0;
    for (const n of eligible) {
      const fallbackW = n.tier === "calm" ? 65 : n.tier === "rare" ? 10 : 25;
      totalWeight += Math.max(1, Number(n.weight || fallbackW));
    }
    let roll = Math.random() * totalWeight;
    for (const n of eligible) {
      const fallbackW = n.tier === "calm" ? 65 : n.tier === "rare" ? 10 : 25;
      roll -= Math.max(1, Number(n.weight || fallbackW));
      if (roll <= 0) return n;
    }
    return eligible[0];
  }

  preloadIntoStandby(url) {
    if (!url || this._preloadUrl === url) return;
    const standby = this.standbyVideo;
    if (!standby) return;
    this._preloadUrl = url;
    standby.src = url;
    standby.preload = "auto";
    standby.load();
  }

  _waitFirstPaintedFrame(videoEl, cb) {
    if (typeof videoEl.requestVideoFrameCallback === "function") {
      let done = false;
      const fallback = setTimeout(() => {
        if (!done) {
          done = true;
          cb();
        }
      }, 90);
      videoEl.requestVideoFrameCallback(() => {
        if (!done) {
          done = true;
          clearTimeout(fallback);
          cb();
        }
      });
    } else {
      requestAnimationFrame(() => requestAnimationFrame(cb));
    }
  }

  playClip(clip, { kind = "idle", muted = true, onEnded = null, onSettled = null, exactCut = false } = {}) {
    if (!clip || !clip.clip_url) return;
    this._clearTimers();
    this._boundaryTriggered = false;
    const t0 = performance.now();
    const nextIdx = 1 - this.activeIdx;
    const nextVid = this.videos[nextIdx];
    const prevVid = this.activeVideo;

    this.currentNodeId = clip.id || kind;
    this.currentKind = kind;
    this.currentTier = clip.tier || (kind === "idle" ? "calm" : kind);
    const prevAnchor = this.currentAnchor;
    this.currentAnchor = clip.start_anchor || this.currentAnchor;
    if (kind === "idle" && clip.id) {
      this.lastNodeId = clip.id;
      this.recentIdleIds.push(clip.id);
      if (this.recentIdleIds.length > 6) this.recentIdleIds.shift();
      this.lastPlayedAt.set(clip.id, performance.now());
      this.idlesOnCurrentAnchor = prevAnchor === this.currentAnchor ? this.idlesOnCurrentAnchor + 1 : 1;
    } else if (kind === "idle_roam") {
      this.idlesOnCurrentAnchor = 0;
    }

    nextVid.loop = false;
    nextVid.muted = muted || !this.audioUnlocked;
    // Imperceptible speed micro-jitter strictly on muted idle clips breaks metronomic feel; speaking clips stay exact 1.0x
    nextVid.playbackRate = kind === "idle" ? 0.93 + Math.random() * 0.13 : 1.0;
    nextVid.playsInline = true;
    nextVid.onended = null;
    nextVid.ontimeupdate = null;
    nextVid.style.transition = "none";
    nextVid.style.opacity = "0";
    nextVid.style.zIndex = "2";

    const currentNextSrc = nextVid.getAttribute("src") || "";
    if (currentNextSrc !== clip.clip_url) {
      nextVid.src = clip.clip_url;
    }
    this._preloadUrl = "";

    const triggerBoundary = () => {
      if (this._boundaryTriggered) return;
      this._boundaryTriggered = true;
      if (this._preRollRafId) {
        cancelAnimationFrame(this._preRollRafId);
        this._preRollRafId = 0;
      }
      this.currentAnchor = clip.end_anchor || this.manifest?.primary_anchor || "F_home";
      if (onEnded) {
        onEnded();
      } else {
        this._onHomeBoundary();
      }
    };

    const watchPreRoll = () => {
      if (this._boundaryTriggered || this.activeIdx !== nextIdx) return;
      const dur = nextVid.duration;
      if (Number.isFinite(dur) && dur > 0.5 && dur - nextVid.currentTime <= 0.12) {
        triggerBoundary();
        return;
      }
      this._preRollRafId = requestAnimationFrame(watchPreRoll);
    };

    const commitSwap = () => {
      const hasPrev = Boolean(prevVid && (prevVid.getAttribute("src") || ""));
      if (exactCut || !hasPrev) {
        nextVid.style.transition = "none";
        nextVid.style.opacity = "1";
        if (prevVid) {
          prevVid.style.transition = "none";
          prevVid.style.zIndex = "1";
          prevVid.style.opacity = "0";
          try { prevVid.pause(); } catch (_) {}
        }
      } else {
        prevVid.style.transition = "none";
        prevVid.style.zIndex = "1";
        prevVid.style.opacity = "1";
        if (!nextVid.muted) {
          prevVid.muted = true;
        }
        nextVid.style.zIndex = "2";
        nextVid.style.transition = "opacity 100ms linear";
        requestAnimationFrame(() => {
          nextVid.style.opacity = "1";
        });
        this._fadeCleanupTimer = setTimeout(() => {
          prevVid.style.transition = "none";
          prevVid.style.opacity = "0";
          try { prevVid.pause(); } catch (_) {}
        }, 120);
      }

      this.activeIdx = nextIdx;
      this.lastCutMs = Math.round(performance.now() - t0);
      this._emitTelemetry();
      this._preRollRafId = requestAnimationFrame(watchPreRoll);
      if (onSettled) onSettled();
    };

    const startPlayback = () => {
      try {
        nextVid.currentTime = 0;
      } catch (_) {}
      const p = nextVid.play();
      if (p && typeof p.then === "function") {
        p.then(() => {
          this._waitFirstPaintedFrame(nextVid, commitSwap);
        }).catch(() => {
          // Fallback muted if browser autoplay policy blocks unmuted clip
          nextVid.muted = true;
          nextVid.play().catch(() => {});
          this._waitFirstPaintedFrame(nextVid, commitSwap);
        });
      } else {
        this._waitFirstPaintedFrame(nextVid, commitSwap);
      }
    };

    // Preload next idle candidate at 55% progress so boundary is zero-latency
    nextVid.ontimeupdate = () => {
      if (
        (kind === "idle" || kind === "idle_roam") &&
        !this.pendingHomeAction &&
        !this.queuedNextIdle &&
        nextVid.duration > 0 &&
        nextVid.currentTime / nextVid.duration > 0.55
      ) {
        if (kind === "idle_roam") {
          const savedAnchor = this.currentAnchor;
          this.currentAnchor = clip.end_anchor || savedAnchor;
          this.queuedNextIdle = this.pickNextIdleNode(this.isWaitingBackend);
          this.currentAnchor = savedAnchor;
        } else {
          this.queuedNextIdle = this._pickIdleOrRoam(this.isWaitingBackend);
        }
        if (this.queuedNextIdle) {
          this.preloadIntoStandby(this.queuedNextIdle.clip_url);
        }
      }
    };

    nextVid.onended = () => {
      triggerBoundary();
    };

    if (nextVid.readyState >= 2) {
      startPlayback();
    } else {
      const onCanPlay = () => {
        nextVid.removeEventListener("canplay", onCanPlay);
        startPlayback();
      };
      nextVid.addEventListener("canplay", onCanPlay);
      nextVid.load();
    }
  }

  _onHomeBoundary() {
    if (this.pendingHomeAction) {
      const act = this.pendingHomeAction;
      this.pendingHomeAction = null;
      this.queuedNextIdle = null;

      if (act.type === "instant") {
        const item = act.action;
        const primary = this.manifest?.primary_anchor || "F_home";
        const targetAnchor = item.start_anchor || primary;
        const dockEdge = this._findDockEdge(this.currentAnchor, targetAnchor);
        this.isBusySpeaking = true;

        if (dockEdge) {
          this.inDockTransition = true;
          this._emitTelemetry();
          this.playClip(
            { ...dockEdge, start_anchor: dockEdge.from_anchor, end_anchor: dockEdge.to_anchor },
            {
              kind: "dock",
              muted: true,
              onSettled: () => this.preloadIntoStandby(item.clip_url),
              onEnded: () => {
                this.inDockTransition = false;
                this.onSubtitle(item.reply_text || item.text || "");
                this.playClip(item, {
                  kind: "instant",
                  muted: false,
                  onEnded: () => {
                    this.isBusySpeaking = false;
                    this.onSubtitle("");
                    this._onHomeBoundary();
                  },
                });
              },
            }
          );
          return;
        }

        this.onSubtitle(item.reply_text || item.text || "");
        this.playClip(item, {
          kind: "instant",
          muted: false,
          onEnded: () => {
            this.isBusySpeaking = false;
            this.onSubtitle("");
            this._onHomeBoundary();
          },
        });
        return;
      }

      if (act.type === "live") {
        const reply = act.reply;
        const targetAnchor = reply.start_anchor || this.manifest?.listen_anchor || this.manifest?.primary_anchor || "F_home";
        const dockEdge = this._findDockEdge(this.currentAnchor, targetAnchor);
        this.isBusySpeaking = true;

        if (dockEdge) {
          this.inDockTransition = true;
          this._emitTelemetry();
          this.playClip(
            {
              ...dockEdge,
              start_anchor: dockEdge.from_anchor,
              end_anchor: dockEdge.to_anchor,
            },
            {
              kind: "dock",
              muted: true,
              onSettled: () => {
                // Preload the live reply while T_dock is playing
                this.preloadIntoStandby(reply.clip_url);
              },
              onEnded: () => {
                this.inDockTransition = false;
                this.onSubtitle(reply.reply_text || "");
                this.playClip(reply, {
                  kind: "live",
                  muted: false,
                  onEnded: () => {
                    this.isBusySpeaking = false;
                    this.onSubtitle("");
                    this._onHomeBoundary();
                  },
                });
              },
            }
          );
          return;
        }

        // Single-anchor or already-docked path
        this.onSubtitle(reply.reply_text || "");
        this.playClip(reply, {
          kind: "live",
          muted: false,
          onEnded: () => {
            this.isBusySpeaking = false;
            this.onSubtitle("");
            this._onHomeBoundary();
          },
        });
        return;
      }
    }

    if (this.isBusySpeaking || this.inDockTransition) return;
    const nextIdle = this.queuedNextIdle || this._pickIdleOrRoam(this.isWaitingBackend);
    this.queuedNextIdle = null;
    if (nextIdle) {
      this.playClip(nextIdle, { kind: nextIdle._isRoamEdge ? "idle_roam" : "idle", muted: true });
    }
  }

  _emitTelemetry() {
    this.onTelemetry({
      anchor: this.currentAnchor,
      node: this.currentNodeId,
      kind: this.currentKind,
      tier: this.currentTier,
      cooldownActiveCount: this._cooldownActiveCount(),
      waitingBackend: this.isWaitingBackend,
      inDock: this.inDockTransition,
      busySpeaking: this.isBusySpeaking,
      pendingAction: this.pendingHomeAction ? this.pendingHomeAction.type : "none",
      lastCutMs: this.lastCutMs,
    });
  }
}
