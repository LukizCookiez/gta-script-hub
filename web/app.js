"use strict";

if (document.querySelector('meta[name="hub-token"]').content === "desktop") {
  const lastReport = new Map();
  function reportError(event) {
    const kind = event.type;
    const now = performance.now();
    if (now - lastReport.get(kind) < 1000) return;
    lastReport.set(kind, now);
    const error = event.error ?? event.reason;
    const location = typeof error?.stack === "string" && error.stack.match(/app\.js:(\d+):(\d+)/);
    const payload = {
      kind,
      name: typeof error?.name === "string" ? error.name : "Unknown",
      line: event.lineno || Number(location?.[1]) || 0,
      column: event.colno || Number(location?.[2]) || 0,
    };
    // A failed diagnostic must not trigger another unhandled rejection.
    const send = () => api("ui_diagnostic", payload).catch(() => {});
    if (window.pywebview?.api?.invoke) send();
    else window.addEventListener("pywebviewready", send, { once: true });
  }
  window.addEventListener("error", reportError);
  window.addEventListener("unhandledrejection", reportError);
}

const iconNames = {
  dashboard: "LayoutDashboard",
  library: "Library",
  sliders: "SlidersHorizontal",
  terminal: "Terminal",
  user: "UserRound",
  settings: "Settings",
  activity: "Activity",
  panel: "PanelLeftClose",
  switch: "ArrowLeftRight",
  menu: "Menu",
  plus: "Plus",
  search: "Search",
  fish: "Fish",
  mining: "Pickaxe",
  inventory: "Backpack",
  code: "CodeXml",
  play: "Play",
  pause: "Pause",
  stop: "Square",
  restart: "RotateCw",
  lock: "LockKeyhole",
  file: "FileCode2",
  download: "Download",
  trash: "Trash2",
  expand: "Maximize",
  close: "X",
  check: "Check",
  info: "Info",
  star: "Star",
  folder: "FolderOpen",
  logout: "LogOut",
};
const iconCache = new Map();
function icon(name) {
  if (!iconCache.has(name)) {
    const node = lucide.createElement(
      lucide.icons[iconNames[name]] || lucide.icons.CodeXml,
    );
    iconCache.set(
      name,
      `<span class="icon" aria-hidden="true">${node.outerHTML}</span>`,
    );
  }
  return iconCache.get(name);
}
const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const esc = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (ch) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        ch
      ],
  );
const activeStates = new Set([
  "starting",
  "running",
  "stopping",
  "restarting",
  "paused",
]);
const miningId = "automine";
const pageNames = {
  dashboard: "Dashboard",
  library: "Script Library",
  config: "Config Editor",
  console: "Live Console",
  accounts: "Account & Profiles",
  settings: "Settings / Build",
  runner: "Runner",
};
const stateNames = {
  idle: "Berhenti",
  starting: "Berjalan",
  running: "Berjalan",
  stopping: "Menghentikan",
  stopped: "Berhenti",
  restarting: "Berjalan",
  paused: "Jeda",
  error: "Error",
};
const state = {
  data: null,
  page: "dashboard",
  runnerId: null,
  logFilter: null,
  filter: "all",
  search: "",
  states: {},
  logs: [],
  sequence: 0,
  modes: {},
  follow: true,
  expanded: false,
  connected: false,
  polling: false,
  closingModal: false,
  modalTrigger: null,
  dirty: false,
  configDraft: null,
  lastSave: null,
  update: null,
  updateBusy: false,
};

async function api(operation, payload = {}) {
  let response;
  if (window.pywebview?.api)
    response = await window.pywebview.api.invoke(operation, payload);
  else {
    const result = await fetch("/api", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Hub-Token": $('meta[name="hub-token"]').content,
      },
      body: JSON.stringify({ operation, payload }),
    });
    if (!result.ok)
      throw new Error(`Koneksi launcher gagal (HTTP ${result.status}).`);
    response = await result.json();
  }
  if (!response.ok) throw new Error(response.error || "Operasi gagal.");
  return response.data;
}

function hydrateIcons(root = document) {
  $$("[data-icon]", root).forEach((node) => {
    node.innerHTML = icon(node.dataset.icon);
    node.removeAttribute("data-icon");
  });
}
function currentProfile() {
  return state.data?.profiles.find(
    (p) => p.id === state.data.current_profile_id,
  );
}
function initials(name) {
  return name
    .split(/[ _-]/)
    .filter(Boolean)
    .slice(0, 2)
    .map((word) => word[0])
    .join("")
    .toUpperCase();
}
function statusOf(id) {
  return state.states[id]?.status || "idle";
}
function scriptName(id) {
  return (
    state.data?.scripts.find((s) => s.id === id)?.name ||
    (id === "hub" ? "launcher" : id)
  );
}
function badge(id) {
  const status = statusOf(id);
  return `<span class="status-badge" data-script-status="${esc(id)}" data-status="${status}"><span class="status-dot"></span><span>${stateNames[status]}</span></span>`;
}
function heading(title, description, action = "") {
  return `<div class="page-heading"><div><div class="page-kicker">SAMP / COMMAND HUB</div><h1>${title}</h1><p>${description}</p></div>${action}</div>`;
}
function empty(title, description, action = "") {
  return `<div class="empty-state"><h2>${title}</h2><p>${description}</p>${action}</div>`;
}

function toast(message, error = false) {
  const node = document.createElement("div");
  node.className = `toast${error ? " error" : ""}`;
  node.innerHTML = `${icon(error ? "info" : "check")}<span>${esc(message)}</span><button class="icon-button" aria-label="Tutup notifikasi">${icon("close")}</button>`;
  $("button", node).addEventListener("click", () => node.remove());
  $("#toasts").append(node);
  while ($("#toasts").children.length > 4)
    $("#toasts").firstElementChild.remove();
  setTimeout(() => node.remove(), error ? 10000 : 6000);
}

function updateShell() {
  const profile = currentProfile();
  $("#app-version").textContent = state.data.build.version ? `v${state.data.build.version}` : "";
  $("#library-count").textContent = state.data.scripts.length;
  $("#profile-name").textContent = profile?.username || "Belum masuk";
  $("#profile-role").textContent = profile
    ? `${profile.role} / Lokal`
    : "Buat profil lokal";
  $("#profile-avatar").textContent = profile ? initials(profile.username) : "?";
  $("#server-name").textContent = profile?.server || "Belum ada profil";
  fillLogFilters();
  updateMetrics(state.data.metrics);
}

function fillLogFilters() {
  const select = $("#log-script");
  if (!select) return;
  const selected = select.value;
  select.innerHTML = `<option value="">Semua skrip</option>${state.data.scripts.map((s) => `<option value="${esc(s.id)}">${esc(s.name)}</option>`).join("")}`;
  select.value = selected;
}

function updateMetrics(metrics) {
  if (!metrics) return;
  $("#cpu").textContent = `${metrics.cpu}%`;
  $("#cpu-meter").value = metrics.cpu;
  $("#ram").textContent = `${metrics.ram_mb} MB`;
  $("#game-status").textContent = metrics.game_detected
    ? "Proses game terdeteksi"
    : "Proses game belum terdeteksi";
  $("#game-dot").classList.toggle("accent", metrics.game_detected);
  $("#game-dot").dataset.detected = String(metrics.game_detected);
  const dashDot = $("#dash-game-dot");
  if (dashDot) dashDot.dataset.detected = String(metrics.game_detected);
}

function filteredScripts() {
  const favorites = state.data.config.favorite_scripts;
  return state.data.scripts.filter(
    (s) =>
      (!state.search ||
        `${s.name} ${s.description} ${s.category}`
          .toLowerCase()
          .includes(state.search.toLowerCase())) &&
      (state.filter === "all" ||
        (state.filter === "running" && activeStates.has(statusOf(s.id))) ||
        (state.filter === "favorites" && favorites.includes(s.id))),
  );
}

function toolbar() {
  return `<div class="script-toolbar"><div class="segment-group" aria-label="Filter skrip"><button class="segment ${state.filter === "all" ? "selected" : ""}" data-filter="all" aria-pressed="${state.filter === "all"}">Semua skrip <span class="filter-count">${state.data.scripts.length}</span></button><button class="segment ${state.filter === "running" ? "selected" : ""}" data-filter="running" aria-pressed="${state.filter === "running"}">Running</button><button class="segment ${state.filter === "favorites" ? "selected" : ""}" data-filter="favorites" aria-pressed="${state.filter === "favorites"}">Favorit</button></div><label class="searchbox">${icon("search")}<span class="sr-only">Cari skrip</span><input id="script-search" type="search" placeholder="Cari skrip…" value="${esc(state.search)}" autocomplete="off"></label></div>`;
}

function card(script) {
  const favorite = state.data.config.favorite_scripts.includes(script.id);
  const active = activeStates.has(statusOf(script.id));
  const config = state.data.config;
  const restart = config.script_auto_restart?.[script.id] ?? config.auto_restart;
  const startLabel = script.id === miningId ? "Dry-run" : "Run Script";
  const restartLabel = `Restart ${script.name}${script.id === miningId ? " (dry-run)" : ""}`;
  return `<article class="script-card" data-card="${esc(script.id)}" data-state="${statusOf(script.id)}">
    <div class="card-top"><div class="script-icon">${icon(script.icon)}</div>${badge(script.id)}</div>
    <div class="card-title-row"><h2>${esc(script.name)}</h2><button class="favorite" data-favorite="${esc(script.id)}" title="${favorite ? "Hapus dari" : "Tambah ke"} favorit" aria-label="Favorit ${esc(script.name)}" aria-pressed="${favorite}">${icon("star")}</button></div>
    <p>${esc(script.description)}</p>
    <div class="card-meta"><span>${esc(script.category)}</span><span>·</span><span>${script.modes.length} mode</span><span>·</span>${script.demo ? '<span class="demo-tag">DEMO</span>' : ""}<code>${esc(script.path)}</code></div>
    <div class="card-recovery">
      <label class="restart-setting"><span>Auto-restart</span><span class="restart-value">${restart ? "Aktif" : "Nonaktif"}</span><input type="checkbox" role="switch" data-auto-restart="${esc(script.id)}" aria-label="Auto-restart ${esc(script.name)}" aria-describedby="restart-help-${esc(script.id)}" ${restart ? "checked" : ""} ${currentProfile() ? "" : "disabled"}><span class="switch-track" aria-hidden="true"></span></label>
      <small id="restart-help-${esc(script.id)}">${currentProfile() ? `Saat crash · maks. ${config.retry_limit} retry · jeda ${config.restart_delay_ms / 1000} dtk.<br>Disimpan per profil. Berlaku pada Run/Restart berikutnya.` : "Pilih profil untuk mengatur auto-restart."}</small>
    </div>
    <div class="card-controls"><button class="${active ? "stop-button" : "run-button"}" data-action="${active ? "stop" : "start"}" data-start-label="${startLabel}" data-script="${esc(script.id)}" title="${active ? "Hentikan" : "Jalankan"} ${esc(script.name)}">${icon(active ? "stop" : "play")}<span>${active ? "Stop Script" : startLabel}</span></button><button class="icon-button" data-action="restart" data-script="${esc(script.id)}" aria-label="${esc(restartLabel)}" title="${esc(restartLabel)}">${icon("restart")}</button><button class="icon-button" data-details="${esc(script.id)}" aria-label="Pengaturan ${esc(script.name)}" title="Mode & pengaturan">${icon("sliders")}</button><a class="icon-button runner-link" href="#runner/${esc(script.id)}" aria-label="Buka Runner ${esc(script.name)}" title="Buka Runner">${icon("terminal")}</a></div>
  </article>`;
}

function activeEntries() {
  return Object.entries(state.states || {})
    .filter(([, run]) => activeStates.has(run.status))
    .sort((a, b) => (a[1].started_at || 0) - (b[1].started_at || 0));
}

