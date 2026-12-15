export const PALETTE = { base: "#1E242B", path: "#1D63D8", vfx: "#D93B2B", angle: "#1B8A5A" };
const PAPER_BG = "#FAF9F6", PEN_WIDTH = 3.5, ERASER_WIDTH = 20, MIN_STEP_SQ = 2.25;

export class SketchCanvas {
  constructor(canvasEl, onMutate) {
    this.el = canvasEl; this.ctx = canvasEl.getContext("2d");
    this.backdrop = document.createElement("canvas"); this.backdropCtx = this.backdrop.getContext("2d");
    this.committed = document.createElement("canvas"); this.committedCtx = this.committed.getContext("2d");
    this.scratch = document.createElement("canvas"); this.scratchCtx = this.scratch.getContext("2d");
    this.onMutate = onMutate;
    this.cw = 800; this.ch = 500; this.frames = [{ strokes: [] }]; this.activeIdx = 0;
    this.channel = "base"; this.eraser = false; this.playing = false; this.refImg = null;
    this.redoStacks = [[]]; this._drawing = null; this._pointerId = null; this._rect = null;
    this._backdropDirty = true; this._inkDirty = true; this._raf = 0;
    this._bindEvents();
    this.resize();
  }

  invalidate(backdrop = true, ink = true) {
    if (backdrop) this._backdropDirty = true;
    if (ink) this._inkDirty = true;
    this.render();
  }

  setActiveFrame(idx) {
    this._cancelDrawing();
    this.activeIdx = Math.max(0, Math.min(idx, this.frames.length - 1));
    this.invalidate(true, true);
  }

  setPlaying(flag) {
    this._cancelDrawing();
    this.playing = Boolean(flag);
    this.invalidate(true, false);
  }

  setVector(vec) {
    this._cancelDrawing();
    this.cw = Math.max(200, Math.min(2400, Number(vec?.canvas_w) || 800));
    this.ch = Math.max(150, Math.min(1800, Number(vec?.canvas_h) || 500));
    const srcFrames = Array.isArray(vec?.frames) && vec.frames.length ? vec.frames : [{ strokes: [] }];
    this.frames = srcFrames.map((f) => ({
      strokes: Array.isArray(f?.strokes) ? f.strokes.map((s) => ({
        channel: PALETTE[s.channel] ? s.channel : "base",
        erase: Boolean(s.erase),
        width: Number(s.width) || (s.erase ? ERASER_WIDTH : PEN_WIDTH),
        points: Array.isArray(s.points) ? s.points.map((p) => [Number(p[0]), Number(p[1])]) : [],
      })) : [],
    }));
    this.activeIdx = 0;
    this.redoStacks = this.frames.map(() => []);
    this.invalidate(true, true);
  }

  getVector(fps) {
    return { canvas_w: this.cw, canvas_h: this.ch, fps, frames: this.frames };
  }

  setReferenceDataUrl(dataUrl) {
    if (!dataUrl) {
      this.refImg = null;
      this.invalidate(true, false);
      return;
    }
    const img = new Image();
    img.onload = () => {
      this.refImg = img;
      this.invalidate(true, false);
    };
    img.src = dataUrl;
  }

  resize() {
    this._rect = this.el.getBoundingClientRect();
    const dpr = Math.min(2.5, window.devicePixelRatio || 1);
    const w = Math.max(1, Math.round(this._rect.width * dpr));
    const h = Math.max(1, Math.round(this._rect.height * dpr));
    if (this.el.width !== w || this.el.height !== h) {
      for (const c of [this.el, this.backdrop, this.committed, this.scratch]) {
        c.width = w;
        c.height = h;
      }
      this._backdropDirty = true;
      this._inkDirty = true;
    }
    this.render();
  }

  _toLogical(e, rect) {
    const r = rect || this._rect || this.el.getBoundingClientRect();
    const x = ((e.clientX - r.left) / Math.max(1, r.width)) * this.cw;
    const y = ((e.clientY - r.top) / Math.max(1, r.height)) * this.ch;
    return [
      Math.round(Math.max(0, Math.min(this.cw, x)) * 100) / 100,
      Math.round(Math.max(0, Math.min(this.ch, y)) * 100) / 100,
    ];
  }

