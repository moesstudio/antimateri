const TOKEN_KEY = "antimateri_admin_token";

function getToken() {
  try {
    return localStorage.getItem(TOKEN_KEY) || sessionStorage.getItem(TOKEN_KEY) || "";
  } catch (_) {
    return sessionStorage.getItem(TOKEN_KEY) || "";
  }
}

function setToken(tok) {
  try {
    localStorage.setItem(TOKEN_KEY, tok);
  } catch (_) {}
  try {
    sessionStorage.setItem(TOKEN_KEY, tok);
  } catch (_) {}
}

async function tryAutoUnlock() {
  try {
    const res = await fetch("/api/auth/bootstrap", { cache: "no-store" });
    if (!res.ok) return false;
    const data = await res.json();
    if (data && data.auto_unlock && data.admin_token) {
      setToken(String(data.admin_token).trim());
      return true;
    }
  } catch (_) {}
  return false;
}

async function api(path, options = {}) {
  const { _retriedAutoUnlock, ...fetchOptions } = options;
  const headers = Object.assign({}, fetchOptions.headers || {}, {
    "X-Admin-Token": getToken(),
  });
  if (fetchOptions.body && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }
  const res = await fetch(path, Object.assign({}, fetchOptions, { headers }));
  if (res.status === 401) {
    if (!_retriedAutoUnlock && (await tryAutoUnlock())) {
      return api(path, Object.assign({}, fetchOptions, { _retriedAutoUnlock: true }));
    }
    document.getElementById("ide-auth-notice").classList.remove("hidden");
    throw new Error("Unauthorized");
  }
  if (!res.ok) {
    const txt = await res.text();
    throw new Error(txt || `HTTP ${res.status}`);
  }
  return res.json();
}

const state = {
  roots: [],
  currentRoot: "",
  expandedDirs: new Set(),
  tabs: new Map(), // path -> { path, name, content, savedContent, mtime, language, dirty }
  activePath: "",
  monacoReady: false,
  monacoEditor: null,
  suppressChange: false,
  pendingApproval: null,
};

function setSyncBadge(text, cls = "") {
  const el = document.getElementById("save-indicator");
  el.textContent = text;
  el.className = "sync-badge" + (cls ? ` ${cls}` : "");
}

function loadMonaco() {
  return new Promise((resolve) => {
    if (window.monaco && window.monaco.editor) {
      resolve(true);
      return;
    }
    const timeout = setTimeout(() => resolve(false), 6000);
    const loader = document.createElement("script");
    loader.src = "https://cdn.jsdelivr.net/npm/monaco-editor@0.52.2/min/vs/loader.js";
    loader.async = true;
    loader.onload = () => {
      try {
        window.require.config({
          paths: { vs: "https://cdn.jsdelivr.net/npm/monaco-editor@0.52.2/min/vs" },
        });
        window.require(["vs/editor/editor.main"], () => {
          clearTimeout(timeout);
          resolve(true);
        });
      } catch (_) {
        clearTimeout(timeout);
        resolve(false);
      }
    };
    loader.onerror = () => {
      clearTimeout(timeout);
      resolve(false);
    };
    document.head.appendChild(loader);
  });
}

async function ensureEditorInstance() {
  if (state.monacoEditor || state.monacoReady) return;
  const host = document.getElementById("monaco-host");
  const fb = document.getElementById("fallback-editor");
  const ok = await loadMonaco();
  if (ok && window.monaco?.editor) {
    state.monacoReady = true;
    state.monacoEditor = window.monaco.editor.create(host, {
      value: "",
      language: "plaintext",
      theme: "vs-dark",
      automaticLayout: true,
      minimap: { enabled: false },
      fontSize: 13,
      fontFamily: "ui-monospace, SF Mono, Menlo, Monaco, Consolas, monospace",
      scrollBeyondLastLine: false,
      padding: { top: 8, bottom: 8 },
    });
    state.monacoEditor.onDidChangeModelContent(() => {
      if (state.suppressChange || !state.activePath) return;
      const tab = state.tabs.get(state.activePath);
      if (!tab) return;
      tab.content = state.monacoEditor.getValue();
      tab.dirty = tab.content !== tab.savedContent;
      renderTabs();
      updateSaveButton();
    });
    state.monacoEditor.addCommand(window.monaco.KeyMod.CtrlCmd | window.monaco.KeyCode.KeyS, () => {
      saveActiveFile().catch(() => {});
    });
  } else {
    state.monacoReady = false;
    fb.addEventListener("input", () => {
      if (state.suppressChange || !state.activePath) return;
      const tab = state.tabs.get(state.activePath);
      if (!tab) return;
      tab.content = fb.value;
      tab.dirty = tab.content !== tab.savedContent;
      renderTabs();
      updateSaveButton();
    });
  }
}