function sessionBanner(active) {
  if (!active.length) return "";
  const [id, run] = active[0];
  const script = state.data.scripts.find((s) => s.id === id);
  const paused = run.status === "paused";
  const profile = state.data.profiles.find((p) => p.id === run.profile_id);
  const mode = (script?.modes || []).find((m) => m.id === run.mode);
  return `<div class="session-banner" id="session-banner">
    <span class="session-ping" aria-hidden="true"></span>
    <div class="session-copy"><strong>${esc(script?.name || scriptName(id))} ${paused ? "dijeda" : "sedang berjalan"}</strong><small>PID ${run.pid || "…"} · ${esc(mode?.label || run.mode || "mode default")}${profile ? ` · ${esc(profile.username)}` : ""}${active.length > 1 ? ` · +${active.length - 1} proses lain` : ""}</small></div>
    <div class="session-actions"><a class="button-link" href="#runner/${esc(id)}">Buka Runner</a><button data-session-stop="${esc(id)}">Stop</button></div>
  </div>`;
}

function syncSessionSlot() {
  const slot = $("#session-slot");
  if (!slot) return;
  const html = sessionBanner(activeEntries());
  if (slot.innerHTML.trim() !== html.trim()) slot.innerHTML = html;
  $$("[data-session-stop]", slot).forEach((button) => {
    if (button.dataset.bound === "1") return;
    button.dataset.bound = "1";
    button.onclick = () => runAction("stop", button.dataset.sessionStop);
  });
}

function renderDashboard() {
  const profile = currentProfile();
  const active = activeEntries();
  const target = state.data.config.target_process || "gta_sa.exe";
  const build = state.data.build.version ? `v${state.data.build.version}` : "dev";
  const detected = Boolean(state.data.metrics?.game_detected);
  return `<div class="dash-shell">
    <header class="dash-head">
      <div class="dash-heading">
        <div><div class="page-kicker">SAMP / COMMAND HUB</div><h1>Dashboard</h1><p>Pilih skrip, jalankan sesi, dan pantau target game dari satu papan.</p></div>
        <div class="dash-head-actions"><button class="heading-action" data-stop-all>${icon("stop")} Stop All</button><button class="heading-action" data-add>${icon("plus")} Skrip baru</button></div>
      </div>
      <div class="dash-status">
        <div class="lock-pill ${active.length ? "is-locked" : ""}" id="lock-pill" data-state="${active.length ? "locked" : "free"}" title="Indikator sesi fokus. Launcher tetap dapat menjalankan proses lain.">
          <span class="lock-glyph">${icon("lock")}</span>
          <span class="lock-copy"><strong><span id="lock-count">${active.length ? 1 : 0}</span> / 1 Skrip Aktif</strong><small>Mode Satu Skrip</small></span>
          <span class="lock-orbit" aria-hidden="true"><i></i></span>
        </div>
        <div class="dash-facts">
          <span class="dash-fact"><span class="fact-label">Target</span><code id="dash-target">${esc(target)}</code><span class="status-dot" id="dash-game-dot" data-detected="${detected}"></span></span>
          <span class="dash-fact"><span class="fact-label">Profil</span><strong>${esc(profile?.username || "Belum dipilih")}</strong></span>
          <span class="dash-fact"><span class="fact-label">Build</span><strong>${esc(build)}</strong></span>
        </div>
      </div>
      <div id="session-slot">${sessionBanner(active)}</div>
    </header>
    ${!profile ? `<div class="notice"><span>${icon("user")}Buat profil lokal untuk menyimpan preset dan mulai menjalankan skrip.</span><button data-auth>Buat profil</button></div>` : ""}
    ${toolbar()}
    <div class="script-grid" id="script-grid">${gridContent()}</div>
    <footer class="dash-footer">
      <span class="dash-footer-item"><strong id="active-total">0</strong> proses aktif</span>
      <span class="dash-footer-item"><strong>${state.data.scripts.length}</strong> skrip terdaftar</span>
      <span class="dash-footer-item"><a href="#config">${icon("file")}config.json</a></span>
      <span class="dash-footer-item dash-footer-right">${icon("lock")}Mode satu skrip · ${esc(build)}</span>
    </footer>
  </div>`;
}
function gridContent() {
  const scripts = filteredScripts();
  return `${scripts.map(card).join("")}${!state.search && state.filter === "all" ? `<button class="new-script" data-add><span class="add-icon">${icon("plus")}</span><strong>Tambahkan skrip kamu</strong><small>Import file .py atau buat template</small></button>` : ""}${!scripts.length ? empty("Tidak ada skrip yang cocok", "Ubah pencarian atau filter untuk melihat skrip lain.", `<button data-clear-filter>Reset filter</button>`) : ""}`;
}

function renderLibrary() {
  return `${heading("Script Library", "Semua modul yang terdaftar di workspace lokal.", `<button class="heading-action" data-template>${icon("code")} Buat template</button>`)}${toolbar()}<div class="library-list" id="library-list">${libraryContent()}</div><div class="demo-notice">${icon("info")}Skrip custom disalin ke folder data agar tetap tersedia setelah build diperbarui.</div>`;
}

function libraryContent() {
  const scripts = filteredScripts();
  return scripts.length
    ? scripts
        .map(
          (s) =>
            `<article class="library-row"><div class="script-icon">${icon(s.icon)}</div><div><h2>${esc(s.name)} ${s.demo ? '<span class="demo-tag">DEMO</span>' : ""}</h2><p>${esc(s.description)}</p></div><span>${esc(s.category)}</span>${badge(s.id)}<button data-details="${esc(s.id)}">Kelola skrip</button></article>`,
        )
        .join("")
    : empty(
        "Skrip tidak ditemukan",
        "Coba nama lain atau reset filter.",
        `<button data-clear-filter>Reset filter</button>`,
      );
}

function runnerLogs(id) {
  return state.logs.filter((row) => row.script_id === id).slice(-80);
}

function logRows(rows) {
  return rows
    .map(
      (row) =>
        `<div class="log-row" data-level="${esc(row.level)}"><span class="log-time">${new Date(row.time * 1000).toLocaleTimeString("id-ID", { hour12: false }).replaceAll(".", ":")}</span><span class="log-level">[${esc(row.level)}]</span><span class="log-script" title="${esc(scriptName(row.script_id))}">${esc(row.script_id)}</span><span class="log-message">${esc(row.message)}</span></div>`,
    )
    .join("");
}

function runnerLogContent(id) {
  const logs = runnerLogs(id);
  return logs.length
    ? logRows(logs)
    : `<p class="console-empty">Belum ada output untuk skrip ini. Jalankan sesi untuk mulai memantau log.</p>`;
}

function renderRunner() {
  const id = state.runnerId;
  const script = state.data.scripts.find((s) => s.id === id);
  if (!script)
    return `${heading("Runner", "Skrip tidak ditemukan di workspace lokal.")}${empty("Skrip tidak tersedia", "Kembali ke Dashboard dan pilih skrip lain.", `<a class="button-link" href="#dashboard">Ke Dashboard</a>`)}`;
  const run = state.states[id] || {};
  const status = statusOf(id);
  const active = activeStates.has(status);
  const paused = status === "paused";
  const restart = state.data.config.script_auto_restart?.[id] ?? state.data.config.auto_restart;
  const path = script.custom
    ? `${state.data.data_dir}\\scripts\\${script.path}`
    : `scripts/${script.path}`;
  const mining = id === miningId;
  const mode = (mining && active && run.mode) || state.modes[id] ||
    (mining ? "full" : script.modes[0].id);
  const started = run.started_at
    ? new Date(run.started_at * 1000).toLocaleString("id-ID")
    : "Belum aktif";
  const profile = mining ? currentProfile() : state.data.profiles.find((p) => p.id === run.profile_id);
  const sound = getPreference("runner-sound") === "on";
  const logs = runnerLogs(id);
  return `<div class="runner-page${mining ? " mine-runner" : ""}">
    <a class="back-link" href="#dashboard">${icon("dashboard")} Dashboard</a>
    <header class="runner-head">
      <div class="runner-identity"><div class="script-icon">${icon(script.icon)}</div><div><div class="page-kicker">RUNNER / ${esc(script.category).toUpperCase()}</div><h1>${esc(script.name)} ${script.demo ? '<span class="demo-tag">DEMO</span>' : ""}</h1><p>${esc(script.description)}</p><div class="runner-sub"><code>${esc(path)}</code><span>·</span>${badge(id)}<span>·</span><span>${script.modes.length} mode</span></div></div></div>
      <div class="runner-actions">
        <button class="primary" data-runner-action="start" ${active ? "disabled" : ""}>${icon("play")} Mulai</button>
        ${mining ? "" : `<button data-runner-action="pause" ${status === "running" ? "" : "disabled"}>${icon("pause")} Jeda</button>
        <button data-runner-action="resume" ${paused ? "" : "disabled"}>${icon("play")} Lanjutkan</button>`}
        <button data-runner-action="restart" ${!active ? "disabled" : ""}>${icon("restart")} Ulangi</button>
        <button class="stop-button" data-runner-action="stop" ${!active ? "disabled" : ""}>${icon("stop")} Stop</button>
      </div>
    </header>
    <div class="runner-grid">
      <section class="panel runner-config">
        <div class="panel-header"><div><h2>Sesi runner</h2><p>${mining ? "Hentikan sesi sebelum mengganti mode atau hotkey." : "Mode dipakai pada Mulai atau Ulangi berikutnya."}</p></div>${icon("sliders")}</div>
        <div class="field"><label for="runner-mode">Mode eksekusi</label><select id="runner-mode">${script.modes.map((m) => `<option value="${esc(m.id)}" ${mode === m.id ? "selected" : ""}>${esc(m.label)}</option>`).join("")}</select></div>
        ${mining ? `<div class="mine-controls">
          <p id="mine-guide" role="status"></p>
          <button data-details="automine">${icon("sliders")} ${currentProfile() ? "Kalibrasi & hotkey" : "Pilih profil"}</button>
        </div>` : ""}
        <label class="restart-setting runner-switch"><span>Auto-restart</span><span class="restart-value">${restart ? "Aktif" : "Nonaktif"}</span><input type="checkbox" role="switch" data-auto-restart="${esc(id)}" aria-label="Auto-restart ${esc(script.name)}" ${restart ? "checked" : ""} ${currentProfile() ? "" : "disabled"}><span class="switch-track" aria-hidden="true"></span></label>
        <label class="checkbox-field"><input id="runner-sound" type="checkbox" ${sound ? "checked" : ""}> Suara notifikasi saat sesi berhenti atau error</label>
        <dl class="info-list"><dt>Status</dt><dd>${badge(id)}</dd><dt>Worker PID</dt><dd>${run.pid || "Belum aktif"}</dd><dt>Mode runtime</dt><dd>${esc((script.modes.find((m) => m.id === run.mode) || {}).label || "Belum aktif")}</dd><dt>Mulai</dt><dd>${esc(started)}</dd><dt>Profil</dt><dd>${esc(profile?.username || "Belum dipilih")}</dd><dt>Retries</dt><dd>${run.retries || 0}</dd><dt>Exit code</dt><dd>${run.exit_code ?? "-"}</dd></dl>
        <div class="runner-config-actions"><button id="runner-reload">${icon("restart")} Muat ulang config</button><a class="button-link" href="#config">${mining ? "Edit proses target" : "Edit config"}</a>${mining ? "" : `<button data-details="${esc(id)}">${icon("sliders")} Detail</button>`}</div>
      </section>
      <section class="panel runner-log-panel">
        <div class="panel-header"><div><h2>Log sesi</h2><p>Hanya output ${esc(script.name)}.</p></div>${icon("terminal")}</div>
        <div class="runner-log" id="runner-log" tabindex="0" aria-label="Log ${esc(script.name)}">${runnerLogContent(id)}</div>
        <div class="runner-log-foot"><span>${logs.length} baris</span><a class="button-link" href="#console">Buka Live Console</a></div>
      </section>
    </div>
  </div>`;
}

