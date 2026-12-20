const TOKEN_KEY = "antimateri_admin_token";

function getToken() {
  return sessionStorage.getItem(TOKEN_KEY) || "";
}

function setToken(token) {
  sessionStorage.setItem(TOKEN_KEY, token);
}

function clearToken() {
  sessionStorage.removeItem(TOKEN_KEY);
}

async function api(path, options = {}) {
  const headers = Object.assign({}, options.headers || {}, {
    "X-Admin-Token": getToken(),
  });
  if (options.body && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }
  const res = await fetch(path, Object.assign({}, options, { headers }));
  if (res.status === 401) {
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
      actionBtn.classList.remove("hidden");
    } else {
      actionBtn.dataset.url = "";
      actionBtn.classList.add("hidden");
    }
  }
  document.getElementById("host-name").textContent = data.system.hostname || "Mac";
  const mac = data.system.macos ? `${data.system.macos.ProductName || "macOS"} ${data.system.macos.ProductVersion || ""}` : data.system.os;
  document.getElementById("os-info").textContent = `${mac} (${data.system.architecture || ""})`;
}

function renderConfig(cfg) {
  document.getElementById("access-scope").value = cfg.access_scope;
  document.getElementById("auth-mode").value = cfg.auth.mode;
  document.getElementById("allowed-paths").value = (cfg.allowed_paths || []).join("\n");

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

document.getElementById("tunnel-action-btn")?.addEventListener("click", async (e) => {
  const url = e.currentTarget.dataset.url || "";
  if (!url) return;
  document.getElementById("tunnel-message").textContent = "Opening Tailscale approval in your browser...";
  await api("/api/open-url", {
    method: "POST",
    body: JSON.stringify({ url }),
  });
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

document.getElementById("copy-url-btn").addEventListener("click", async () => {
  const url = document.getElementById("mcp-url").textContent;
  await navigator.clipboard.writeText(url);
});

document.getElementById("quick-copy-url-btn").addEventListener("click", async () => {
  const url = document.getElementById("mcp-url").textContent;
  await navigator.clipboard.writeText(url);
  const el = document.getElementById("quick-copy-status");
  el.textContent = "MCP URL copied!";
  setTimeout(() => (el.textContent = ""), 2000);
});

document.getElementById("copy-secret-btn").addEventListener("click", async () => {
  const data = await api("/api/secret-token");
  await navigator.clipboard.writeText(data.secret_token || "");
  const el = document.getElementById("quick-copy-status");
  el.textContent = "Secret Token copied!";
  setTimeout(() => (el.textContent = ""), 2000);
});

document.querySelectorAll("[data-tunnel]").forEach((btn) => {
  btn.addEventListener("click", async () => {
    const mode = btn.getAttribute("data-tunnel");
    document.getElementById("tunnel-message").textContent = `Switching to ${mode}...`;
    await api("/api/tunnel/start", {
      method: "POST",
      body: JSON.stringify({ mode }),
    });
    await loadAll();
  });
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
    showLogin();
    return;
  }
  try {
    await loadAll();
    hideLogin();
  } catch (_) {}
});

setInterval(pollLive, 2500);
