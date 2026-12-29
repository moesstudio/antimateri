const TOKEN_KEY = "antimateri_admin_token";

function getToken() {
  try {
    return localStorage.getItem(TOKEN_KEY) || sessionStorage.getItem(TOKEN_KEY) || "";
  } catch (_) {
    return sessionStorage.getItem(TOKEN_KEY) || "";
  }
}

function setToken(token) {
  try {
    localStorage.setItem(TOKEN_KEY, token);
  } catch (_) {}
  try {
    sessionStorage.setItem(TOKEN_KEY, token);
  } catch (_) {}
}

function clearToken() {
  try {
    localStorage.removeItem(TOKEN_KEY);
  } catch (_) {}
  try {
    sessionStorage.removeItem(TOKEN_KEY);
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

async function copyText(text) {
  if (navigator.clipboard && window.isSecureContext) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (_) {}
  }
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.setAttribute("readonly", "");
  ta.style.position = "fixed";
  ta.style.top = "-9999px";
  ta.style.opacity = "0";
  document.body.appendChild(ta);
  ta.select();
  let ok = false;
  try {
    ok = document.execCommand("copy");
  } catch (_) {
    ok = false;
  } finally {
    document.body.removeChild(ta);
  }
  return ok;
}

async function openExternalUrl(url) {
  const host = (window.location.hostname || "").toLowerCase();
  const isLocal = host === "127.0.0.1" || host === "localhost" || host === "::1" || host === "[::1]";
  if (!isLocal) {
    window.open(url, "_blank", "noopener,noreferrer");
    return;
  }
  try {
    await api("/api/open-url", {
      method: "POST",
      body: JSON.stringify({ url }),
    });
  } catch (_) {
    window.open(url, "_blank", "noopener,noreferrer");
  }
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
    showLogin("Invalid or missing admin token.");
    throw new Error("Unauthorized");
  }
  if (!res.ok) {
    const msg = await res.text();
    throw new Error(msg || `HTTP ${res.status}`);
  }
  return res.json();
}

function showLogin(errorMsg = "") {
  document.getElementById("login-modal").classList.remove("hidden");
  const errEl = document.getElementById("login-error");
  if (errorMsg) {
    errEl.textContent = errorMsg;
    errEl.classList.remove("hidden");
  } else {
    errEl.classList.add("hidden");
  }
}

function hideLogin() {
  document.getElementById("login-modal").classList.add("hidden");
}

function renderStatus(data) {
  document.getElementById("version-badge").textContent = `v${data.version}`;
  document.getElementById("mcp-url").textContent = data.mcp_url;
  document.getElementById("auth-mode-label").textContent = `Auth: ${data.auth_mode} | Scope: ${data.access_scope}`;
  document.getElementById("tunnel-mode").textContent = `${data.tunnel.mode} (${data.tunnel.active ? "active" : "local"})`;
  document.getElementById("tunnel-message").textContent = data.tunnel.message;
  const actionBtn = document.getElementById("tunnel-action-btn");
  if (actionBtn) {
    if (data.tunnel.action_url) {
      actionBtn.dataset.url = data.tunnel.action_url;
      actionBtn.textContent = data.tunnel.action_label || "Enable Tailscale Funnel (1x)";
      actionBtn.classList.remove("hidden");
    } else {
      actionBtn.dataset.url = "";
      actionBtn.classList.add("hidden");
    }
  }
  document.querySelectorAll("[data-tunnel]").forEach((btn) => {
    btn.classList.toggle("primary", btn.getAttribute("data-tunnel") === data.tunnel.mode);
  });
  const sysOs = data.system.os || "Host";
  const hostLabelEl = document.getElementById("host-card-label");
  if (hostLabelEl) {
    if (sysOs === "Darwin") hostLabelEl.textContent = "macOS Host";
    else if (sysOs === "Windows") hostLabelEl.textContent = "Windows Host";
    else if (sysOs === "Linux") hostLabelEl.textContent = "Linux Host";
    else hostLabelEl.textContent = "Host Machine";
  }
  document.getElementById("host-name").textContent = data.system.hostname || sysOs;
  let osLabel = sysOs;
  if (data.system.macos) {
    osLabel = `${data.system.macos.ProductName || "macOS"} ${data.system.macos.ProductVersion || ""}`.trim();
  } else if (data.system.windows_release) {
    osLabel = data.system.windows_release;
  } else if (data.system.linux_distro) {
    osLabel = data.system.linux_distro;
  }
  const archLabel = data.system.architecture ? ` (${data.system.architecture})` : "";
  const ramLabel = data.system.memory_gb ? ` · ${Math.round(data.system.memory_gb)} GB RAM` : "";
  document.getElementById("os-info").textContent = `${osLabel}${archLabel}${ramLabel}`;
}