function consolePanel() {
  return `<section class="console-panel" id="console-panel" aria-labelledby="console-heading">
    <header class="console-header">
      <div class="console-title">${icon("terminal")}<h2 id="console-heading">Live Console</h2><span class="console-indicator" id="console-indicator">READY</span></div>
      <div class="console-tools">
        <label class="sr-only" for="log-script">Filter skrip</label><select id="log-script"><option value="">Semua skrip</option></select>
        <label class="sr-only" for="log-level">Filter level log</label><select id="log-level"><option value="">Semua level</option><option>INFO</option><option>OK</option><option>WARN</option><option>ERROR</option><option>ACTION</option></select>
        <button class="icon-button" id="export-logs" aria-label="Export log" title="Export log">${icon("download")}</button>
        <button class="icon-button" id="clear-logs" aria-label="Bersihkan tampilan log" title="Bersihkan tampilan log">${icon("trash")}</button>
        <button class="icon-button" id="expand-console" aria-label="Perbesar console" title="Perbesar console" aria-expanded="false">${icon("expand")}</button>
      </div>
    </header>
    <div class="console-output" id="log-output" tabindex="0" aria-label="Log proses, tekan Tab untuk keluar"><p class="console-empty">Belum ada output. Jalankan satu skrip untuk mulai memantau log.</p></div>
    <footer class="console-footer"><span id="log-count">0 baris</span><span>stdout + stderr</span><button id="follow-logs" class="text-button" aria-pressed="true"><span class="status-dot"></span><span>Auto-scroll aktif</span></button></footer>
  </section>`;
}

function renderConsole() {
  return `${heading("Live Console", "Output proses yang sebenarnya, dengan filter skrip dan level log.")}${consolePanel()}`;
}

const numberFields = [
  ["chat_t_delay_ms", "Jeda membuka chat", 50, 5000],
  ["chat_char_delay_ms", "Jeda per karakter", 20, 2000],
  ["chat_enter_delay_ms", "Jeda tombol Enter", 50, 5000],
  ["restart_delay_ms", "Jeda auto-restart", 100, 30000],
  ["retry_limit", "Batas percobaan ulang", 0, 10],
];
function renderConfig() {
  const config = state.configDraft || state.data.config;
  return `${heading("Config Editor", "Preset disimpan terpisah untuk setiap profil. Dibaca ulang saat Run.")}
    ${!currentProfile() ? `<div class="notice"><span>Masuk ke profil lokal untuk menyimpan config.</span><button data-auth>Pilih profil</button></div>` : ""}
    <form id="config-form"><div class="two-column"><section class="panel">
      <div class="panel-header"><div><h2>Pengaturan skrip</h2><p>Timing, proses target, dan pemulihan otomatis.</p></div>${icon("sliders")}</div>
      <div class="field"><label for="inventory-command">Inventory command</label><input id="inventory-command" name="inventory_command" value="${esc(config.inventory_command)}" required maxlength="32"><span class="field-help">Perintah inventory, misalnya i atau /i.</span></div>
      <div class="field"><label for="target-process">Target process</label><input id="target-process" name="target_process" value="${esc(config.target_process)}" required maxlength="80"></div>
      <div class="field-grid">${numberFields.map(([name, label, min, max]) => `<div class="field"><label for="cfg-${name}">${label}${name !== "retry_limit" ? " (ms)" : ""}</label><input id="cfg-${name}" name="${name}" type="number" min="${min}" max="${max}" step="1" required value="${config[name]}"></div>`).join("")}</div>
      <label class="checkbox-field"><input name="auto_restart" type="checkbox" ${config.auto_restart ? "checked" : ""}>Default auto-restart untuk skrip tanpa pengaturan sendiri</label>
      <p class="field-help">Atur tiap skrip lewat sakelar di Dashboard. Batas retry dan jeda di atas dipakai bersama. Stop manual dan selesai normal tidak memicu retry. Berlaku pada Run/Restart berikutnya.</p>
    </section><section class="panel">
      <div class="panel-header"><div><h2>Live JSON</h2><p>Bisa diedit langsung atau melalui form.</p></div><span class="demo-tag" id="json-status">VALID</span></div>
      <label class="json-label" for="json-editor">config.json <span>UTF-8</span></label><textarea id="json-editor" class="json-editor" spellcheck="false" aria-describedby="config-error">${esc(JSON.stringify(config, null, 2))}</textarea><p id="config-error" class="form-error" role="alert"></p>
      <div class="form-actions"><span class="unsaved" id="config-unsaved">${state.dirty ? "Perubahan belum disimpan" : ""}</span><button type="button" id="reset-config">Reset</button><button type="submit" class="primary" ${!currentProfile() ? "disabled" : ""}>${icon("check")} Save Config</button></div>
    </section></div></form>`;
}

function renderAccounts() {
  const profile = currentProfile();
  return `${heading("Account & Profiles", "Identitas lokal dan preset yang terisolasi untuk setiap akun.", `<button class="heading-action" data-auth>${icon("plus")} Tambah profil</button>`)}<div class="panel"><div class="panel-header"><h2>Profil aktif</h2>${profile ? '<span class="status-badge" data-status="running">Active / Local</span>' : ""}</div>${profile ? `<div class="account-summary"><span class="avatar large">${esc(initials(profile.username))}</span><div><h2>${esc(profile.username)}</h2><p>${esc(profile.role)} · ${esc(profile.server)}</p></div></div><dl class="info-list"><dt>Server target</dt><dd>${esc(profile.server)}</dd><dt>Preset config</dt><dd><code>profiles/${esc(profile.id)}/config.json</code></dd><dt>Autentikasi</dt><dd>Profil lokal, tanpa password atau koneksi backend.</dd></dl><div class="form-actions"><button data-sign-out>${icon("logout")} Sign out</button><button class="primary" data-auth>${icon("switch")} Switch account</button></div>` : empty("Belum ada profil aktif", "Buat atau pilih profil lokal untuk memuat preset kamu.", `<button class="primary" data-auth>Sign in lokal</button>`)}</div><section class="panel"><div class="panel-header"><div><h2>Profil tersimpan</h2><p>${state.data.profiles.length} profil di perangkat ini. Pergantian akun memerlukan semua skrip berhenti.</p></div></div>${state.data.profiles.length ? state.data.profiles.map((p) => `<div class="profile-row ${p.id === profile?.id ? "active" : ""}"><span class="avatar">${esc(initials(p.username))}</span><div class="profile-details"><strong>${esc(p.username)}</strong><p>${esc(p.server)} · ${esc(p.role)}</p></div>${p.id === profile?.id ? '<span class="status-badge" data-status="running">Active</span>' : `<button data-switch="${esc(p.id)}">Switch</button>`}</div>`).join("") : empty("Belum ada profil tersimpan", "Tambahkan profil pertama untuk membuat preset sendiri.")}</section>`;
}

function renderSettings() {
  const build = state.data.build;
  return `${heading("Settings / Build", "Preferensi tampilan dan informasi aplikasi desktop.")}<div class="two-column"><section class="panel"><div class="panel-header"><h2>Workspace</h2>${icon("settings")}</div><label class="checkbox-field"><input type="checkbox" id="motion-setting" ${document.body.classList.contains("no-motion") ? "" : "checked"}>Animasi dan indikator bergerak</label><p class="field-help">Pengaturan reduced motion sistem selalu dihormati.</p><dl class="info-list"><dt>Versi</dt><dd>${esc(build.version)}</dd><dt>Runtime</dt><dd>Python ${esc(build.python)} / PyWebView</dd><dt>Mode</dt><dd>${build.frozen ? "Desktop executable (.exe)" : "Development"}</dd><dt>Data pengguna</dt><dd><code>${esc(state.data.data_dir)}</code></dd><dt>Log diagnostik</dt><dd><code>launcher.log</code>, rotasi maksimal 3 file.</dd></dl></section><section class="panel"><div class="panel-header"><h2>Build Windows .exe</h2>${icon("code")}</div><p class="field-help">Dari folder proyek, jalankan:</p><code class="settings-code">build.bat</code><p class="field-help">Hasil: <code>gta-script-hub.exe</code> di folder utama proyek. Build menjalankan smoke test worker, config, dan aset secara otomatis.</p><code class="settings-code">.venv\\Scripts\\python.exe app.py</code><p class="field-help">WebView2 Runtime diperlukan di Windows. Modul Python custom memakai dependency yang sudah dibundel; tambah dependency dan build ulang bila perlu.</p></section></div><section class="panel"><div class="panel-header"><h2>Kontrak skrip custom</h2></div><p class="field-help">Worker menerima <code>--config</code>, <code>--stop-file</code>, dan <code>--mode</code>. Periksa stop-file secara berkala dan flush stdout agar log langsung tampil. Mulai dengan template di Script Library.</p><div class="form-actions"><button data-template>${icon("plus")} Buat template skrip</button></div></section>`;
}

function desktopUpdatesAllowed() {
  return !!state.data?.build.frozen && !!window.pywebview?.api;
}

function updatesInstallable(update) {
  return !!(
    update &&
    (update.mock || (desktopUpdatesAllowed() && update.install_enabled))
  );
}

function renderUpdateSettings() {
  return `<section class="panel update-settings" aria-labelledby="updates-heading"><div class="panel-header"><div><h2 id="updates-heading">App updates</h2><p>Public releases · LukizCookiez/gta-script-hub</p></div>${icon("download")}</div><p id="updates-status" role="status" aria-live="polite"></p><p id="updates-error" class="form-error" role="alert" hidden></p><p class="field-help" id="updates-installed">Installed version: <strong>${esc(state.data.build.version)}</strong></p><label class="checkbox-field"><input type="checkbox" id="updates-auto-check">Check for updates automatically</label><p class="field-help">Checks GitHub Releases when the app starts and every 6 hours. You can still check manually at any time.</p><p class="field-help" id="updates-preview" hidden></p><p class="field-help" id="updates-last-check"></p><div class="update-settings-actions"><button id="updates-check" type="button">${icon("restart")} Check for updates</button><button id="updates-action" class="primary" type="button" hidden>Update</button><button id="updates-show" type="button" hidden>Release details</button></div></section>`;
}

const updateStatusNames = {
  disconnected: "Ready to check public releases.",
  idle: "Ready to check for updates.",
  checking: "Checking for the latest release...",
  current: "You are on the latest version.",
  available: "A new version is ready to download.",
  downloading: "Downloading the update. You can keep working.",
  ready: "Download complete. The update is ready to install.",
  installing: "Installing... The app will close and restart automatically.",
  error: "Update failed. Check your connection and try again.",
};

function setUpdateText(selector, value) {
  const node = $(selector);
  if (node && node.textContent !== value) node.textContent = value;
}

function updateBytes(value) {
  const bytes = Math.max(0, Number(value) || 0);
  return bytes >= 1048576
    ? `${(bytes / 1048576).toFixed(1)} MB`
    : `${Math.round(bytes / 1024)} KB`;
}

function updateChangelog(update) {
  const source = Array.isArray(update.changelog)
    ? update.changelog
    : Array.isArray(update.release_notes)
      ? update.release_notes
      : [];
  let items = source.map((item) => String(item ?? "").trim()).filter(Boolean);
  if (!items.length) {
    items = String(update.notes || "")
      .split(/\r?\n/)
      .map((line) => line.trim().replace(/^[-*]\s+/, ""))
      .filter(Boolean);
  }
  return items;
}

function renderUpdateChangelog(update) {
  const list = $("#update-changelog");
  const more = $("#update-more");
  if (!list) return;
  const items = updateChangelog(update);
  const shown = items.slice(0, 6);
  list.replaceChildren(
    ...(shown.length
      ? shown.map((text) => {
          const item = document.createElement("li");
          item.textContent = text;
          return item;
        })
      : [
          Object.assign(document.createElement("li"), {
            className: "update-changelog-empty",
            textContent: "Release notes are not available yet.",
          }),
        ]),
  );
  const extra = items.length - shown.length;
  if (more) {
    more.textContent = extra > 0 ? `... and ${extra} more` : "";
    more.hidden = extra <= 0;
  }
}

