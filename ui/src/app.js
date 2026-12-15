import { createBridge } from "./bridge.js";
import { SketchCanvas } from "./canvas.js";

const FPS_STEPS = [4, 8, 12, 16, 24];
const state = {
  sketchId: "", version: 1, title: "", context: "", maxFrames: 9, fps: 8,
  hasRef: false, dirty: false, submitting: false, locked: false, statusMsg: "Ready",
};

const $ = (id) => document.getElementById(id);
const [padEl, sentDotEl, sentTitleEl, sentMetaEl, copyPngBtn, closeBtn] = ["pad-root", "sent-dot", "sent-title", "sent-meta", "btn-copy-png", "btn-close"].map($);
const [canvasEl, badgeEl, pillsEl, addBtn, playBtn, fpsBtn] = ["sketch-canvas", "frame-badge", "frame-pills", "btn-add-frame", "btn-play", "btn-fps"].map($);
const [eraserBtn, undoBtn, clearRefBtn, statusEl, sendBtn] = ["btn-eraser", "btn-undo", "btn-clear-ref", "status-text", "btn-send"].map($);
const colorBtns = Array.from(document.querySelectorAll(".swatch"));
let saveTimer = null, playTimer = null, connected = false, pillCount = -1, pillNodes = [];

const pad = new SketchCanvas(canvasEl, () => {
  if (state.locked) return;
  state.dirty = true;
  state.statusMsg = "Saving...";
  updateUi();
  scheduleAutosave();
});

const bridge = createBridge({
  onInput: ({ arguments: args }) => {
    if (args?.context && !state.context) { state.context = String(args.context).slice(0, 48); updateUi(); }
  },
  onResult: (result) => {
    if (result?.structuredContent) {
      loadFromStructured(result.structuredContent);
      void syncServerState(result.structuredContent.sketch_id);
    }
  },
});

function hasDrawableContent() {
  if (state.hasRef) return true;
  return pad.frames.some((f) => f.strokes.some((s) => !s.erase && s.points.length > 0));
}

function lockCollapsed(kind, frameCount, fps, label) {
  stopPlay(); clearTimeout(saveTimer);
  state.locked = true; state.dirty = false;
  padEl.classList.add("sent");
  const isDismissed = kind === "dismissed";
  sentDotEl.textContent = isDismissed ? "—" : "✓";
  sentDotEl.classList.toggle("muted", isDismissed);
  sentTitleEl.textContent = isDismissed ? "Sketch closed" : "Sketch sent";
  if (isDismissed) { sentMetaEl.textContent = label || ""; copyPngBtn.hidden = true; return; }
  const n = Math.max(1, Number(frameCount) || pad.frames.length);
  const f = Math.max(1, Number(fps) || state.fps);
  const parts = [`${n} frame${n > 1 ? "s" : ""}`, `${f} fps`];
  if (label) parts.push(label);
  sentMetaEl.textContent = parts.join(" · ");
  copyPngBtn.hidden = !bridge.isStandalone;
}

function syncFramePills(total) {
  if (pillCount !== total) {
    pillsEl.innerHTML = "";
    pillNodes = [];
    for (let i = 0; i < total; i++) {
      const pill = document.createElement("button");
      pill.type = "button";
      pill.className = "fpill";
      pill.title = `Frame ${i + 1}`;
      const num = document.createElement("span");
      num.textContent = String(i + 1);
      const del = document.createElement("span");
      del.className = "fpill-x";
      del.textContent = "×";
      del.title = "Delete frame";
      del.onclick = (ev) => { ev.stopPropagation(); stopPlay(); pad.deleteFrame(i); updateUi(); };
      pill.onclick = () => { stopPlay(); pad.setActiveFrame(i); pill.blur(); updateUi(); };
      pill.append(num, del);
      pillsEl.appendChild(pill);
      pillNodes.push({ pill, del });
    }
    pillCount = total;
  }
  for (let i = 0; i < pillNodes.length; i++) {
    const active = i === pad.activeIdx;
    pillNodes[i].pill.classList.toggle("active", active);
    pillNodes[i].del.hidden = !active || total <= 1 || pad.playing;
  }
}

function updateStatusBar(cur, total) {
  badgeEl.textContent = `#${String(cur).padStart(2, "0")}`;
  const parts = [`Frame ${cur}/${total}`];
  if (state.context) parts.push(state.context);
  if (state.statusMsg) parts.push(state.statusMsg);
  statusEl.textContent = parts.join(" · ");
}

