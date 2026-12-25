const invoke = window.__TAURI__?.core?.invoke;

if (/Mac/i.test(navigator.platform || navigator.userAgent || "")) {
  document.body.classList.add("platform-macos");
}

function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  setTimeout(() => {
    if (el.textContent === msg) el.textContent = "";
  }, 2200);
}

document.getElementById("reload-gemini-btn").addEventListener("click", async () => {
  if (!invoke) return;
  await invoke("reload_gemini");
  showToast("Gemini reloaded");
});

document.getElementById("copy-url-btn").addEventListener("click", async () => {
  if (!invoke) return;
  const url = await invoke("copy_mcp_url");
  showToast(url ? "MCP URL copied" : "No public URL yet");
});

document.getElementById("copy-token-btn").addEventListener("click", async () => {
  if (!invoke) return;
  await invoke("copy_secret_token");
  showToast("Secret token copied");
});

document.getElementById("toggle-panel-btn").addEventListener("click", async () => {
  if (!invoke) return;
  const visible = await invoke("toggle_control_panel");
  const btn = document.getElementById("toggle-panel-btn");
  btn.textContent = visible ? "Hide Control Panel" : "Show Control Panel";
});

async function switchWorkspaceMode(mode) {
  if (!invoke) return;
  const res = await invoke("set_workspace_mode", { mode });
  document.getElementById("mode-chat-btn")?.classList.toggle("active", res.mode === "chat");
  document.getElementById("mode-ide-btn")?.classList.toggle("active", res.mode === "ide");
  const panelBtn = document.getElementById("toggle-panel-btn");
  if (panelBtn) {
    panelBtn.textContent = res.panel_visible ? "Hide Control Panel" : "Show Control Panel";
  }
  showToast(res.mode === "ide" ? "IDE Mode" : "Chat Mode");
}

document.getElementById("mode-chat-btn")?.addEventListener("click", () => {
  switchWorkspaceMode("chat");
});

document.getElementById("mode-ide-btn")?.addEventListener("click", () => {
  switchWorkspaceMode("ide");
});