function updateCheckTime(value) {
  if (!value) return "Not checked yet.";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return `Last checked: ${value}`;
  return `Last checked: ${date.toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  })}`;
}

function focusUpdateFallback() {
  const settings = $('nav [data-page="settings"]');
  (settings.getClientRects().length ? settings : $("#mobile-menu")).focus();
}

function renderUpdate() {
  const update = state.update || { status: "idle" };
  const status = update.status || "idle";
  const busy =
    state.updateBusy ||
    ["checking", "downloading", "installing"].includes(status);
  const message = updateStatusNames[status] || updateStatusNames.idle;
  const visible =
    !!update.version &&
    !update.dismissed &&
    ["available", "downloading", "ready", "installing", "error"].includes(
      status,
    );
  const card = $("#update-card");
  if (!card) return;
  const returnFocus = !visible && card.contains(document.activeElement);
  card.hidden = !visible;
  if (returnFocus) focusUpdateFallback();
  document.body.classList.toggle("update-visible", visible);
  const current = update.current_version || state.data?.build.version || "";
  const error = String(update.error || "");
  const actionText =
    status === "installing"
      ? "Installing..."
      : status === "ready"
        ? "Install update"
        : status === "downloading"
          ? "Downloading..."
          : status === "error"
            ? "Try again"
            : "Update";
  if (visible) {
    setUpdateText(
      "#update-title",
      `GTA Script Hub ${update.version} is available`,
    );
    setUpdateText(
      "#update-version",
      current ? `Current version ${current}` : `Version ${update.version}`,
    );
    const required = $("#update-required");
    required.hidden = !update.required;
    renderUpdateChangelog(update);
    setUpdateText("#update-status", message);
    setUpdateText("#update-card-error", error);
    $("#update-card-error").hidden = !error;
    $("#update-progress-wrap").hidden = status !== "downloading";
    const total = Math.max(0, Number(update.total_bytes) || 0);
    const downloaded = Math.max(0, Number(update.downloaded_bytes) || 0);
    const progress = $("#update-progress");
    if (total) progress.value = Math.min(100, (downloaded / total) * 100);
    else progress.removeAttribute("value");
    setUpdateText(
      "#update-progress-text",
      total
        ? `${Math.min(100, Math.floor((downloaded / total) * 100))}% · ${updateBytes(downloaded)} / ${updateBytes(total)}`
        : `${updateBytes(downloaded)} downloaded · size unknown`,
    );
    const action = $("#update-action");
    setUpdateText("#update-action", actionText);
    action.disabled =
      busy || (status === "ready" && !updatesInstallable(update));
    const locked = state.updateBusy || status === "installing";
    $("#update-later").disabled = locked;
    $("#update-close").disabled = locked;
    const skip = $("#update-skip");
    skip.hidden = !!update.required;
    skip.disabled = busy || status === "installing";
  }
  setUpdateText(
    "#updates-status",
    `${message}${update.version ? ` Version ${update.version}.` : ""}${current ? ` Installed: ${current}.` : ""}`,
  );
  setUpdateText("#updates-error", error);
  const settingsError = $("#updates-error");
  if (settingsError) settingsError.hidden = !error;
  const auto = $("#updates-auto-check");
  if (auto) {
    auto.checked = update.auto_check !== false;
    auto.disabled = state.updateBusy || status === "installing";
  }
  setUpdateText("#updates-last-check", updateCheckTime(update.last_check_at));
  const preview = $("#updates-preview");
  if (preview) {
    preview.textContent = update.mock
      ? "Mock update mode is on. No files are downloaded or installed."
      : !desktopUpdatesAllowed()
        ? "Preview mode cannot install updates. Use the installed desktop app to install."
        : "";
    preview.hidden = !preview.textContent;
  }
  const check = $("#updates-check");
  if (check) check.disabled = busy || state.updateBusy;
  const settingsAction = $("#updates-action");
  if (settingsAction) {
    settingsAction.hidden =
      !update.version ||
      !["available", "downloading", "ready", "installing", "error"].includes(
        status,
      );
    settingsAction.textContent = actionText;
    settingsAction.disabled =
      state.updateBusy ||
      busy ||
      (status === "ready" && !updatesInstallable(update));
  }
  const show = $("#updates-show");
  if (show) show.hidden = !update.version;
}

function acceptUpdate(snapshot) {
  if (!snapshot || typeof snapshot !== "object") return;
  state.update = snapshot.update || snapshot;
  if (state.data) state.data.update = state.update;
  renderUpdate();
}

async function updateCommand(operation, payload) {
  if (state.updateBusy) return false;
  if (operation === "install_update" && !updatesInstallable(state.update))
    return false;
  state.updateBusy = true;
  renderUpdate();
  try {
    const result = await api(operation, payload);
    if (operation === "install_update") {
      if (result === false)
        throw new Error(
          "Installation did not start. Try again from App updates.",
        );
      state.update = { ...(state.update || {}), status: "installing", error: "" };
      if (state.data) state.data.update = state.update;
      return true;
    }
    acceptUpdate(result);
    return true;
  } catch (error) {
    if (operation === "install_update") modalError(error.message);
    else toast(error.message, true);
    return false;
  } finally {
    state.updateBusy = false;
    renderUpdate();
  }
}

function openUpdateDetails() {
  const update = state.update;
  if (!update?.version) return;
  const items = updateChangelog(update);
  const notes =
    update.notes || items.map((item) => `- ${item}`).join("\n") ||
    "Release notes are not available yet.";
  modal(
    `Release ${esc(update.version)}`,
    `Installed version: ${esc(update.current_version || state.data.build.version)}`,
    `${update.published_at ? `<p class="field-help">Published: ${esc(update.published_at)}</p>` : ""}<div class="release-notes" tabindex="0" aria-label="Full release notes">${esc(notes)}</div><div class="modal-footer"><button data-close>Close details</button></div>`,
  );
}

function confirmUpdateInstall() {
  if (
    !updatesInstallable(state.update) ||
    state.updateBusy ||
    state.update?.status !== "ready"
  )
    return;
  if (state.dirty) {
    modal(
      "Save config before installing",
      "Your config changes are not saved yet.",
      `<p>Save your changes in Config Editor, then choose Install update again. Installation waits until config is saved.</p><div class="modal-footer"><button data-close>Cancel</button><button id="update-open-config" class="primary">Open Config Editor</button></div>`,
    );
    $("#update-open-config").onclick = () => {
      closeModal();
      location.hash = "config";
    };
    return;
  }
  modal(
    "Install update now?",
    `Version ${esc(state.update.version)}`,
    `<p>Installing stops all running scripts and closes the app. The app opens again automatically when the update finishes. Your config, profiles, and logs are kept.</p><p id="modal-error" class="form-error" role="alert"></p><div class="modal-footer"><button data-close>Cancel</button><button id="update-confirm-install" class="primary">Stop scripts and install</button></div>`,
  );
  $("#update-confirm-install").onclick = async () => {
    if (
      state.dirty ||
      state.update?.status !== "ready" ||
      !updatesInstallable(state.update)
    ) {
      modalError(
        "Status changed. Close the dialog, save config if needed, then try again.",
      );
      return;
    }
    const button = $("#update-confirm-install");
    button.disabled = true;
    if (await updateCommand("install_update")) closeModal();
    else button.disabled = false;
  };
}

function bindUpdateSettings() {
  const auto = $("#updates-auto-check");
  if (auto)
    auto.onchange = async () => {
      const desired = auto.checked;
      if (state.update) state.update.auto_check = desired;
      const ok = await updateCommand("set_update_auto_check", {
        auto_check: desired,
      });
      if (!ok && state.update) {
        state.update.auto_check = !desired;
        renderUpdate();
      }
    };
  const check = $("#updates-check");
  if (check) check.onclick = () => updateCommand("check_update");
  const show = $("#updates-show");
  if (show) show.onclick = openUpdateDetails;
  const action = $("#updates-action");
  if (action) action.onclick = handleUpdateAction;
}

function handleUpdateAction() {
  if (state.update?.status === "ready") confirmUpdateInstall();
  else if (state.update?.status === "installing") return;
  else
    updateCommand(
      state.update?.status === "error" ? "check_update" : "download_update",
    );
}

function renderPage(animate = false) {
  if (!state.data) return;
  const renderers = {
    dashboard: renderDashboard,
    library: renderLibrary,
    config: renderConfig,
    accounts: renderAccounts,
    settings: renderSettings,
    runner: renderRunner,
    console: renderConsole,
  };
  $("#view").innerHTML = renderers[state.page]();
  if (state.page === "settings")
    $(".page-heading", $("#view")).insertAdjacentHTML("afterend", renderUpdateSettings());
  $("#view").classList.toggle("view-enter", animate);
  const label =
    state.page === "runner"
      ? `Runner / ${scriptName(state.runnerId)}`
      : pageNames[state.page];
  $("#page-label").textContent = label;
  document.title = `${label} | gta-script-hub`;
  $$("nav [data-page]").forEach((link) => {
    const selected =
      link.dataset.page === state.page ||
      (state.page === "runner" && link.dataset.page === "dashboard");
    link.classList.toggle("active", selected);
    if (selected) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
    link.setAttribute("aria-label", pageNames[link.dataset.page]);
    link.title = pageNames[link.dataset.page];
  });
  document.body.classList.toggle("console-page", state.page === "console");
  bindPage();
  updateRuntime();
  renderUpdate();
}

function bindPage() {
  $$("[data-auth]").forEach((button) => (button.onclick = openAuth));
  $$("[data-add]").forEach((button) => (button.onclick = openAddScript));
  $$("[data-template]").forEach((button) => (button.onclick = createTemplate));
  $$("[data-filter]").forEach(
    (button) =>
      (button.onclick = () => {
        state.filter = button.dataset.filter;
        renderPage();
      }),
  );
  const search = $("#script-search");
  if (search)
    search.addEventListener("input", () => {
      state.search = search.value;
      refreshList();
    });
  $$("[data-stop-all]").forEach(
    (button) =>
      (button.onclick = () =>
        perform("stop_all", {}, "Permintaan Stop All dikirim.")),
  );
  $$("[data-switch]").forEach(
    (button) => (button.onclick = () => switchProfile(button.dataset.switch)),
  );
  $$("[data-sign-out]").forEach(
    (button) =>
      (button.onclick = async () => {
        try {
          replaceBootstrap(await api("sign_out"));
          toast("Keluar dari profil lokal.");
        } catch (error) {
          toast(error.message, true);
        }
      }),
  );
  bindList();
  if (state.page === "config") bindConfig();
  if (state.page === "settings") bindUpdateSettings();
  if (state.page === "runner") bindRunner();
  if (state.page === "console") bindConsole();
  syncSessionSlot();
  const motion = $("#motion-setting");
  if (motion)
    motion.onchange = () => {
      document.body.classList.toggle("no-motion", !motion.checked);
      savePreference("motion", motion.checked ? "on" : "off");
    };
}

function miningBlocker(mode) {
  if (!currentProfile()) return "Pilih profil lokal untuk menjalankan Auto Mining.";
  if (state.data.automine_error) return state.data.automine_error;
  if (mode === "full" && state.data.automine.dx_per_degree == null)
    return "Pilih mode Kalibrasi, lalu simpan DX per derajat sebelum mengaktifkan input game.";
  return "";
}