function updateUi() {
  if (state.locked) return;
  const total = pad.frames.length;
  const cur = pad.activeIdx + 1;
  fpsBtn.textContent = `${state.fps} fps`;
  playBtn.disabled = total <= 1;
  playBtn.textContent = pad.playing ? "■" : "▶";
  playBtn.title = total <= 1 ? "Add a second frame to preview loop" : "Play loop (Space)";
  playBtn.classList.toggle("active", pad.playing);
  playBtn.setAttribute("aria-pressed", String(pad.playing));
  eraserBtn.classList.toggle("active", pad.eraser);
  eraserBtn.setAttribute("aria-pressed", String(pad.eraser));
  clearRefBtn.hidden = !state.hasRef;

  for (const btn of colorBtns) {
    const active = !pad.eraser && btn.dataset.channel === pad.channel;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-pressed", String(active));
  }

  syncFramePills(total);
  addBtn.disabled = total >= state.maxFrames;
  addBtn.title = total >= state.maxFrames ? `Max ${state.maxFrames} frames per sheet` : "Add frame (Shift+click duplicates current)";
  updateStatusBar(cur, total);
  const canSend = hasDrawableContent();
  sendBtn.disabled = state.submitting || !canSend;
  sendBtn.title = canSend ? "Send sketch to chat" : "Draw at least one stroke first";
  sendBtn.textContent = state.submitting ? "Sending..." : "Send";
  closeBtn.disabled = state.submitting;
}

function stopPlay() {
  if (!pad.playing) return;
  clearInterval(playTimer); playTimer = null;
  pad.setPlaying(false); updateUi();
}

function togglePlay() {
  if (state.locked) return;
  if (pad.playing) { stopPlay(); return; }
  if (pad.frames.length <= 1) return;
  pad.setPlaying(true); clearInterval(playTimer);
  playTimer = setInterval(() => {
    pad.setActiveFrame((pad.activeIdx + 1) % pad.frames.length);
    syncFramePills(pad.frames.length); updateStatusBar(pad.activeIdx + 1, pad.frames.length);
  }, Math.max(30, Math.round(1000 / state.fps)));
  updateUi();
}

function scheduleAutosave(extraArgs = null) {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => { void flushAutosave(extraArgs); }, 350);
}

async function flushAutosave(extraArgs = null) {
  clearTimeout(saveTimer);
  saveTimer = null;
  if (!connected || !state.sketchId || state.locked) return;
  try {
    const res = await bridge.callTool("_sketch_autosave", {
      sketch_id: state.sketchId, vector: pad.getVector(state.fps), ...(extraArgs || {}),
    });
    if (!res?.isError && !state.locked) { state.statusMsg = "Saved"; updateUi(); }
  } catch {
    if (!state.locked) { state.statusMsg = "Offline"; updateUi(); }
  }
}

async function syncServerState(sketchId) {
  if (!connected || !sketchId || bridge.isStandalone) return;
  try {
    const res = await bridge.callTool("_sketch_state", { sketch_id: sketchId });
    const sc = res?.structuredContent;
    if (!sc || res?.isError || sc.sketch_id !== state.sketchId) return;
    if (sc.status === "submitted" || sc.status === "dismissed") {
      lockCollapsed(sc.status, sc.frame_count, sc.fps, sc.title || sc.context || state.context);
    } else if (!state.dirty && sc.vector) {
      loadFromStructured(sc, true);
    }
  } catch {}
}

async function dismissSketch() {
  if (state.submitting || state.locked) return;
  lockCollapsed("dismissed", 0, state.fps, state.context);
  if (connected && state.sketchId) {
    try { await bridge.callTool("_sketch_autosave", { sketch_id: state.sketchId, dismissed: true }); } catch {}
  }
}

async function submitSketch() {
  if (state.submitting || state.locked || !hasDrawableContent()) return;
  stopPlay();
  clearTimeout(saveTimer);
  state.submitting = true;
  state.statusMsg = "Rendering sheet...";
  updateUi();
  try {
    if (!connected || !state.sketchId) { state.statusMsg = "Connect via MCP to send"; return; }
    const res = await bridge.callTool("_sketch_submit", { sketch_id: state.sketchId, vector: pad.getVector(state.fps) });
    if (res?.isError) { state.statusMsg = "Failed to save contact sheet"; return; }
    const n = pad.frames.length;
    const prompt = `Submitted sketch ${state.sketchId} (${n} frame${n > 1 ? "s" : ""}, ${state.fps} FPS). Please read the contact sheet with sketch_read, catalog it with sketch_catalog, and confirm what you understood.`;
    const mode = await bridge.notifyChat(prompt);
    const label = state.title || state.context || (mode === "standalone" ? "return to chat and ask to read sketch" : "");
    lockCollapsed("submitted", n, state.fps, label);
  } catch {
    state.statusMsg = "Send failed";
  } finally {
    state.submitting = false;
    updateUi();
  }
}