let updatePollTimer = null;
let manualUpdateCheck = false;
let autoUpdateEnabled = true;

function renderAutoUpdateButton(enabled) {
  autoUpdateEnabled = Boolean(enabled);
  const btn = document.getElementById("autoupdate-btn");
  if (!btn) return;
  btn.dataset.enabled = autoUpdateEnabled ? "true" : "false";
  btn.textContent = `Auto-Update: ${autoUpdateEnabled ? "ON" : "OFF"}`;
  btn.classList.toggle("approve", autoUpdateEnabled);
}

function stopUpdatePolling() {
  if (updatePollTimer) {
    clearInterval(updatePollTimer);
    updatePollTimer = null;
  }
}

function startUpdatePolling() {
  if (updatePollTimer) return;
  updatePollTimer = setInterval(async () => {
    try {
      const upd = await api("/api/update/status");
      renderUpdate(upd);
      if (upd.status !== "downloading" && upd.status !== "installing") {
        stopUpdatePolling();
      }
    } catch (_) {
      stopUpdatePolling();
    }
  }, 1000);
}

function renderUpdate(upd) {
  const banner = document.getElementById("update-banner");
  const titleEl = document.getElementById("update-title");
  const badgeEl = document.getElementById("update-status-badge");
  const msgEl = document.getElementById("update-message");
  const progWrap = document.getElementById("update-progress-wrap");
  const progBar = document.getElementById("update-progress-bar");
  const installBtn = document.getElementById("install-update-btn");
  const notesBtn = document.getElementById("release-notes-btn");
  if (!banner || !upd) return;

  const status = upd.status || "idle";
  const shouldShow =
    upd.update_available ||
    status === "downloading" ||
    status === "installing" ||
    status === "ready" ||
    (manualUpdateCheck && (status === "up_to_date" || status === "error" || status === "checking"));

  banner.classList.toggle("hidden", !shouldShow);
  if (!shouldShow) return;

  badgeEl.textContent = status.replace(/_/g, " ");
  if (upd.update_available) {
    titleEl.textContent = `Update Available: v${upd.latest_version}`;
  } else if (status === "up_to_date") {
    titleEl.textContent = "Up to Date";
  } else if (status === "error") {
    titleEl.textContent = "Update Status";
  } else {
    titleEl.textContent = "Checking for Updates";
  }
  msgEl.textContent = upd.message || "";

  const showProgress = status === "downloading" || status === "installing";
  progWrap.classList.toggle("hidden", !showProgress);
  progBar.style.width = `${Math.max(0, Math.min(100, Number(upd.progress_percent) || 0))}%`;

  const canInstall =
    Boolean(upd.update_available && upd.download_url) &&
    status !== "downloading" &&
    status !== "installing" &&
    status !== "ready";
  installBtn.classList.toggle("hidden", !canInstall);
  installBtn.disabled = false;

  if (upd.release_url && upd.release_url.startsWith("https://")) {
    notesBtn.dataset.url = upd.release_url;
    notesBtn.classList.toggle("hidden", !upd.update_available && status !== "error");
  } else {
    notesBtn.classList.add("hidden");
  }

  if (showProgress) {
    startUpdatePolling();
  }
}