function updateMiningGuide() {
  const guide = $("#mine-guide");
  if (!guide) return;
  const mode = $("#runner-mode").value;
  const { hotkey_toggle: toggle, hotkey_quit: quit, calibration_dx: dx } = state.data.automine;
  const hints = {
    "dry-run": `Dry-run hanya membaca layar. Agar karakter bergerak, pilih Otomatis sebelum Mulai. Di GTA, ${toggle} untuk mulai atau jeda, ${quit} untuk keluar.`,
    calibrate: `Di GTA, tekan ${toggle} berulang untuk menggeser kamera ${dx} DX per langkah. Saat berputar 180° ke kanan, tekan ${quit}. Salin dx_per_degree terakhir dari log.`,
    full: `Setelah klik Mulai, kembali ke GTA. Saat teks ALT peleburan terlihat, tekan ${toggle} untuk menggerakkan karakter. Tekan ${toggle} lagi untuk jeda atau ${quit} untuk keluar.`,
  };
  const blocker = miningBlocker(mode);
  guide.textContent = blocker || hints[mode];
  guide.classList.toggle("blocked", Boolean(blocker));
  updateRunnerControls();
}

function bindRunner() {
  const id = state.runnerId;
  const mode = $("#runner-mode");
  if (mode && id === miningId) {
    mode.disabled = activeStates.has(statusOf(id));
    mode.setAttribute("aria-describedby", "mine-guide");
    mode.onchange = () => {
      state.modes[id] = mode.value;
      updateMiningGuide();
    };
    updateMiningGuide();
  } else if (mode) {
    mode.onchange = () => { state.modes[id] = mode.value; };
  }
  $$("[data-runner-action]").forEach((button) => {
    button.onclick = async () => {
      const action = button.dataset.runnerAction;
      if (action === "pause" || action === "resume") {
        const result = await perform(
          action,
          { script_id: id },
          action === "pause" ? "Sesi dijeda." : "Sesi dilanjutkan.",
        );
        if (result !== null) renderPage();
        return;
      }
      await runAction(action, id, mode?.value);
      renderPage();
    };
  });
  const sound = $("#runner-sound");
  if (sound)
    sound.onchange = () =>
      savePreference("runner-sound", sound.checked ? "on" : "off");
  const reload = $("#runner-reload");
  if (reload)
    reload.onclick = async () => {
      reload.disabled = true;
      try {
        replaceBootstrap(await api("bootstrap"));
        toast(`Config dan status ${scriptName(state.runnerId)} dimuat ulang.`);
      } catch (error) {
        toast(error.message, true);
      } finally {
        reload.disabled = false;
      }
    };
}

function refreshRunnerLog() {
  const output = $("#runner-log");
  if (!output) return;
  const nearBottom =
    output.scrollHeight - output.scrollTop - output.clientHeight < 48;
  output.innerHTML = runnerLogContent(state.runnerId);
  if (nearBottom) output.scrollTop = output.scrollHeight;
  const count = $(".runner-log-foot span");
  if (count) count.textContent = `${runnerLogs(state.runnerId).length} baris`;
}

function bindConsole() {
  fillLogFilters();
  if (state.logFilter) {
    $("#log-script").value = state.logFilter;
    state.logFilter = null;
  }
  renderLogs();
  if (state.expanded) $("#console-panel").classList.add("console-expanded");
  $("#log-script").onchange = renderLogs;
  $("#log-level").onchange = renderLogs;
  $("#clear-logs").onclick = () => {
    state.logs = [];
    renderLogs();
    toast("Tampilan log dibersihkan. Riwayat engine tetap bisa diekspor.");
  };
  $("#export-logs").onclick = async () => {
    try {
      const result = await api("export_logs", {
        script_id: $("#log-script").value,
      });
      toast(`${result.count} baris diekspor ke ${result.path}`);
    } catch (error) {
      toast(error.message, true);
    }
  };
  $("#expand-console").onclick = () => {
    state.expanded = !state.expanded;
    $("#console-panel").classList.toggle("console-expanded", state.expanded);
    $("#expand-console").setAttribute("aria-expanded", String(state.expanded));
    $("#expand-console").setAttribute(
      "aria-label",
      state.expanded ? "Kecilkan console" : "Perbesar console",
    );
  };
  $("#follow-logs").onclick = () => {
    setFollow(!state.follow);
    if (state.follow) renderLogs();
  };
  const output = $("#log-output");
  output.addEventListener(
    "wheel",
    (event) => {
      if (event.deltaY < 0) setFollow(false);
    },
    { passive: true },
  );
  output.addEventListener("keydown", (event) => {
    if (["PageUp", "ArrowUp", "Home"].includes(event.key)) setFollow(false);
  });
  output.addEventListener("pointerdown", () => {
    if (output.scrollHeight > output.clientHeight) setFollow(false);
  });
}

function refreshList() {
  if ($("#script-grid")) $("#script-grid").innerHTML = gridContent();
  if ($("#library-list")) $("#library-list").innerHTML = libraryContent();
  bindList();
  updateRuntime();
}
function bindList() {
  $$('[data-auto-restart]').forEach((input) => {
    input.onchange = () => toggleScriptAutoRestart(input);
  });
  $$("[data-action]").forEach(
    (button) =>
      (button.onclick = () =>
        runAction(button.dataset.action, button.dataset.script)),
  );
  $$("[data-details]").forEach(
    (button) => (button.onclick = () => openDetails(button.dataset.details)),
  );
  $$("[data-favorite]").forEach(
    (button) =>
      (button.onclick = () => toggleFavorite(button.dataset.favorite)),
  );
  $$("[data-clear-filter]").forEach(
    (button) =>
      (button.onclick = () => {
        state.search = "";
        state.filter = "all";
        renderPage();
      }),
  );
  $$("[data-add]").forEach((button) => (button.onclick = openAddScript));
}

async function toggleScriptAutoRestart(input) {
  const id = input.dataset.autoRestart;
  const previous = state.data.config.script_auto_restart?.[id] ?? state.data.config.auto_restart;
  const profileId = state.data.current_profile_id;
  const hadFocus = document.activeElement === input;
  input.disabled = true;
  try {
    const config = await api("set_script_auto_restart", {
      script_id: id,
      enabled: input.checked,
    });
    if (state.data.current_profile_id !== profileId) return;
    state.data.config = config;
    if (state.configDraft) {
      state.configDraft.script_auto_restart = structuredClone(config.script_auto_restart);
    }
    const value = $(".restart-value", input.closest("label"));
    value.textContent = input.checked ? "Aktif" : "Nonaktif";
    toast(`${scriptName(id)}: auto-restart ${input.checked ? "aktif" : "nonaktif"}. Berlaku pada Run/Restart berikutnya.`);
  } catch (error) {
    input.checked = previous;
    toast(error.message, true);
  } finally {
    input.disabled = !currentProfile();
    if (hadFocus && input.isConnected && document.activeElement === document.body) input.focus();
  }
}

async function perform(operation, payload, success) {
  try {
    const result = await api(operation, payload);
    if (success) toast(success);
    await pollOnce();
    return result;
  } catch (error) {
    toast(error.message, true);
    return null;
  }
}
async function runAction(action, id, runnerMode) {
  const buttons = $$(`[data-script="${id}"]`);
  buttons.forEach((button) => (button.disabled = true));
  try {
    await api(action, {
      script_id: id,
      mode: runnerMode || (id === miningId ? "dry-run" : state.modes[id]) ||
        state.data.scripts.find((s) => s.id === id).modes[0].id,
    });
    toast(
      `${scriptName(id)}: ${action === "start" ? "Run diminta" : action === "stop" ? "Stop diminta" : "Restart diminta"}.`,
    );
    await pollOnce();
  } catch (error) {
    toast(error.message, true);
  } finally {
    buttons.forEach((button) => (button.disabled = false));
    updateRuntime();
  }
}

function updateRuntime() {
  const active = activeEntries().length;
  const total = $("#active-total");
  if (total) total.textContent = active;
  const lock = $("#lock-count");
  if (lock) lock.textContent = active ? 1 : 0;
  const lockPill = $("#lock-pill");
  if (lockPill) lockPill.dataset.state = active ? "locked" : "free";
  const indicator = $("#console-indicator");
  if (indicator)
    indicator.textContent = active ? `${active} ACTIVE` : "READY";
  $$("[data-script-status]").forEach((node) => {
    const status = statusOf(node.dataset.scriptStatus);
    node.dataset.status = status;
    $("span:last-child", node).textContent = stateNames[status];
  });
  $$("[data-card]").forEach((cardNode) => {
    const id = cardNode.dataset.card,
      status = statusOf(id),
      active = activeStates.has(status),
      button = $("[data-action]", cardNode);
    cardNode.dataset.state = status;
    const action = active ? "stop" : "start";
    if (button.dataset.action !== action) {
      button.dataset.action = action;
      button.innerHTML = `${icon(active ? "stop" : "play")}<span>${active ? "Stop Script" : esc(button.dataset.startLabel)}</span>`;
    }
    button.className = active ? "stop-button" : "run-button";
    button.title = `${active ? "Hentikan" : "Jalankan"} ${scriptName(id)}`;
    button.disabled = status === "stopping";
  });
  $$("[data-stop-all]").forEach((button) => (button.disabled = !active));
  $$('[data-details="automine"]').forEach((button) => {
    button.disabled = activeStates.has(statusOf(miningId));
    button.title = button.disabled ? "Hentikan sesi untuk mengubah pengaturan" : "Kalibrasi & hotkey";
  });
  syncSessionSlot();
  updateRunnerControls();
}

function updateRunnerControls() {
  if (state.page !== "runner" || !state.runnerId) return;
  const status = statusOf(state.runnerId),
    active = activeStates.has(status);
  $$("[data-runner-action]").forEach((button) => {
    const action = button.dataset.runnerAction;
    button.disabled =
      action === "start"
        ? active
        : action === "pause"
          ? status !== "running"
          : action === "resume"
            ? status !== "paused"
            : !active;
    if (state.runnerId === miningId && (action === "start" || action === "restart"))
      button.disabled ||= !!miningBlocker($("#runner-mode").value);
  });
}

function validateConfig(config) {
  if (!config || typeof config !== "object" || Array.isArray(config))
    throw new Error("JSON harus berupa objek.");
  if (Object.keys(config).some((key) => !(key in state.data.defaults)))
    throw new Error("Config memiliki key yang tidak dikenal.");
  for (const [key, , min, max] of numberFields)
    if (
      !Number.isInteger(config[key]) ||
      config[key] < min ||
      config[key] > max
    )
      throw new Error(`${key}: isi bilangan bulat ${min} sampai ${max}.`);
  if (
    typeof config.inventory_command !== "string" ||
    !/^\/?[a-zA-Z0-9_ ]{1,32}$/.test(config.inventory_command)
  )
    throw new Error("Inventory command tidak valid.");
  if (
    typeof config.target_process !== "string" ||
    !/^[\w .-]{1,75}\.exe$/.test(config.target_process)
  )
    throw new Error("Target process harus nama file .exe.");
  if (typeof config.auto_restart !== "boolean")
    throw new Error("auto_restart harus boolean.");
  const overrides = config.script_auto_restart === undefined ? {} : config.script_auto_restart;
  if (
    !overrides || typeof overrides !== "object" || Array.isArray(overrides) ||
    Object.keys(overrides).length > 100 ||
    Object.entries(overrides).some(([id, value]) =>
      !/^[a-z0-9][a-z0-9-]{1,59}$/.test(id) || typeof value !== "boolean")
  )
    throw new Error("script_auto_restart harus berisi ID skrip dan boolean, maksimal 100 skrip.");
  if (
    !Array.isArray(config.favorite_scripts) ||
    config.favorite_scripts.some(
      (id) => typeof id !== "string" || id.length > 60,
    ) ||
    config.favorite_scripts.length > 100
  )
    throw new Error("favorite_scripts harus berupa array ID skrip.");
  validateFishing(config.autofish);
  return config;
}