function showEditorSurface() {
  document.getElementById("editor-empty").classList.add("hidden");
  if (state.monacoEditor) {
    document.getElementById("monaco-host").classList.remove("hidden");
    document.getElementById("fallback-editor").classList.add("hidden");
  } else {
    document.getElementById("fallback-editor").classList.remove("hidden");
    document.getElementById("monaco-host").classList.add("hidden");
  }
}

function updateSaveButton() {
  const btn = document.getElementById("save-file-btn");
  const tab = state.tabs.get(state.activePath);
  btn.disabled = !tab || !tab.dirty;
  if (tab && tab.dirty) setSyncBadge("Unsaved", "warn");
}

function renderTabs() {
  const bar = document.getElementById("editor-tabs");
  bar.innerHTML = "";
  for (const tab of state.tabs.values()) {
    const el = document.createElement("div");
    el.className = "etab" + (tab.path === state.activePath ? " active" : "");
    el.title = tab.path;
    el.onclick = () => activateTab(tab.path);

    const name = document.createElement("span");
    name.textContent = tab.name;
    el.appendChild(name);

    if (tab.dirty) {
      const dot = document.createElement("span");
      dot.className = "dirty-dot";
      dot.textContent = "•";
      el.appendChild(dot);
    }

    const closeBtn = document.createElement("button");
    closeBtn.className = "close-tab";
    closeBtn.type = "button";
    closeBtn.textContent = "×";
    closeBtn.onclick = (e) => {
      e.stopPropagation();
      closeTab(tab.path);
    };
    el.appendChild(closeBtn);
    bar.appendChild(el);
  }
}

function activateTab(path) {
  const tab = state.tabs.get(path);
  if (!tab) return;
  state.activePath = path;
  showEditorSurface();
  state.suppressChange = true;
  if (state.monacoEditor && window.monaco) {
    const model = state.monacoEditor.getModel();
    if (model) {
      window.monaco.editor.setModelLanguage(model, tab.language || "plaintext");
    }
    state.monacoEditor.setValue(tab.content);
  } else {
    document.getElementById("fallback-editor").value = tab.content;
  }
  state.suppressChange = false;
  document.getElementById("status-file").textContent = tab.path;
  document.getElementById("status-lang").textContent = tab.language || "plaintext";
  renderTabs();
  updateSaveButton();
  if (!tab.dirty) setSyncBadge("Saved", "ok");
}

function closeTab(path) {
  state.tabs.delete(path);
  if (state.activePath === path) {
    const next = Array.from(state.tabs.keys()).pop() || "";
    if (next) {
      activateTab(next);
    } else {
      state.activePath = "";
      document.getElementById("editor-empty").classList.remove("hidden");
      document.getElementById("monaco-host").classList.add("hidden");
      document.getElementById("fallback-editor").classList.add("hidden");
      document.getElementById("status-file").textContent = "No file open";
      document.getElementById("status-lang").textContent = "plaintext";
      setSyncBadge("Ready");
    }
  }
  renderTabs();
  updateSaveButton();
}

async function openFile(path) {
  if (state.tabs.has(path)) {
    activateTab(path);
    return;
  }
  try {
    await ensureEditorInstance();
    const data = await api(`/api/ide/file?path=${encodeURIComponent(path)}`);
    state.tabs.set(data.path, {
      path: data.path,
      name: data.name,
      content: data.content,
      savedContent: data.content,
      mtime: data.mtime,
      language: data.language || "plaintext",
      dirty: false,
    });
    activateTab(data.path);
  } catch (err) {
    setSyncBadge(`Error: ${err.message}`, "warn");
  }
}

async function saveActiveFile() {
  const tab = state.tabs.get(state.activePath);
  if (!tab) return;
  try {
    const res = await api("/api/ide/file", {
      method: "PUT",
      body: JSON.stringify({ path: tab.path, content: tab.content }),
    });
    tab.savedContent = tab.content;
    tab.mtime = res.mtime;
    tab.dirty = false;
    setSyncBadge("Saved", "ok");
    renderTabs();
    updateSaveButton();
    pollGit().catch(() => {});
  } catch (err) {
    setSyncBadge(`Save failed: ${err.message}`, "warn");
  }
}