function renderConfig(cfg) {
  document.getElementById("access-scope").value = cfg.access_scope;
  document.getElementById("auth-mode").value = cfg.auth.mode;
  document.getElementById("allowed-paths").value = (cfg.allowed_paths || []).join("\n");
  renderAutoUpdateButton(cfg.auto_update !== false);
  const tunnelCfg = cfg.tunnel || {};
  const cfHostEl = document.getElementById("cf-hostname");
  const cfTokEl = document.getElementById("cf-token");
  const ngDomEl = document.getElementById("ngrok-domain");
  const ngTokEl = document.getElementById("ngrok-token");
  if (cfHostEl && document.activeElement !== cfHostEl) {
    cfHostEl.value = tunnelCfg.cloudflare_hostname || "";
  }
  if (cfTokEl) {
    cfTokEl.placeholder = tunnelCfg.has_cloudflare_token
      ? "Saved (leave blank to keep)"
      : "Paste token from Cloudflare Zero Trust";
  }
  if (ngDomEl && document.activeElement !== ngDomEl) {
    ngDomEl.value = tunnelCfg.ngrok_domain || "";
  }
  if (ngTokEl) {
    ngTokEl.placeholder = tunnelCfg.has_ngrok_authtoken
      ? "Saved (leave blank to keep)"
      : "Paste authtoken from ngrok dashboard";
  }

  const tbody = document.querySelector("#policies-table tbody");
  tbody.innerHTML = "";
  const tools = Object.keys(cfg.tool_policies || {}).sort();
  for (const tool of tools) {
    const tr = document.createElement("tr");
    const tdName = document.createElement("td");
    tdName.textContent = tool;

    const tdSelect = document.createElement("td");
    const sel = document.createElement("select");
    for (const optVal of ["allow", "ask", "deny"]) {
      const opt = document.createElement("option");
      opt.value = optVal;
      opt.textContent = optVal;
      if (cfg.tool_policies[tool] === optVal) opt.selected = true;
      sel.appendChild(opt);
    }
    sel.addEventListener("change", async () => {
      await api("/api/config", {
        method: "PUT",
        body: JSON.stringify({ tool_policies: { [tool]: sel.value } }),
      });
    });
    tdSelect.appendChild(sel);
    tr.appendChild(tdName);
    tr.appendChild(tdSelect);
    tbody.appendChild(tr);
  }
}

function renderApprovals(items) {
  document.getElementById("pending-count").textContent = String(items.length);
  const container = document.getElementById("approvals-list");
  if (!items.length) {
    container.innerHTML = '<p class="muted">No pending approval requests.</p>';
    return;
  }
  container.innerHTML = "";
  for (const item of items) {
    const div = document.createElement("div");
    div.className = "approval-item";

    const info = document.createElement("div");
    const title = document.createElement("strong");
    title.textContent = item.tool;
    const args = document.createElement("div");
    args.className = "muted";
    args.textContent = JSON.stringify(item.args);
    info.appendChild(title);
    info.appendChild(args);

    const actions = document.createElement("div");
    actions.className = "approval-actions";

    const btnApprove = document.createElement("button");
    btnApprove.className = "btn approve";
    btnApprove.textContent = "Approve";
    btnApprove.onclick = async () => {
      await api(`/api/approvals/${item.id}/approve`, { method: "POST" });
      await pollLive();
    };

    const btnDeny = document.createElement("button");
    btnDeny.className = "btn deny";
    btnDeny.textContent = "Deny";
    btnDeny.onclick = async () => {
      await api(`/api/approvals/${item.id}/deny`, { method: "POST" });
      await pollLive();
    };

    actions.appendChild(btnApprove);
    actions.appendChild(btnDeny);
    div.appendChild(info);
    div.appendChild(actions);
    container.appendChild(div);
  }
}

function renderContext(ctxData) {
  const memEl = document.getElementById("memory-editor");
  const rulesEl = document.getElementById("rules-editor");
  if (document.activeElement !== memEl) memEl.value = ctxData.memory || "";
  if (document.activeElement !== rulesEl) rulesEl.value = ctxData.rules || "";
}

function renderSchedules(tasks) {
  const tbody = document.querySelector("#schedules-table tbody");
  tbody.innerHTML = "";
  for (const task of tasks) {
    const tr = document.createElement("tr");
    const tdName = document.createElement("td");
    tdName.textContent = `${task.name} (${task.command})`;

    const tdInt = document.createElement("td");
    tdInt.textContent = `${task.interval_seconds}s`;

    const tdStatus = document.createElement("td");
    tdStatus.textContent = task.enabled ? task.last_status : "paused";

    const tdAct = document.createElement("td");
    const btnToggle = document.createElement("button");
    btnToggle.className = "btn small";
    btnToggle.textContent = task.enabled ? "Pause" : "Resume";
    btnToggle.onclick = async () => {
      await api(`/api/schedules/${task.id}`, {
        method: "PATCH",
        body: JSON.stringify({ enabled: !task.enabled }),
      });
      await loadAll();
    };

    const btnDel = document.createElement("button");
    btnDel.className = "btn small deny";
    btnDel.textContent = "Del";
    btnDel.onclick = async () => {
      await api(`/api/schedules/${task.id}`, { method: "DELETE" });
      await loadAll();
    };

    tdAct.appendChild(btnToggle);
    tdAct.appendChild(btnDel);
    tr.appendChild(tdName);
    tr.appendChild(tdInt);
    tr.appendChild(tdStatus);
    tr.appendChild(tdAct);
    tbody.appendChild(tr);
  }
}