const fishingLabels = {
  key_hold_ms: "Lama menahan tombol (ms)",
  key_gap_ms: "Jeda antar tombol (ms)",
  mouse_move_settle_ms: "Jeda setelah gerak mouse (ms)",
  open_attempts: "Percobaan membuka inventory",
  open_timeout_ms: "Timeout membuka inventory (ms)",
  reset_delay_ms: "Jeda reset chat (ms)",
  bait_click_delay_ms: "Jeda setelah klik umpan (ms)",
  use_retry_ms: "Jeda retry Gunakan (ms)",
  inv_ready_timeout_ms: "Timeout panel inventory siap (ms)",
  inv_settle_ms: "Settle panel inventory (ms)",
  inv_ready_frames: "Frame stabil inventory",
  worm_click_hold_ms: "Hold klik umpan (ms)",
  use_verify_timeout_ms: "Timeout verifikasi Gunakan (ms)",
  phase_stuck_timeout_ms: "Timeout fase macet (ms)",
  window_grace_ms: "Toleransi fokus hilang (ms)",
  post_fish_settle_ms: "Settle prompt pasca-mancing (ms)",
  post_fish_hold_ms: "Hold ALT/N/Y (ms)",
  post_fish_gap_ms: "Jeda ALT→N→Y (ms)",
  post_fish_verify_ms: "Verifikasi prompt (ms)",
  post_fish_attempts: "Retry ALT/N/Y",
  post_fish_timeout_ms: "Timeout prompt pasca-mancing (ms)",
  reset_stable_ms: "Stabil sebelum recast (ms)",
  retry_same_key_ms: "Jeda ulang tombol mini-game (ms)",
  bite_end_gap_ms: "Jeda akhir gigitan (ms)",
  pending_timeout_ms: "Timeout menunggu bar (ms)",
  cast_loss_timeout_ms: "Timeout bar hilang (ms)",
  after_catch_delay_ms: "Jeda setelah tangkapan (ms)",
  idle_delay_ms: "Jeda idle (ms)",
  fail_retry_delay_ms: "Jeda siklus gagal (ms)",
  max_failed_cycles: "Batas siklus gagal",
  inventory_timeout_ms: "Timeout tes umpan (ms)",
};

function fishingFields(config) {
  const cfg = config.autofish;
  const numberFields = Object.entries(state.data.autofish_ranges)
    .map(
      ([key, [min, max]]) =>
        `<div class="field"><label for="af-${key}">${esc(fishingLabels[key] || key)}</label><input id="af-${key}" name="af_${key}" type="number" step="1" min="${min}" max="${max}" value="${cfg[key]}" required></div>`,
    )
    .join("");
  const texts = [
    [
      "target_processes",
      "Proses target fishing (pisahkan koma)",
      cfg.target_processes.join(", "),
    ],
    ["key_pool", "Tombol mini-game (pisahkan koma)", cfg.key_pool.join(", ")],
    ["bait_label", "Label template umpan", cfg.bait_label],
    ["hotkey_toggle", "Hotkey jeda / lanjut", cfg.hotkey_toggle],
    ["hotkey_quit", "Hotkey keluar", cfg.hotkey_quit],
    [
      "bait_cell",
      "Koordinat umpan [x,y] atau null",
      JSON.stringify(cfg.bait_cell),
    ],
    [
      "use_button",
      "Koordinat Gunakan [x,y] atau null",
      JSON.stringify(cfg.use_button),
    ],
    [
      "calibration_profiles",
      "Profil kalibrasi (JSON)",
      JSON.stringify(cfg.calibration_profiles),
    ],
  ];
  return `<details class="panel fishing-settings"><summary>Auto Fishing · pengaturan hasil migrasi</summary><p class="field-help">Perintah inventory dan jeda chat memakai field bersama di bawah. Auto Fishing memakai daftar proses di bagian ini. Monitor dan Auto Mining memakai Target process di bawah. Simpan sebelum Run/Restart.</p><p class="field-help">Template yang dapat diedit: <code>${esc(state.data.autofish_assets)}</code>. File dengan nama yang sama tidak ditimpa saat aplikasi dibuka.</p><div class="field-grid">${texts.map(([key, label, value]) => `<div class="field"><label for="af-${key}">${label}</label><input id="af-${key}" name="af_${key}" value="${esc(value)}" required></div>`).join("")}<div class="field"><label for="af-match_threshold">Ambang template (0.4–0.99)</label><input id="af-match_threshold" name="af_match_threshold" type="number" step="0.001" min="0.4" max="0.99" value="${cfg.match_threshold}" required></div><div class="field"><label for="af-widescreen">Layar lebar (widescreen)</label><select id="af-widescreen" name="af_widescreen" required><option value="auto" ${cfg.widescreen === "auto" ? "selected" : ""}>Otomatis</option><option value="off" ${cfg.widescreen === "off" ? "selected" : ""}>Mati (4:3)</option><option value="on" ${cfg.widescreen === "on" ? "selected" : ""}>Hidup (lebar)</option></select></div><div class="field"><label for="af-input_mode">Metode keystroke</label><select id="af-input_mode" name="af_input_mode" required><option value="vk" ${cfg.input_mode === "vk" ? "selected" : ""}>VK + scancode (default)</option></select></div>${numberFields}</div><label class="checkbox-field"><input type="checkbox" name="af_cast_enabled" ${cfg.cast_enabled ? "checked" : ""}>Buka inventory otomatis pada mode lengkap</label><label class="checkbox-field"><input type="checkbox" name="af_beep_on_stop" ${cfg.beep_on_stop ? "checked" : ""}>Bunyi saat berhenti</label><label class="checkbox-field"><input type="checkbox" name="af_adaptive_pacing" ${cfg.adaptive_pacing ? "checked" : ""}>Pacing adaptif (sesuaikan FPS dan latency)</label><label class="checkbox-field"><input type="checkbox" name="af_debug_overlay" ${cfg.debug_overlay ? "checked" : ""}>Simpan overlay debug beranotasi</label><label class="checkbox-field"><input type="checkbox" name="af_post_fish_enabled" ${cfg.post_fish_enabled ? "checked" : ""}>Kirim ALT → N → Y setelah memancing</label></details>`;
}

const LEGACY_FISHING_KEYS = new Set([
  "worm_select_retries",
  "worm_verify_timeout_ms",
  "key_retry_max",
  "key_retry_backoff_ms",
  "key_retry_max_interval_ms",
  "key_stuck_reset_ms",
]);

function validateFishing(cfg) {
  const defaults = state.data.defaults.autofish;
  if (
    !cfg ||
    typeof cfg !== "object" ||
    Array.isArray(cfg) ||
    Object.keys(cfg).some(
      (key) => !(key in defaults) && !LEGACY_FISHING_KEYS.has(key),
    )
  )
    throw new Error("Bagian autofish tidak valid.");
  for (const [key, [min, max]] of Object.entries(state.data.autofish_ranges))
    if (!Number.isInteger(cfg[key]) || cfg[key] < min || cfg[key] > max)
      throw new Error(
        `autofish.${key}: isi bilangan bulat ${min} sampai ${max}.`,
      );
  for (const key of ["cast_enabled", "beep_on_stop", "adaptive_pacing", "debug_overlay", "post_fish_enabled"])
    if (typeof cfg[key] !== "boolean")
      throw new Error(`autofish.${key} harus boolean.`);
  if (!["auto", "on", "off"].includes(cfg.widescreen))
    throw new Error("autofish.widescreen harus auto, on, atau off.");
  if (!["scan", "vk"].includes(cfg.input_mode))
    throw new Error("autofish.input_mode harus scan atau vk.");
  if (
    !cfg.calibration_profiles ||
    typeof cfg.calibration_profiles !== "object" ||
    Array.isArray(cfg.calibration_profiles) ||
    Object.keys(cfg.calibration_profiles).length > 64
  )
    throw new Error("autofish.calibration_profiles harus objek maksimal 64 profil.");
  if (
    typeof cfg.match_threshold !== "number" ||
    !Number.isFinite(cfg.match_threshold) ||
    cfg.match_threshold < 0.4 ||
    cfg.match_threshold > 0.99
  )
    throw new Error("Ambang template harus 0.4 sampai 0.99.");
  for (const key of ["hotkey_toggle", "hotkey_quit"])
    if (
      typeof cfg[key] !== "string" ||
      !/^(F([1-9]|1[0-9]|2[0-4])|[A-Z0-9]|ALT|CTRL|SHIFT|SPACE|ENTER|ESC|TAB)$/i.test(
        cfg[key],
      )
    )
      throw new Error(`autofish.${key} tidak didukung.`);
  if (cfg.hotkey_toggle.toUpperCase() === cfg.hotkey_quit.toUpperCase())
    throw new Error("Hotkey jeda dan keluar harus berbeda.");
  if (
    typeof cfg.bait_label !== "string" ||
    !/^[a-z0-9_]{1,32}$/i.test(cfg.bait_label)
  )
    throw new Error("Nama template umpan tidak valid.");
  for (const key of ["target_processes", "key_pool"])
    if (
      !Array.isArray(cfg[key]) ||
      !cfg[key].length ||
      cfg[key].length > 8 ||
      cfg[key].some(
        (item) =>
          typeof item !== "string" ||
          !(
            key === "key_pool"
              ? /^[a-z0-9_]{1,32}$/i
              : /^[a-z0-9_ .-]{1,60}\.exe$/i
          ).test(item),
      )
    )
      throw new Error(`autofish.${key} tidak valid.`);
  for (const key of ["bait_cell", "use_button"])
    if (
      cfg[key] !== null &&
      (!Array.isArray(cfg[key]) ||
        cfg[key].length !== 2 ||
        cfg[key].some(
          (n) => typeof n !== "number" || !Number.isFinite(n) || n < 0 || n > 1,
        ))
    )
      throw new Error(`${key}: isi null atau [x,y] dengan nilai 0 sampai 1.`);
}

function readFishingForm(form) {
  const cfg = {};
  for (const key of Object.keys(state.data.defaults.autofish)) {
    const field = form.elements[`af_${key}`];
    if (["target_processes", "key_pool"].includes(key))
      cfg[key] = field.value
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
    else if (["bait_cell", "use_button", "calibration_profiles"].includes(key))
      cfg[key] = JSON.parse(field.value);
    else if (field.type === "checkbox") cfg[key] = field.checked;
    else if (field.type === "number")
      cfg[key] = field.value === "" ? null : Number(field.value);
    else cfg[key] = field.value;
  }
  return cfg;
}

function syncFishingForm(form, cfg) {
  for (const [key, value] of Object.entries(cfg)) {
    const field = form.elements[`af_${key}`];
    if (!field) continue;
    if (field.type === "checkbox") field.checked = value;
    else
      field.value = ["target_processes", "key_pool"].includes(key)
        ? value.join(", ")
        : ["bait_cell", "use_button", "calibration_profiles"].includes(key)
          ? JSON.stringify(value)
          : value;
  }
}
function configFeedback(error = "") {
  $("#config-error").textContent = error;
  $("#json-status").textContent = error ? "INVALID" : "VALID";
  $("#config-unsaved").textContent = state.dirty
    ? "Perubahan belum disimpan"
    : "";
  $("#config-form [type=submit]").disabled = !!error || !currentProfile();
}
function bindConfig() {
  const form = $("#config-form"),
    editor = $("#json-editor");
  form.insertAdjacentHTML(
    "afterbegin",
    fishingFields(state.configDraft || state.data.config),
  );
  form.addEventListener("input", (event) => {
    if (event.target === editor) return;
    const value = structuredClone(state.configDraft || state.data.config);
    for (const [name] of numberFields)
      value[name] =
        form.elements[name].value === ""
          ? null
          : Number(form.elements[name].value);
    value.inventory_command = form.elements.inventory_command.value;
    value.target_process = form.elements.target_process.value;
    value.auto_restart = form.elements.auto_restart.checked;
    state.dirty = true;
    try {
      value.autofish = readFishingForm(form);
      editor.value = JSON.stringify(value, null, 2);
      state.configDraft = value;
      validateConfig(value);
      configFeedback();
    } catch (error) {
      configFeedback(error.message);
    }
  });
  editor.addEventListener("input", () => {
    state.dirty = true;
    try {
      const value = validateConfig(JSON.parse(editor.value));
      state.configDraft = value;
      syncFishingForm(form, value.autofish);
      for (const [name] of numberFields)
        form.elements[name].value = value[name];
      form.elements.inventory_command.value = value.inventory_command;
      form.elements.target_process.value = value.target_process;
      form.elements.auto_restart.checked = value.auto_restart;
      configFeedback();
    } catch (error) {
      configFeedback(`JSON tidak valid: ${error.message}`);
    }
  });
  form.onsubmit = async (event) => {
    event.preventDefault();
    try {
      const value = validateConfig(JSON.parse(editor.value));
      state.data.config = await api("save_config", { config: value });
      state.dirty = false;
      state.configDraft = null;
      toast("Config disimpan untuk profil aktif. Berlaku pada Run berikutnya.");
      renderPage();
    } catch (error) {
      configFeedback(error.message);
    }
  };
  $("#reset-config").onclick = () => {
    state.configDraft = structuredClone(state.data.defaults);
    state.dirty = true;
    renderPage();
    toast("Form direset. Klik Save Config untuk menyimpan.");
  };
}