async function renderTreeDir(dirPath, container, depth = 0) {
  const data = await api(`/api/ide/tree?path=${encodeURIComponent(dirPath)}`);
  for (const entry of data.entries || []) {
    const row = document.createElement("div");
    row.className = "tree-row" + (entry.path === state.activePath ? " active" : "");
    row.style.paddingLeft = `${10 + depth * 12}px`;
    row.title = entry.path;

    const badge = document.createElement("span");
    badge.className = "tree-badge " + (entry.is_dir ? "dir" : "file");
    badge.textContent = entry.is_dir
      ? state.expandedDirs.has(entry.path)
        ? "▾"
        : "▸"
      : "•";
    row.appendChild(badge);

    const name = document.createElement("span");
    name.className = "tree-name";
    name.textContent = entry.name;
    row.appendChild(name);

    container.appendChild(row);

    if (entry.is_dir) {
      row.onclick = () => {
        if (state.expandedDirs.has(entry.path)) {
          state.expandedDirs.delete(entry.path);
        } else {
          state.expandedDirs.add(entry.path);
        }
        refreshTree().catch(() => {});
      };
      if (state.expandedDirs.has(entry.path)) {
        await renderTreeDir(entry.path, container, depth + 1);
      }
    } else {
      row.onclick = () => openFile(entry.path);
    }
  }
}

async function refreshTree() {
  if (!state.currentRoot) return;
  const pane = document.getElementById("file-tree");
  pane.innerHTML = "";
  await renderTreeDir(state.currentRoot, pane, 0);
}

async function pollGit() {
  if (!state.currentRoot) return;
  try {
    const data = await api(`/api/ide/git?path=${encodeURIComponent(state.currentRoot)}`);
    document.getElementById("status-branch").textContent = data.is_repo
      ? `branch: ${data.branch || "HEAD"}`
      : "no git repo";
    const changes = data.changes || [];
    document.getElementById("changes-count").textContent = String(changes.length);
    const pane = document.getElementById("git-changes");
    pane.innerHTML = "";
    if (!changes.length) {
      const empty = document.createElement("div");
      empty.className = "tree-row";
      empty.textContent = data.is_repo ? "Clean working tree" : "Not a git repository";
      pane.appendChild(empty);
      return;
    }
    for (const ch of changes) {
      const row = document.createElement("div");
      row.className = "tree-row";
      row.title = ch.full_path;
      const b = document.createElement("span");
      b.className = "tree-badge";
      b.textContent = ch.status;
      const nm = document.createElement("span");
      nm.className = "tree-name";
      nm.textContent = ch.file;
      row.appendChild(b);
      row.appendChild(nm);
      row.onclick = () => openFile(ch.full_path);
      pane.appendChild(row);
    }
  } catch (_) {}
}

async function pollLive() {
  if (!getToken()) return;
  try {
    const appr = await api("/api/approvals");
    const pending = appr.pending || [];
    document.getElementById("status-approvals").textContent = `Approvals: ${pending.length}`;
    const bar = document.getElementById("ide-approval-bar");
    if (pending.length) {
      const first = pending[0];
      state.pendingApproval = first;
      document.getElementById("approval-tool").textContent = first.tool;
      document.getElementById("approval-args").textContent = JSON.stringify(first.args);
      bar.classList.remove("hidden");
    } else {
      state.pendingApproval = null;
      bar.classList.add("hidden");
    }
  } catch (_) {}

  // Auto-reload active file if Gemini edited it on disk
  const tab = state.tabs.get(state.activePath);
  if (tab && !tab.dirty) {
    try {
      const fresh = await api(`/api/ide/file?path=${encodeURIComponent(tab.path)}`);
      if (fresh.mtime !== tab.mtime) {
        tab.content = fresh.content;
        tab.savedContent = fresh.content;
        tab.mtime = fresh.mtime;
        state.suppressChange = true;
        if (state.monacoEditor) {
          state.monacoEditor.setValue(fresh.content);
        } else {
          document.getElementById("fallback-editor").value = fresh.content;
        }
        state.suppressChange = false;
        setSyncBadge("Updated by Gemini", "ok");
        pollGit().catch(() => {});
      }
    } catch (_) {}
  }
}