function renderBridges(bridges) {
  const tbody = document.querySelector("#bridges-table tbody");
  tbody.innerHTML = "";
  for (const b of bridges) {
    const tr = document.createElement("tr");
    const tdName = document.createElement("td");
    tdName.textContent = b.name;

    const tdTr = document.createElement("td");
    tdTr.textContent = b.transport;

    const tdTarget = document.createElement("td");
    tdTarget.textContent = b.transport === "http" ? b.url : `${b.command} ${(b.args || []).join(" ")}`.trim();

    const tdAct = document.createElement("td");
    const btnDel = document.createElement("button");
    btnDel.className = "btn small deny";
    btnDel.textContent = "Del";
    btnDel.onclick = async () => {
      await api(`/api/bridges/${encodeURIComponent(b.name)}`, { method: "DELETE" });
      await loadAll();
    };
    tdAct.appendChild(btnDel);

    tr.appendChild(tdName);
    tr.appendChild(tdTr);
    tr.appendChild(tdTarget);
    tr.appendChild(tdAct);
    tbody.appendChild(tr);
  }
}

function renderLogs(logs) {
  const tbody = document.querySelector("#logs-table tbody");
  tbody.innerHTML = "";
  for (const log of logs) {
    const tr = document.createElement("tr");
    const cells = [
      new Date(log.timestamp).toLocaleTimeString(),
      log.tool,
      log.decision,
      log.status,
      `${log.duration_ms} ms`,
      JSON.stringify(log.args),
    ];
    for (const val of cells) {
      const td = document.createElement("td");
      td.textContent = val;
      tr.appendChild(td);
    }
    tbody.appendChild(tr);
  }
}

function renderTokens(summary) {
  const total = summary?.total_tokens ?? 0;
  document.getElementById("token-total-badge").textContent = `${total} tokens`;
  document.getElementById("tok-calls").textContent = String(summary?.total_calls ?? 0);
  document.getElementById("tok-in").textContent = String(summary?.total_input_tokens ?? 0);
  document.getElementById("tok-out").textContent = String(summary?.total_output_tokens ?? 0);

  const tbody = document.querySelector("#tokens-table tbody");
  tbody.innerHTML = "";
  for (const row of summary?.by_tool || []) {
    const tr = document.createElement("tr");
    for (const val of [row.tool, row.calls, row.input_tokens, row.output_tokens, row.total_tokens]) {
      const td = document.createElement("td");
      td.textContent = String(val);
      tr.appendChild(td);
    }
    tbody.appendChild(tr);
  }
}

function renderSkills(skills) {
  const tbody = document.querySelector("#skills-table tbody");
  tbody.innerHTML = "";
  for (const sk of skills) {
    const tr = document.createElement("tr");
    const tdName = document.createElement("td");
    tdName.textContent = sk.slug;

    const tdSrc = document.createElement("td");
    tdSrc.textContent = sk.source;

    const tdAct = document.createElement("td");
    const btnOpen = document.createElement("button");
    btnOpen.className = "btn small";
    btnOpen.type = "button";
    btnOpen.textContent = "Edit";
    btnOpen.onclick = async () => {
      const full = await api(`/api/skills/${encodeURIComponent(sk.slug)}`);
      document.getElementById("skill-name").value = full.slug;
      document.getElementById("skill-content").value = full.content || "";
    };
    tdAct.appendChild(btnOpen);

    if (sk.source === "local") {
      const btnDel = document.createElement("button");
      btnDel.className = "btn small deny";
      btnDel.type = "button";
      btnDel.textContent = "Del";
      btnDel.onclick = async () => {
        await api(`/api/skills/${encodeURIComponent(sk.slug)}`, { method: "DELETE" });
        await loadAll();
      };
      tdAct.appendChild(btnDel);
    }

    tr.appendChild(tdName);
    tr.appendChild(tdSrc);
    tr.appendChild(tdAct);
    tbody.appendChild(tr);
  }
}