async function toggleFavorite(id) {
  if (!currentProfile()) {
    toast("Buat atau pilih profil untuk menyimpan favorit.", true);
    return;
  }
  const favorites = new Set(state.data.config.favorite_scripts);
  favorites.has(id) ? favorites.delete(id) : favorites.add(id);
  try {
    state.data.config = await api("save_config", {
      config: { ...state.data.config, favorite_scripts: [...favorites] },
    });
    refreshList();
  } catch (error) {
    toast(error.message, true);
  }
}

function modal(title, subtitle, content) {
  const dialog = $("#modal");
  state.modalTrigger = document.activeElement;
  $("#modal-content").innerHTML =
    `<header class="modal-header"><div><h2 id="modal-title">${title}</h2><p>${subtitle}</p></div><button class="icon-button" data-close aria-label="Tutup dialog">${icon("close")}</button></header><div class="modal-body">${content}</div>`;
  $$("[data-close]", dialog).forEach((button) => (button.onclick = closeModal));
  dialog.classList.remove("closing");
  dialog.showModal();
  const first = $("input:not([type=hidden]),select,textarea", dialog);
  if (first) first.focus();
}
function closeModal() {
  const dialog = $("#modal");
  if (!dialog.open || state.closingModal) return;
  state.closingModal = true;
  dialog.classList.add("closing");
  setTimeout(
    () => {
      dialog.close();
      dialog.classList.remove("closing");
      state.closingModal = false;
      if (state.modalTrigger?.isConnected) state.modalTrigger.focus();
    },
    document.body.classList.contains("no-motion") ? 0 : 140,
  );
}
function modalError(message) {
  const node = $("#modal-error");
  if (node) node.textContent = message;
  else toast(message, true);
}

function openAuth() {
  const profile = currentProfile();
  modal(
    "Account & Profiles",
    "Profil lokal di perangkat ini. Tidak memerlukan password.",
    `${state.data.profiles.length ? `<div class="modal-choices">${state.data.profiles.map((p) => `<button class="profile-row ${p.id === profile?.id ? "active" : ""}" data-modal-switch="${esc(p.id)}"><span class="avatar">${esc(initials(p.username))}</span><span class="profile-details"><strong>${esc(p.username)}</strong><span class="muted"> · ${esc(p.server)}</span></span>${p.id === profile?.id ? icon("check") : icon("switch")}</button>`).join("")}</div><div class="modal-divider">ATAU TAMBAH PROFIL</div>` : ""}<form id="auth-form"><div class="field"><label for="username">Username</label><input id="username" name="username" placeholder="Nama profil kamu" minlength="2" maxlength="48" required autocomplete="off"></div><div class="field"><label for="account-server">Server target</label><input id="account-server" name="server" placeholder="Nama server tujuan" minlength="2" maxlength="64" required></div><p class="field-help">Setiap profil memiliki config.json dan daftar favorit sendiri.</p><p id="modal-error" class="form-error" role="alert"></p><div class="modal-footer"><button type="button" data-close>Batal</button><button type="submit" class="primary">Buat & masuk</button></div></form>`,
  );
  $$("[data-close]", $("#modal")).forEach(
    (button) => (button.onclick = closeModal),
  );
  $$("[data-modal-switch]").forEach(
    (button) =>
      (button.onclick = () => switchProfile(button.dataset.modalSwitch, true)),
  );
  $("#auth-form").onsubmit = async (event) => {
    event.preventDefault();
    const button = $("[type=submit]", event.target);
    button.disabled = true;
    try {
      const data = await api("add_profile", {
        username: $("#username").value,
        server: $("#account-server").value,
      });
      replaceBootstrap(data);
      closeModal();
      toast("Profil lokal dibuat dan preset dimuat.");
    } catch (error) {
      modalError(error.message);
    } finally {
      button.disabled = false;
    }
  };
}
async function switchProfile(id, fromModal = false) {
  try {
    replaceBootstrap(await api("switch_profile", { profile_id: id }));
    if (fromModal) closeModal();
    toast("Profil diganti. Preset akun aktif dimuat.");
  } catch (error) {
    fromModal ? modalError(error.message) : toast(error.message, true);
  }
}

function openAddScript() {
  modal(
    "Add Script",
    "Daftarkan modul Python ke library lokal.",
    `<form id="add-form"><div class="field"><label for="script-name">Nama skrip</label><input id="script-name" name="name" placeholder="Contoh: Auto Lumberjack" maxlength="64" required></div><div class="field"><label for="script-source">File entry (.py)</label><div class="file-picker"><input id="script-source" name="source" placeholder="C:\\Scripts\\modul_saya.py" required><button type="button" id="browse-script">${icon("folder")} Pilih</button></div><span class="field-help">File disalin ke folder scripts pada data aplikasi.</span></div><div class="field"><label for="script-category">Kategori</label><select id="script-category" name="category"><option>Custom</option><option>Otomatisasi</option><option>Utilitas</option></select></div><div class="field"><label for="script-description">Deskripsi</label><textarea id="script-description" name="description" rows="2" maxlength="240" placeholder="Apa yang dikerjakan skrip ini?"></textarea></div><p class="import-note">Skrip berjalan sebagai kode Python dengan akses akun Windows kamu. Impor file yang kamu percaya. Library pihak ketiga perlu disertakan saat build.</p><p id="modal-error" class="form-error" role="alert"></p><div class="modal-footer"><button type="button" id="template-in-modal">Buat template</button><button type="submit" class="primary">${icon("plus")} Add Script</button></div></form>`,
  );
  $("#browse-script").onclick = async () => {
    try {
      const selected = await api("select_file");
      if (selected.path) $("#script-source").value = selected.path;
    } catch (error) {
      modalError(error.message);
    }
  };
  $("#template-in-modal").onclick = async () => {
    await createTemplate();
  };
  $("#add-form").onsubmit = async (event) => {
    event.preventDefault();
    const button = $("[type=submit]", event.target);
    button.disabled = true;
    try {
      const entry = await api("add_script", {
        name: $("#script-name").value,
        source: $("#script-source").value,
        category: $("#script-category").value,
        description: $("#script-description").value,
      });
      state.data.scripts.push(entry);
      updateShell();
      renderPage();
      closeModal();
      toast(`${entry.name} ditambahkan ke library.`);
    } catch (error) {
      modalError(error.message);
    } finally {
      button.disabled = false;
    }
  };
}
async function createTemplate() {
  try {
    const entry = await api("create_template", { name: "Script Baru" });
    state.data.scripts.push(entry);
    updateShell();
    renderPage();
    if ($("#modal").open) closeModal();
    toast("Template dibuat. Path file tersedia di Script Library.");
  } catch (error) {
    toast(error.message, true);
  }
}

function openMiningSettings() {
  const profile = currentProfile();
  if (!profile) return openAuth();
  const { automine: preset, automine_ranges: ranges, automine_error: error } = state.data;
  if (error) {
    modal("Pengaturan Auto Mining", "Periksa automine.json pada folder profil.",
      `<p class="form-error" role="alert">${esc(error)}</p>
       <div class="modal-footer"><button data-close>Tutup</button></div>`);
    return;
  }

  function number(key, label) {
    const [min, max] = ranges[key] || [-200, 200];
    return `<div class="field">
      <label for="am-${key}">${label}</label>
      <input type="number" id="am-${key}" name="${key}" value="${esc(preset[key])}"
        min="${min}" max="${max}" step="${key === "calibration_dx" || key === "mine_stall_max_retries" ? 1 : "any"}"
        ${key === "dx_per_degree" ? 'placeholder="Belum diukur" aria-describedby="mine-dx-help"' : "required"}>
    </div>`;
  }

  function hotkey(key, label) {
    const options = Array.from({ length: 24 }, (_, i) => `F${i + 1}`);
    return `<div class="field">
      <label for="am-${key}">${label}</label>
      <select id="am-${key}" name="${key}">${options.map((value) =>
        `<option ${value === preset[key] ? "selected" : ""}>${value}</option>`).join("")}</select>
    </div>`;
  }

  modal(
    "Kalibrasi Auto Mining",
    `Profil ${esc(profile.username)}. Perubahan berlaku pada sesi berikutnya.`,
    `<form id="mine-form">
      <div class="field-grid">
        ${number("dx_per_degree", "DX per derajat")}
        ${number("calibration_dx", "Langkah kalibrasi (DX)")}
      </div>
      <p class="field-help" id="mine-dx-help">Biarkan DX per derajat kosong sampai kamera terukur. Di Runner, pilih Kalibrasi dan putar kamera 180° ke kanan. Masukkan nilai dari log beserta tandanya.</p>
      <div class="field-grid">
        ${hotkey("hotkey_toggle", "Mulai / jeda atau satu langkah")}
        ${hotkey("hotkey_quit", "Keluar dari sesi")}
      </div>
      <div class="field-grid">
        ${number("walk_mine_sec", "Simulasi ke tambang (detik)")}
        ${number("walk_smelter_sec", "Simulasi ke peleburan (detik)")}
      </div>
      <label class="checkbox-field"><input type="checkbox" name="stop_on_prompt" ${preset.stop_on_prompt ? "checked" : ""}> Gunakan petunjuk ALT visual untuk menentukan interaksi</label>
      <p class="field-help">Mode otomatis mengikuti posisi dan arah di radar. Durasi simulasi hanya berlaku untuk dry-run tanpa radar. Jika radar tidak terbaca saat mode otomatis, skrip akan dijeda.</p>
      <details>
        <summary>Putaran, deteksi dan batas waktu</summary>
        <div class="field-grid">
          ${number("mine_turn_deg", "Simulasi putaran ke tambang (°)")}
          ${number("turn_step_deg", "Sudut per langkah (°)")}
          ${number("zone_extra_sec", "Simulasi zona merah (detik)")}
          ${number("match_threshold", "Ambang kecocokan (0,8–1)")}
          ${number("target_timeout_sec", "Tunggu target merah (detik)")}
          ${number("smelt_timeout_sec", "Tunggu peleburan (detik)")}
          ${number("max_walk_sec", "Batas tanpa kemajuan (detik)")}
          ${number("mine_stall_recovery_sec", "Pemulihan macet (detik)")}
          ${number("mine_stall_max_retries", "Batas pemulihan macet")}
        </div>
        <p class="field-help">ALT ditekan berkala menuju batu dan berhenti saat pemindai terbuka. Setelah mendapat batu, karakter berbalik dan menjauh dari gundukan sebelum menekan ALT lagi menuju peleburan.</p>
        <label class="checkbox-field"><input type="checkbox" name="save_debug_frames" ${preset.save_debug_frames ? "checked" : ""}> Simpan PNG saat deteksi gagal. Gambar bisa memuat chat.</label>
      </details>
      <p id="modal-error" class="form-error" role="alert"></p>
      <div class="modal-footer"><button type="button" data-close>Batal</button><button type="submit" class="primary">${icon("check")} Simpan</button></div>
    </form>`,
  );
  const form = $("#mine-form");
  form.onsubmit = async (event) => {
    event.preventDefault();
    const settings = {};
    for (const field of form.elements) {
      if (!field.name) continue;
      if (field.type === "checkbox") settings[field.name] = field.checked;
      else if (field.type === "number") settings[field.name] = field.value === "" ? null : field.valueAsNumber;
      else settings[field.name] = field.value;
    }
    const submit = $('[type="submit"]', form);
    submit.disabled = true;
    try {
      const saved = await api("save_automine", { settings });
      if (profile.id !== currentProfile()?.id) return;
      state.data.automine = saved;
      updateMiningGuide();
      if (form.isConnected) closeModal();
      toast("Pengaturan Auto Mining disimpan untuk sesi berikutnya.");
    } catch (error) {
      if (form.isConnected) modalError(error.message);
      else toast(error.message, true);
    } finally {
      submit.disabled = false;
    }
  };
}