async function initIde() {
  const rootsData = await api("/api/ide/roots");
  state.roots = rootsData.roots || [];
  const select = document.getElementById("ws-select");
  select.innerHTML = "";
  for (const r of state.roots) {
    const opt = document.createElement("option");
    opt.value = r.path;
    opt.textContent = r.name;
    opt.title = r.path;
    select.appendChild(opt);
  }
  if (state.roots.length) {
    state.currentRoot = state.roots[0].path;
    await refreshTree();
    await pollGit();
  }
  document.getElementById("ide-auth-notice").classList.add("hidden");
}

document.getElementById("ws-select").addEventListener("change", async (e) => {
  state.currentRoot = e.target.value;
  state.expandedDirs.clear();
  await refreshTree();
  await pollGit();
});

document.getElementById("refresh-tree-btn").addEventListener("click", () => {
  refreshTree().catch(() => {});
  pollGit().catch(() => {});
});

document.getElementById("new-file-btn").addEventListener("click", async () => {
  if (!state.currentRoot) return;
  const rel = window.prompt("New file path (relative to workspace):");
  if (!rel || !rel.trim()) return;
  const sep = state.currentRoot.includes("\\") ? "\\" : "/";
  const full = `${state.currentRoot}${sep}${rel.trim()}`;
  await api("/api/ide/file", {
    method: "POST",
    body: JSON.stringify({ path: full, is_dir: false }),
  });
  await refreshTree();
  await openFile(full);
});

document.getElementById("new-dir-btn").addEventListener("click", async () => {
  if (!state.currentRoot) return;
  const rel = window.prompt("New folder path (relative to workspace):");
  if (!rel || !rel.trim()) return;
  const sep = state.currentRoot.includes("\\") ? "\\" : "/";
  const full = `${state.currentRoot}${sep}${rel.trim()}`;
  await api("/api/ide/file", {
    method: "POST",
    body: JSON.stringify({ path: full, is_dir: true }),
  });
  await refreshTree();
});

document.getElementById("tab-explorer-btn").addEventListener("click", () => {
  document.getElementById("tab-explorer-btn").classList.add("active");
  document.getElementById("tab-changes-btn").classList.remove("active");
  document.getElementById("file-tree").classList.remove("hidden");
  document.getElementById("git-changes").classList.add("hidden");
});

document.getElementById("tab-changes-btn").addEventListener("click", () => {
  document.getElementById("tab-changes-btn").classList.add("active");
  document.getElementById("tab-explorer-btn").classList.remove("active");
  document.getElementById("git-changes").classList.remove("hidden");
  document.getElementById("file-tree").classList.add("hidden");
  pollGit().catch(() => {});
});

document.getElementById("open-memory-btn").addEventListener("click", async () => {
  if (!state.currentRoot) return;
  const mem = await api(`/api/ide/memory?path=${encodeURIComponent(state.currentRoot)}`);
  if (mem.exists) {
    await openFile(mem.path);
  } else {
    setSyncBadge("No .antimateri/MEMORY.md yet", "warn");
  }
});

document.getElementById("save-file-btn").addEventListener("click", () => {
  saveActiveFile().catch(() => {});
});

document.getElementById("approval-approve-btn").addEventListener("click", async () => {
  if (!state.pendingApproval) return;
  await api(`/api/approvals/${state.pendingApproval.id}/approve`, { method: "POST" });
  await pollLive();
});

document.getElementById("approval-deny-btn").addEventListener("click", async () => {
  if (!state.pendingApproval) return;
  await api(`/api/approvals/${state.pendingApproval.id}/deny`, { method: "POST" });
  await pollLive();
});

document.getElementById("ide-login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  setToken(document.getElementById("ide-token-input").value.trim());
  try {
    await initIde();
  } catch (_) {}
});

window.addEventListener("keydown", (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "s") {
    e.preventDefault();
    saveActiveFile().catch(() => {});
  }
});

window.addEventListener("DOMContentLoaded", async () => {
  const hash = window.location.hash || "";
  if (hash.startsWith("#token=")) {
    const token = decodeURIComponent(hash.slice(7)).trim();
    if (token) {
      setToken(token);
      history.replaceState(null, "", "/ide");
    }
  }
  if (!getToken()) {
    await tryAutoUnlock();
  }
  if (!getToken()) {
    document.getElementById("ide-auth-notice").classList.remove("hidden");
    return;
  }
  try {
    await initIde();
  } catch (_) {}
});

setInterval(pollLive, 2500);
setInterval(pollGit, 6000);