function renderAutostart(data) {
  const btn = document.getElementById("autostart-btn");
  const enabled = Boolean(data && data.enabled);
  btn.dataset.enabled = enabled ? "true" : "false";
  btn.textContent = `Autostart on Login: ${enabled ? "ON" : "OFF"}`;
  btn.classList.toggle("approve", enabled);
}

async function loadAll() {
  const [status, cfg, approvals, logs, ctxData, schedData, bridgeData, autoData, tokData, skillData] = await Promise.all([
    api("/api/status"),
    api("/api/config"),
    api("/api/approvals"),
    api("/api/logs?limit=50"),
    api("/api/context"),
    api("/api/schedules"),
    api("/api/bridges"),
    api("/api/autostart"),
    api("/api/tokens"),
    api("/api/skills"),
  ]);
  renderStatus(status);
  renderConfig(cfg);
  renderApprovals(approvals.pending || []);
  renderLogs(logs.logs || []);
  renderContext(ctxData);
  renderSchedules(schedData.tasks || []);
  renderBridges(bridgeData.bridges || []);
  renderAutostart(autoData);
  renderTokens(tokData);
  renderSkills(skillData.skills || []);
}

async function pollLive() {
  if (!getToken()) return;
  try {
    const [approvals, logs, tokData] = await Promise.all([
      api("/api/approvals"),
      api("/api/logs?limit=50"),
      api("/api/tokens"),
    ]);
    renderApprovals(approvals.pending || []);
    renderLogs(logs.logs || []);
    renderTokens(tokData);
  } catch (_) {}
}

document.getElementById("login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const token = document.getElementById("admin-token-input").value.trim();
  setToken(token);
  try {
    await loadAll();
    hideLogin();
  } catch (_) {}
});

document.getElementById("logout-btn")?.addEventListener("click", () => {
  clearToken();
  showLogin();
});

document.getElementById("refresh-btn").addEventListener("click", () => {
  loadAll().catch(() => {});
});

document.getElementById("check-update-btn")?.addEventListener("click", async () => {
  const btn = document.getElementById("check-update-btn");
  manualUpdateCheck = true;
  btn.disabled = true;
  btn.textContent = "Checking...";
  try {
    const upd = await api("/api/update/check", { method: "POST" });
    renderUpdate(upd);
  } catch (err) {
    renderUpdate({ status: "error", update_available: false, message: String(err.message || err) });
  } finally {
    btn.disabled = false;
    btn.textContent = "Check Update";
  }
});

document.getElementById("install-update-btn")?.addEventListener("click", async () => {
  const btn = document.getElementById("install-update-btn");
  btn.disabled = true;
  try {
    const upd = await api("/api/update/install", { method: "POST" });
    renderUpdate(upd);
    if (upd.status === "downloading" || upd.status === "installing") {
      startUpdatePolling();
    }
  } catch (err) {
    btn.disabled = false;
    renderUpdate({ status: "error", update_available: true, message: String(err.message || err) });
  }
});

document.getElementById("release-notes-btn")?.addEventListener("click", async (e) => {
  const url = e.currentTarget.dataset.url || "";
  if (!url) return;
  await openExternalUrl(url);
});

document.getElementById("tunnel-action-btn")?.addEventListener("click", async (e) => {
  const url = e.currentTarget.dataset.url || "";
  if (!url) return;
  const label = e.currentTarget.textContent || "";
  if (label.includes("ngrok")) {
    document.getElementById("tunnel-message").textContent = "Opening ngrok download page in your browser...";
  } else if (label.includes("Download")) {
    document.getElementById("tunnel-message").textContent = "Opening Tailscale download page in your browser...";
  } else {
    document.getElementById("tunnel-message").textContent = "Opening Tailscale approval in your browser...";
  }
  await openExternalUrl(url);
});