function openDetails(id) {
  if (id === miningId) return openMiningSettings();
  const script = state.data.scripts.find((s) => s.id === id),
    run = state.states[id];
  const path = script.custom
    ? `${state.data.data_dir}\\scripts\\${script.path}`
    : `scripts/${script.path}`;
  const runtimeDescription =
    script.id === "auto-fishing"
      ? "Engine fishing asli. Pilih Selftest untuk pemeriksaan tanpa input; mode lain mengirim input hanya ketika proses game target berada di depan. F8 jeda, F10 keluar (dapat diubah pada Config Editor)."
      : "Skrip Python custom.";
  modal(
    esc(script.name),
    esc(script.description),
    `<div class="field"><label for="script-mode">Mode eksekusi</label><select id="script-mode">${script.modes.map((m) => `<option value="${esc(m.id)}" ${(state.modes[id] || script.modes[0].id) === m.id ? "selected" : ""}>${esc(m.label)}</option>`).join("")}</select></div><dl class="info-list"><dt>Status</dt><dd>${badge(id)}</dd><dt>Entry</dt><dd><code>${esc(path)}</code></dd><dt>Worker PID</dt><dd>${run?.pid || "Belum aktif"}</dd><dt>Retries</dt><dd>${run?.retries || 0}</dd><dt>Mode runtime</dt><dd>${runtimeDescription}</dd></dl><p class="field-help">Mode dipakai pada Run atau Restart berikutnya. Preset timing diatur melalui Config Editor.</p><div class="modal-footer"><a class="button-link" id="details-runner" href="#runner/${esc(id)}">${icon("terminal")} Buka Runner</a><button id="details-logs">${icon("file")} Lihat log</button><button id="details-run" class="primary">${icon("play")} Run / Restart</button></div>`,
  );
  $("#script-mode").onchange = (event) => {
    state.modes[id] = event.target.value;
  };
  $("#details-runner").onclick = () => closeModal();
  $("#details-logs").onclick = () => {
    closeModal();
    state.logFilter = id;
    if (location.hash === "#console") renderPage();
    else location.hash = "console";
  };
  $("#details-run").onclick = async () => {
    state.modes[id] = $("#script-mode").value;
    closeModal();
    await runAction(activeStates.has(statusOf(id)) ? "restart" : "start", id);
  };
}

function renderLogs() {
  const output = $("#log-output");
  if (!output) return;
  const position = output.scrollTop,
    script = $("#log-script").value,
    level = $("#log-level").value;
  const logs = state.logs.filter(
    (row) =>
      (!script || row.script_id === script) && (!level || row.level === level),
  );
  output.innerHTML = logs.length
    ? logRows(logs)
    : `<p class="console-empty">${script || level ? "Tidak ada log yang cocok. Ubah filter untuk melihat output lain." : "Belum ada output. Jalankan satu skrip untuk mulai memantau log."}</p>`;
  const count = $("#log-count");
  if (count)
    count.textContent = `${logs.length} baris${state.logs.length >= 500 ? " terbaru" : ""}`;
  if (state.follow)
    output.scrollTo({
      top: output.scrollHeight,
      behavior:
        document.body.classList.contains("no-motion") ||
        matchMedia("(prefers-reduced-motion: reduce)").matches
          ? "instant"
          : "smooth",
    });
  else output.scrollTop = position;
}
function setFollow(value) {
  state.follow = value;
  const button = $("#follow-logs");
  if (!button) return;
  button.setAttribute("aria-pressed", String(value));
  $("span:last-child", button).textContent = value
    ? "Auto-scroll aktif"
    : "Auto-scroll dijeda";
}

function playNotice() {
  if (getPreference("runner-sound") !== "on") return;
  try {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    const ctx = new AudioCtx();
    const tone = ctx.createOscillator(),
      gain = ctx.createGain();
    tone.type = "sine";
    tone.frequency.value = 660;
    gain.gain.setValueAtTime(0.045, ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + 0.28);
    tone.connect(gain);
    gain.connect(ctx.destination);
    tone.start();
    tone.stop(ctx.currentTime + 0.3);
    tone.onended = () => ctx.close();
  } catch {
    /* audio tidak tersedia */
  }
}

function applySnapshot(data) {
  if (data.update) acceptUpdate(data.update);
  const previous = state.states;
  state.states = data.states;
  for (const [id, run] of Object.entries(data.states))
    if (run.status === "error" && previous[id]?.status !== "error")
      toast(`${scriptName(id)} berhenti dengan error. Buka log sesi.`, true);
  const ended = Object.entries(previous).some(
    ([id, run]) =>
      activeStates.has(run.status) &&
      !activeStates.has(state.states[id]?.status || "idle"),
  );
  if (ended) playNotice();
  const rows = data.logs.filter((row) => row.seq > state.sequence);
  if (rows.length) {
    state.logs = [...state.logs, ...rows].slice(-500);
    renderLogs();
    refreshRunnerLog();
  }
  state.sequence = data.sequence;
  updateMetrics(data.metrics);
  if ($("#mine-guide") && (previous[miningId]?.status !== state.states[miningId]?.status ||
      previous[miningId]?.pid !== state.states[miningId]?.pid)) {
    renderPage();
  } else {
    updateRuntime();
  }
  if (
    state.filter === "running" &&
    ["dashboard", "library"].includes(state.page) &&
    JSON.stringify(
      Object.entries(previous).map(([id, r]) => [id, r.status]),
    ) !==
      JSON.stringify(
        Object.entries(state.states).map(([id, r]) => [id, r.status]),
      )
  )
    refreshList();
}
function replaceBootstrap(data) {
  state.data = data;
  state.update = data.update || null;
  state.configDraft = null;
  state.dirty = false;
  state.states = data.states;
  state.logs = data.logs.slice(-500);
  state.sequence = data.sequence;
  updateShell();
  renderPage();
  renderLogs();
}

async function pollOnce() {
  if (state.polling || !state.data) return;
  state.polling = true;
  try {
    const data = await api("poll", { since: state.sequence });
    applySnapshot(data);
    state.connected = true;
    $("#connection-error").hidden = true;
  } catch (error) {
    state.connected = false;
    $("#connection-message").textContent = error.message;
    $("#connection-error").hidden = false;
  } finally {
    state.polling = false;
  }
}
async function pollLoop() {
  await pollOnce();
  setTimeout(pollLoop, 500);
}

function savePreference(key, value) {
  try {
    localStorage.setItem(`hub-${key}`, value);
  } catch (error) {
    console.warn("Preferensi tidak dapat disimpan:", error.message);
  }
}
function getPreference(key) {
  try {
    return localStorage.getItem(`hub-${key}`);
  } catch {
    return null;
  }
}
function navigate() {
  const [page, arg] = (location.hash.slice(1) || "dashboard").split("/");
  if (page === "runner" && arg) {
    state.page = "runner";
    state.runnerId = arg;
  } else {
    state.page = page in pageNames && page !== "runner" ? page : "dashboard";
    state.runnerId = null;
  }
  document.body.classList.remove("nav-open");
  $("#mobile-menu").setAttribute("aria-expanded", "false");
  renderPage(true);
}

function focusSearch() {
  if (!["dashboard", "library"].includes(state.page)) {
    state.page = "dashboard";
    history.replaceState(null, "", "#dashboard");
    renderPage(true);
  }
  $("#script-search")?.focus();
}

async function boot() {
  hydrateIcons();
  new ResizeObserver(([entry]) => {
    if (!$("#update-card").hidden)
      document.body.style.setProperty("--update-card-space", `${entry.target.offsetHeight + 48}px`);
  }).observe($("#update-card"));
  $("#update-details").onclick = openUpdateDetails;
  $("#update-later").onclick = async () => {
    if (await updateCommand("dismiss_update"))
      focusUpdateFallback();
  };
  $("#update-close").onclick = async () => {
    if (await updateCommand("dismiss_update"))
      focusUpdateFallback();
  };
  $("#update-skip").onclick = async () => {
    if (await updateCommand("skip_update"))
      focusUpdateFallback();
  };
  $("#update-action").onclick = handleUpdateAction;
  document.body.classList.toggle(
    "no-motion",
    getPreference("motion") === "off",
  );
  document.body.classList.toggle(
    "sidebar-collapsed",
    getPreference("sidebar") === "collapsed",
  );
  $("#collapse").setAttribute(
    "aria-expanded",
    String(!document.body.classList.contains("sidebar-collapsed")),
  );
  $("#collapse").onclick = () => {
    const collapsed = document.body.classList.toggle("sidebar-collapsed");
    $("#collapse").setAttribute("aria-expanded", String(!collapsed));
    $("#collapse").setAttribute(
      "aria-label",
      collapsed ? "Perluas sidebar" : "Ciutkan sidebar",
    );
    savePreference("sidebar", collapsed ? "collapsed" : "expanded");
  };
  $("#mobile-menu").onclick = () => {
    const open = document.body.classList.toggle("nav-open");
    $("#mobile-menu").setAttribute("aria-expanded", String(open));
    if (open) $("nav a").focus();
  };
  $("#add-script").onclick = openAddScript;
  $("#switch-account").onclick = openAuth;
  $("#quick-search").onclick = focusSearch;
  document.addEventListener("keydown", (event) => {
    if (
      (event.ctrlKey || event.metaKey) &&
      event.key.toLowerCase() === "k" &&
      !$("#modal").open
    ) {
      event.preventDefault();
      focusSearch();
    }
  });
  $("#modal").addEventListener("cancel", (event) => {
    event.preventDefault();
    closeModal();
  });
  $("#modal").addEventListener("click", (event) => {
    if (event.target === $("#modal")) {
      const box = event.target.getBoundingClientRect();
      if (
        event.clientX < box.left ||
        event.clientX > box.right ||
        event.clientY < box.top ||
        event.clientY > box.bottom
      )
        closeModal();
    }
  });
  document.addEventListener("keydown", (event) => {
    if (
      event.key === "Escape" &&
      document.body.classList.contains("nav-open")
    ) {
      document.body.classList.remove("nav-open");
      $("#mobile-menu").setAttribute("aria-expanded", "false");
      $("#mobile-menu").focus();
    }
  });
  document.addEventListener("click", (event) => {
    if (
      document.body.classList.contains("nav-open") &&
      !event.target.closest("#sidebar,#mobile-menu")
    ) {
      document.body.classList.remove("nav-open");
      $("#mobile-menu").setAttribute("aria-expanded", "false");
    }
  });
  $("#reconnect").onclick = () => (state.data ? pollOnce() : loadBootstrap());
  window.addEventListener("hashchange", navigate);
  await loadBootstrap();
  pollLoop();
}
async function loadBootstrap() {
  try {
    const data = await api("bootstrap");
    replaceBootstrap(data);
    navigate();
    $("#connection-error").hidden = true;
    state.connected = true;
  } catch (error) {
    $("#view").innerHTML =
      `<div class="fatal"><h1>Workspace belum bisa dimuat</h1><p>${esc(error.message)}</p><button id="retry-bootstrap">Coba lagi</button></div>`;
    $("#retry-bootstrap").onclick = loadBootstrap;
  }
}

if ($('meta[name="hub-token"]').content === "desktop")
  window.addEventListener("pywebviewready", boot, { once: true });
else boot();