function loadFromStructured(sc, force = false) {
  if (!sc || !sc.sketch_id || (!force && sc.sketch_id === state.sketchId && state.dirty)) return;
  state.sketchId = sc.sketch_id;
  state.version = Number(sc.version) || 1;
  state.title = String(sc.title || "").trim().slice(0, 64);
  state.context = String(sc.context || "").trim().slice(0, 48);
  state.maxFrames = Math.max(1, Math.min(9, Number(sc.max_frames) || 9));
  state.fps = Math.max(1, Math.min(30, Number(sc.vector?.fps ?? sc.fps) || 8));
  state.hasRef = Boolean(sc.ref_data_url);
  state.dirty = false;
  if (sc.status === "submitted" || sc.status === "dismissed") {
    lockCollapsed(sc.status, sc.frame_count || sc.vector?.frames?.length, state.fps, state.title || state.context);
    return;
  }
  state.statusMsg = state.version > 1 ? `v${state.version} ready` : "Ready";
  pad.setVector(sc.vector);
  pad.setReferenceDataUrl(sc.ref_data_url || "");
  updateUi();
}

for (const btn of colorBtns) btn.onclick = () => { pad.channel = btn.dataset.channel; pad.eraser = false; btn.blur(); updateUi(); };
eraserBtn.onclick = () => { pad.eraser = !pad.eraser; eraserBtn.blur(); updateUi(); };
undoBtn.onclick = () => { stopPlay(); pad.undo(); undoBtn.blur(); updateUi(); };
clearRefBtn.onclick = () => { state.hasRef = false; pad.setReferenceDataUrl(""); clearRefBtn.blur(); updateUi(); void flushAutosave({ clear_ref: true }); };
playBtn.onclick = () => { playBtn.blur(); togglePlay(); };
fpsBtn.onclick = () => {
  state.fps = FPS_STEPS[(FPS_STEPS.indexOf(state.fps) + 1) % FPS_STEPS.length];
  fpsBtn.blur();
  if (pad.playing) { stopPlay(); togglePlay(); }
  updateUi();
  scheduleAutosave();
};
addBtn.onclick = (e) => { stopPlay(); pad.addFrame(state.maxFrames, Boolean(e.shiftKey)); addBtn.blur(); updateUi(); };
closeBtn.onclick = () => { void dismissSketch(); };
sendBtn.onclick = () => { void submitSketch(); };
copyPngBtn.onclick = async () => { copyPngBtn.textContent = (await bridge.copySheetPng(state.sketchId)) ? "Copied ✓" : "Copy failed"; };

window.addEventListener("keydown", (e) => {
  if (state.locked) return;
  const k = e.key.toLowerCase();
  if ((e.ctrlKey || e.metaKey) && (k === "z" || k === "y")) {
    e.preventDefault();
    stopPlay();
    if (k === "y" || e.shiftKey) pad.redo(); else pad.undo();
    updateUi();
    return;
  }
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  const map = { "1": "base", "2": "path", "3": "vfx", "4": "angle" };
  if (map[k]) { pad.channel = map[k]; pad.eraser = false; updateUi(); }
  else if (k === "e") { pad.eraser = !pad.eraser; updateUi(); }
  else if (k === " ") { e.preventDefault(); togglePlay(); }
  else if (k === "arrowleft" && pad.activeIdx > 0) { stopPlay(); pad.setActiveFrame(pad.activeIdx - 1); updateUi(); }
  else if (k === "arrowright" && pad.activeIdx < pad.frames.length - 1) { stopPlay(); pad.setActiveFrame(pad.activeIdx + 1); updateUi(); }
  else if (k === "n") { stopPlay(); pad.addFrame(state.maxFrames, Boolean(e.shiftKey)); updateUi(); }
});

window.addEventListener("paste", (e) => {
  if (state.locked) return;
  const blob = Array.from(e.clipboardData?.items || []).find((it) => it.type.startsWith("image/"))?.getAsFile();
  if (!blob) return;
  const reader = new FileReader();
  reader.onload = () => {
    const img = new Image();
    img.onload = () => {
      const scale = Math.min(1, 960 / Math.max(img.width, img.height));
      const tmp = document.createElement("canvas");
      tmp.width = Math.max(1, Math.round(img.width * scale));
      tmp.height = Math.max(1, Math.round(img.height * scale));
      tmp.getContext("2d").drawImage(img, 0, 0, tmp.width, tmp.height);
      const dataUrl = tmp.toDataURL("image/png");
      state.hasRef = true; pad.setReferenceDataUrl(dataUrl); updateUi();
      void flushAutosave({ ref_data_url: dataUrl });
    };
    img.src = String(reader.result || "");
  };
  reader.readAsDataURL(blob);
});

new ResizeObserver(() => { if (!state.locked) pad.resize(); }).observe(canvasEl);
updateUi();

bridge.connect()
  .then((ok) => { connected = Boolean(ok); if (connected && state.sketchId) void syncServerState(state.sketchId); })
  .catch(() => { state.statusMsg = "Local preview"; updateUi(); });
