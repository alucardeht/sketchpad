import { App, applyDocumentTheme, applyHostStyleVariables } from "@modelcontextprotocol/ext-apps";

const TOKEN_KEY = "sketchpad_standalone_token";

function parseStandaloneToken() {
  const hash = (window.location.hash || "").replace(/^#/, "");
  const params = new URLSearchParams(hash);
  let token = params.get("t") || "";
  if (token) {
    try { window.sessionStorage?.setItem(TOKEN_KEY, token); } catch {}
    if (window.history?.replaceState) {
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
    }
    return token;
  }
  try { token = window.sessionStorage?.getItem(TOKEN_KEY) || ""; } catch {}
  return token;
}

export function createBridge({ onInput, onResult, onHostChange }) {
  const standalone = window.__SKETCHPAD_STANDALONE__ || null;
  if (standalone) {
    const token = parseStandaloneToken();
    const hdrs = { "Content-Type": "application/json", "X-Sketchpad-Token": token };
    const reqJson = async (path, body = null) => {
      const res = await fetch(path, body ? { method: "POST", headers: hdrs, body: JSON.stringify(body) } : { headers: hdrs });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) return { isError: true, structuredContent: data };
      return { isError: false, structuredContent: data };
    };
    return {
      isStandalone: true,
      async connect() {
        const sid = standalone.sketch_id || new URLSearchParams(window.location.search).get("sid") || "";
        if (!sid) return false;
        const st = await reqJson(`/api/state?sid=${encodeURIComponent(sid)}`);
        if (!st.isError && st.structuredContent) onResult?.({ structuredContent: st.structuredContent });
        return !st.isError;
      },
      async callTool(name, args) {
        if (name === "_sketch_state") return reqJson(`/api/state?sid=${encodeURIComponent(args.sketch_id)}`);
        if (name === "_sketch_autosave") return reqJson("/api/autosave", args);
        if (name === "_sketch_submit") return reqJson("/api/submit", args);
        return { isError: true };
      },
      async notifyChat() {
        return "standalone";
      },
      async copySheetPng(sketchId) {
        if (!navigator.clipboard?.write || typeof ClipboardItem === "undefined") return false;
        const res = await fetch(`/api/sheet.png?sid=${encodeURIComponent(sketchId)}`, { headers: { "X-Sketchpad-Token": token } });
        if (!res.ok) return false;
        const blob = await res.blob();
        await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
        return true;
      },
    };
  }

  const app = new App({ name: "Sketchpad", version: "0.1.0" }, {});
  const applyHost = (ctx) => {
    if (!ctx) return;
    if (ctx.theme) applyDocumentTheme(ctx.theme);
    if (ctx.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
    onHostChange?.(ctx);
  };
  app.ontoolinput = (p) => onInput?.(p);
  app.ontoolresult = (r) => onResult?.(r);
  app.onhostcontextchanged = applyHost;

  return {
    isStandalone: false,
    async connect() {
      await app.connect();
      applyHost(app.getHostContext());
      return true;
    },
    async callTool(name, args) {
      return app.callServerTool({ name, arguments: args });
    },
    async notifyChat(promptText) {
      const caps = app.getHostCapabilities();
      if (caps?.message) {
        await app.sendMessage({ role: "user", content: [{ type: "text", text: promptText }] });
        return "sent";
      }
      if (caps?.updateModelContext) {
        await app.updateModelContext({ content: [{ type: "text", text: promptText }] });
        return "context";
      }
      return "saved";
    },
    async copySheetPng() {
      return false;
    },
  };
}