  _cancelDrawing() {
    if (!this._drawing) return;
    this._drawing = null;
    this._pointerId = null;
    this._inkDirty = true;
  }

  _scheduleRender() {
    if (this._raf) return;
    this._raf = requestAnimationFrame(() => {
      this._raf = 0;
      this.render();
    });
  }

  _bindEvents() {
    this.el.addEventListener("contextmenu", (e) => e.preventDefault());
    this.el.addEventListener("pointerdown", (e) => {
      if (this.playing) return;
      if (e.button !== 0 && e.button !== 5 && e.pointerType !== "pen") return;
      e.preventDefault();
      this.el.setPointerCapture?.(e.pointerId);
      this._rect = this.el.getBoundingClientRect();
      this._ensureCaches();
      const isPenEraser = e.button === 5 || (e.buttons & 32) !== 0;
      const erase = this.eraser || isPenEraser;
      const pt = this._toLogical(e, this._rect);
      this._pointerId = e.pointerId;
      this._drawing = { channel: this.channel, erase, width: erase ? ERASER_WIDTH : PEN_WIDTH, points: [pt] };
      this.frames[this.activeIdx].strokes.push(this._drawing);
      this.redoStacks[this.activeIdx] = [];
      this.render();
    });

    this.el.addEventListener("pointermove", (e) => {
      if (!this._drawing || e.pointerId !== this._pointerId) return;
      e.preventDefault();
      const events = typeof e.getCoalescedEvents === "function" ? e.getCoalescedEvents() : [e];
      const pts = this._drawing.points;
      let added = false;
      for (const ev of events) {
        const pt = this._toLogical(ev, this._rect);
        const last = pts[pts.length - 1];
        const dx = pt[0] - last[0];
        const dy = pt[1] - last[1];
        if (dx * dx + dy * dy >= MIN_STEP_SQ) {
          pts.push(pt);
          added = true;
        }
      }
      if (added) this._scheduleRender();
    });

    const endStroke = (e) => {
      if (!this._drawing || e.pointerId !== this._pointerId) return;
      this.el.releasePointerCapture?.(e.pointerId);
      const finished = this._drawing;
      this._drawing = null;
      this._pointerId = null;
      if (this.el.width && this.el.height && !this._inkDirty) {
        this._drawStroke(this.committedCtx, finished, this.el.width / this.cw, this.el.height / this.ch);
      } else {
        this._inkDirty = true;
      }
      this.render();
      this.onMutate?.();
    };
    this.el.addEventListener("pointerup", endStroke);
    this.el.addEventListener("pointercancel", endStroke);
  }

  undo() {
    this._cancelDrawing();
    const strokes = this.frames[this.activeIdx]?.strokes;
    if (!strokes || !strokes.length) return false;
    this.redoStacks[this.activeIdx].push(strokes.pop());
    this.invalidate(false, true); this.onMutate?.(); return true;
  }

  redo() {
    this._cancelDrawing();
    const redo = this.redoStacks[this.activeIdx];
    if (!redo || !redo.length) return false;
    this.frames[this.activeIdx].strokes.push(redo.pop());
    this.invalidate(false, true); this.onMutate?.(); return true;
  }

  addFrame(maxFrames, duplicate = false) {
    if (this.frames.length >= maxFrames) return false;
    this._cancelDrawing();
    const copy = duplicate ? this.frames[this.activeIdx].strokes.map((s) => ({ ...s, points: s.points.map((p) => [p[0], p[1]]) })) : [];
    this.frames.push({ strokes: copy }); this.redoStacks.push([]);
    this.activeIdx = this.frames.length - 1;
    this.invalidate(true, true); this.onMutate?.(); return true;
  }