document.getElementById("autostart-btn").addEventListener("click", async () => {
  const btn = document.getElementById("autostart-btn");
  const next = btn.dataset.enabled !== "true";
  const res = await api("/api/autostart", {
    method: "POST",
    body: JSON.stringify({ enabled: next }),
  });
  renderAutostart(res);
});

document.getElementById("autoupdate-btn")?.addEventListener("click", async () => {
  const next = !autoUpdateEnabled;
  const cfg = await api("/api/config", {
    method: "PUT",
    body: JSON.stringify({ auto_update: next }),
  });
  renderAutoUpdateButton(cfg.auto_update !== false);
});

document.getElementById("browser-login-btn")?.addEventListener("click", async () => {
  const btn = document.getElementById("browser-login-btn");
  const statusEl = document.getElementById("browser-login-status");
  btn.disabled = true;
  if (statusEl) statusEl.textContent = "Opening native browser for Google login...";
  try {
    const res = await api("/api/browser/login", {
      method: "POST",
      body: JSON.stringify({ url: "https://accounts.google.com", browser: "auto" }),
    });
    if (statusEl) statusEl.textContent = res.message || "Native browser opened.";
  } catch (err) {
    if (statusEl) statusEl.textContent = String(err.message || err);
  } finally {
    btn.disabled = false;
  }
});

document.getElementById("copy-url-btn").addEventListener("click", async () => {
  const btn = document.getElementById("copy-url-btn");
  const url = document.getElementById("mcp-url").textContent;
  const ok = await copyText(url);
  if (btn) {
    const prev = btn.textContent;
    btn.textContent = ok ? "Copied!" : "Copy failed";
    setTimeout(() => (btn.textContent = prev), 1500);
  }
});

document.getElementById("quick-copy-url-btn").addEventListener("click", async () => {
  const url = document.getElementById("mcp-url").textContent;
  const ok = await copyText(url);
  const el = document.getElementById("quick-copy-status");
  el.textContent = ok ? "MCP URL copied!" : "Copy failed — select URL manually.";
  setTimeout(() => (el.textContent = ""), 2000);
});

document.getElementById("copy-secret-btn").addEventListener("click", async () => {
  const data = await api("/api/secret-token");
  const ok = await copyText(data.secret_token || "");
  const el = document.getElementById("quick-copy-status");
  el.textContent = ok ? "Secret Token copied!" : "Copy failed — check secret-token.txt.";
  setTimeout(() => (el.textContent = ""), 2000);
});

document.querySelectorAll("[data-tunnel]").forEach((btn) => {
  btn.addEventListener("click", async () => {
    const mode = btn.getAttribute("data-tunnel");
    const details = document.getElementById("permanent-tunnel-details");
    if (mode === "cloudflare_named") {
      const host = (document.getElementById("cf-hostname")?.value || "").trim();
      if (!host) {
        if (details) details.open = true;
        document.getElementById("tunnel-message").textContent = "Enter your Cloudflare Public Hostname and Tunnel Token below.";
        document.getElementById("cf-hostname")?.focus();
        return;
      }
    }
    if (mode === "ngrok") {
      const dom = (document.getElementById("ngrok-domain")?.value || "").trim();
      if (!dom) {
        if (details) details.open = true;
        document.getElementById("tunnel-message").textContent = "Enter your ngrok Free Static Domain and Authtoken below.";
        document.getElementById("ngrok-domain")?.focus();
        return;
      }
    }
    document.getElementById("tunnel-message").textContent = `Switching to ${mode}...`;
    await api("/api/tunnel/start", {
      method: "POST",
      body: JSON.stringify({ mode }),
    });
    await loadAll();
  });
});

document.getElementById("save-cf-named-btn")?.addEventListener("click", async () => {
  const cloudflare_hostname = (document.getElementById("cf-hostname")?.value || "").trim();
  const cloudflare_token = (document.getElementById("cf-token")?.value || "").trim();
  document.getElementById("tunnel-message").textContent = "Connecting Cloudflare Permanent Tunnel...";
  await api("/api/tunnel/start", {
    method: "POST",
    body: JSON.stringify({
      mode: "cloudflare_named",
      cloudflare_hostname,
      cloudflare_token: cloudflare_token || null,
    }),
  });
  const tokEl = document.getElementById("cf-token");
  if (tokEl) tokEl.value = "";
  await loadAll();
});