  deleteFrame(idx) {
    if (this.frames.length <= 1 || idx < 0 || idx >= this.frames.length) return false;
    this._cancelDrawing();
    this.frames.splice(idx, 1); this.redoStacks.splice(idx, 1);
    this.activeIdx = Math.max(0, Math.min(this.activeIdx, this.frames.length - 1));
    this.invalidate(true, true); this.onMutate?.(); return true;
  }

  _drawStroke(ctx, st, sx, sy) {
    const pts = st.points;
    if (!pts || !pts.length) return;
    const scale = Math.min(sx, sy);
    ctx.save();
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    ctx.globalCompositeOperation = st.erase ? "destination-out" : "source-over";
    ctx.strokeStyle = st.erase ? "#000" : (PALETTE[st.channel] || PALETTE.base);
    ctx.fillStyle = ctx.strokeStyle;
    ctx.lineWidth = Math.max(1.5, (st.width || PEN_WIDTH) * scale);
    if (pts.length === 1) {
      ctx.beginPath();
      ctx.arc(pts[0][0] * sx, pts[0][1] * sy, ctx.lineWidth / 2, 0, Math.PI * 2);
      ctx.fill();
    } else {
      ctx.beginPath();
      ctx.moveTo(pts[0][0] * sx, pts[0][1] * sy);
      for (let i = 1; i < pts.length - 1; i++) {
        const mx = ((pts[i][0] + pts[i + 1][0]) * 0.5) * sx;
        const my = ((pts[i][1] + pts[i + 1][1]) * 0.5) * sy;
        ctx.quadraticCurveTo(pts[i][0] * sx, pts[i][1] * sy, mx, my);
      }
      const last = pts[pts.length - 1];
      ctx.lineTo(last[0] * sx, last[1] * sy);
      ctx.stroke();
    }
    ctx.restore();
  }

  _ensureCaches() {
    const w = this.el.width, h = this.el.height;
    if (!w || !h) return;
    const sx = w / this.cw, sy = h / this.ch;
    if (this._backdropDirty) {
      const b = this.backdropCtx;
      b.save();
      b.fillStyle = PAPER_BG;
      b.fillRect(0, 0, w, h);
      if (this.refImg) {
        const rScale = Math.min(w / this.refImg.width, h / this.refImg.height);
        const rw = this.refImg.width * rScale, rh = this.refImg.height * rScale;
        b.globalAlpha = 0.28;
        b.drawImage(this.refImg, (w - rw) / 2, (h - rh) / 2, rw, rh);
        b.globalAlpha = 1;
      }
      if (!this.playing && this.activeIdx > 0) {
        this.scratchCtx.clearRect(0, 0, w, h);
        for (const st of this.frames[this.activeIdx - 1].strokes) this._drawStroke(this.scratchCtx, st, sx, sy);
        b.globalAlpha = 0.22;
        b.drawImage(this.scratch, 0, 0);
        b.globalAlpha = 1;
      }
      b.restore();
      this._backdropDirty = false;
    }
    if (this._inkDirty) {
      this.committedCtx.clearRect(0, 0, w, h);
      const strokes = this.frames[this.activeIdx].strokes;
      const limit = this._drawing ? strokes.length - 1 : strokes.length;
      for (let i = 0; i < limit; i++) this._drawStroke(this.committedCtx, strokes[i], sx, sy);
      this._inkDirty = false;
    }
  }

  render() {
    const w = this.el.width, h = this.el.height;
    if (!w || !h) return;
    this._ensureCaches();
    const sx = w / this.cw, sy = h / this.ch;
    this.ctx.drawImage(this.backdrop, 0, 0);
    if (!this._drawing) {
      this.ctx.drawImage(this.committed, 0, 0);
      return;
    }
    if (!this._drawing.erase) {
      this.ctx.drawImage(this.committed, 0, 0);
      this._drawStroke(this.ctx, this._drawing, sx, sy);
    } else {
      this.scratchCtx.clearRect(0, 0, w, h);
      this.scratchCtx.drawImage(this.committed, 0, 0);
      this._drawStroke(this.scratchCtx, this._drawing, sx, sy);
      this.ctx.drawImage(this.scratch, 0, 0);
    }
  }
}