document.getElementById("save-ngrok-btn")?.addEventListener("click", async () => {
  const ngrok_domain = (document.getElementById("ngrok-domain")?.value || "").trim();
  const ngrok_authtoken = (document.getElementById("ngrok-token")?.value || "").trim();
  document.getElementById("tunnel-message").textContent = "Connecting ngrok Permanent Domain...";
  await api("/api/tunnel/start", {
    method: "POST",
    body: JSON.stringify({
      mode: "ngrok",
      ngrok_domain,
      ngrok_authtoken: ngrok_authtoken || null,
    }),
  });
  const tokEl = document.getElementById("ngrok-token");
  if (tokEl) tokEl.value = "";
  await loadAll();
});

document.getElementById("save-scope-btn").addEventListener("click", async () => {
  const access_scope = document.getElementById("access-scope").value;
  const auth_mode = document.getElementById("auth-mode").value;
  const allowed_paths = document
    .getElementById("allowed-paths")
    .value.split("\n")
    .map((s) => s.trim())
    .filter(Boolean);

  await api("/api/config", {
    method: "PUT",
    body: JSON.stringify({ access_scope, auth_mode, allowed_paths }),
  });
  const saveEl = document.getElementById("save-status");
  saveEl.textContent = "Saved!";
  setTimeout(() => (saveEl.textContent = ""), 2000);
  await loadAll();
});

document.getElementById("save-context-btn").addEventListener("click", async () => {
  const memory = document.getElementById("memory-editor").value;
  const rules = document.getElementById("rules-editor").value;
  await api("/api/context", {
    method: "PUT",
    body: JSON.stringify({ memory, rules }),
  });
  const el = document.getElementById("context-save-status");
  el.textContent = "Saved!";
  setTimeout(() => (el.textContent = ""), 2000);
});

document.getElementById("schedule-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const name = document.getElementById("sched-name").value;
  const command = document.getElementById("sched-cmd").value;
  const interval_seconds = Number(document.getElementById("sched-interval").value) || 300;
  const cwd = document.getElementById("sched-cwd").value.trim() || null;
  await api("/api/schedules", {
    method: "POST",
    body: JSON.stringify({ name, command, interval_seconds, cwd }),
  });
  e.target.reset();
  document.getElementById("sched-interval").value = "300";
  await loadAll();
});

document.getElementById("bridge-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const name = document.getElementById("bridge-name").value;
  const transport = document.getElementById("bridge-transport").value;
  const target = document.getElementById("bridge-target").value.trim();
  const rawArgs = document.getElementById("bridge-args").value.trim();
  const payload =
    transport === "http"
      ? { name, transport, url: target }
      : { name, transport, command: target, args: rawArgs ? rawArgs.split(/\s+/) : [] };

  await api("/api/bridges", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  e.target.reset();
  await loadAll();
});

document.getElementById("skill-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const name = document.getElementById("skill-name").value.trim();
  const content = document.getElementById("skill-content").value;
  await api("/api/skills", {
    method: "POST",
    body: JSON.stringify({ name, content }),
  });
  const el = document.getElementById("skill-save-status");
  el.textContent = "Skill saved!";
  setTimeout(() => (el.textContent = ""), 2000);
  await loadAll();
});

window.addEventListener("DOMContentLoaded", async () => {
  const hash = window.location.hash || "";
  if (hash.startsWith("#token=")) {
    const token = decodeURIComponent(hash.slice(7)).trim();
    if (token) {
      setToken(token);
      history.replaceState(null, "", "/");
    }
  }
  if (!getToken()) {
    await tryAutoUnlock();
  }
  if (!getToken()) {
    showLogin();
    return;
  }
  try {
    await loadAll();
    hideLogin();
    api("/api/update/check", { method: "POST" })
      .then(async (upd) => {
        renderUpdate(upd);
        if (
          autoUpdateEnabled &&
          upd &&
          upd.packaged &&
          upd.update_available &&
          upd.download_url &&
          upd.status !== "downloading" &&
          upd.status !== "installing" &&
          upd.status !== "ready"
        ) {
          const started = await api("/api/update/install", { method: "POST" });
          renderUpdate(started);
          startUpdatePolling();
        }
      })
      .catch(() => {});
  } catch (_) {}
});

setInterval(pollLive, 2500);
