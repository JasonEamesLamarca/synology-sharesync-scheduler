"use strict";
// ShareSync Scheduler UI. No external libraries; all user text goes through textContent.

const DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
let cfg = null;      // config being edited
let dirty = false;

function el(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "on") for (const [ev, fn] of Object.entries(v)) e.addEventListener(ev, fn);
    else if (k === "text") e.textContent = v;
    else if (k in e && typeof v !== "string") e[k] = v;
    else e.setAttribute(k, v);
  }
  for (const k of kids) if (k != null) e.append(k);
  return e;
}
const $ = (id) => document.getElementById(id);
// 24-hour HH:MM text box. The browser's own time picker shows AM/PM in some
// locales, so it is not used. An end time may be 24:00 (end of the day).
const TIME_RE = /^([01][0-9]|2[0-3]):[0-5][0-9]$/;
function timeOk(v, isEnd) { return TIME_RE.test(v) || (isEnd && v === "24:00"); }
function timeInput(w, key, isEnd) {
  const inp = el("input", { type: "text", class: "time", value: w[key], maxlength: "5",
    inputmode: "numeric", placeholder: "HH:MM", spellcheck: "false", autocomplete: "off",
    title: isEnd ? "24-hour time, HH:MM (00:00-24:00; 24:00 = end of day)" : "24-hour time, HH:MM (00:00-23:59)",
    on: { input: (e) => {
      w[key] = e.target.value.trim();
      e.target.classList.toggle("invalid", !timeOk(w[key], isEnd));
      markDirty(); } } });
  if (!timeOk(w[key], isEnd)) inp.classList.add("invalid");
  return inp;
}
function markDirty() { dirty = true; $("saveMsg").textContent = "Unsaved changes"; }

// DSM 7 checks a SynoToken (CSRF token) besides the session cookie. This page opens
// in its own window, so it gets the token from the DSM desktop that opened it, or
// asks DSM for it with the session cookie. Works the same over LAN and QuickConnect
// because every URL here is relative to the DSM host.
let synoToken = "";
async function fetchToken() {
  try {
    const t = window.opener && window.opener.SYNO && window.opener.SYNO.SDS &&
      window.opener.SYNO.SDS.Session && window.opener.SYNO.SDS.Session.SynoToken;
    if (typeof t === "string" && t) return t;
  } catch (e) { /* opener gone or not DSM */ }
  try {
    const r = await fetch("/webman/login.cgi", { credentials: "same-origin" });
    const d = await r.json();
    if (d && typeof d.SynoToken === "string") return d.SynoToken;
  } catch (e) { /* not logged in */ }
  return "";
}

async function api(method, path, body, retried) {
  if (!synoToken) synoToken = await fetchToken();
  const opts = { method, headers: {}, credentials: "same-origin" };
  if (synoToken) opts.headers["X-SYNO-TOKEN"] = synoToken;
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.headers["X-SSS-Request"] = "1";
    opts.body = JSON.stringify(body);
  }
  const r = await fetch("api/" + path, opts);
  let data = null;
  try { data = await r.json(); } catch (e) { /* ignore */ }
  if (r.status === 401 && !retried) { synoToken = ""; return api(method, path, body, true); }
  if (r.status === 401) throw new Error("Not logged in to DSM. Log in to DSM, then open ShareSync Scheduler from the main menu.");
  if (!r.ok) throw new Error((data && data.error) || ("HTTP " + r.status));
  return data;
}

function showBanner(msg) { const b = $("banner"); b.hidden = !msg; b.textContent = msg || ""; }

// ---------- status ----------
function renderStatus(s) {
  const st = s.state || {};
  const pill = $("daemon");
  if (!s.daemon_alive) {
    pill.className = "pill bad"; pill.textContent = "Service not running";
    showBanner("The background service is not running. It is started by a Task Scheduler boot-up task " +
      "(see the install guide). Until it runs, nothing is paused or resumed.");
  } else if (st.stopped) {
    pill.className = "pill"; pill.textContent = "Package stopped (idle)"; showBanner("");
  } else {
    pill.className = "pill ok";
    pill.textContent = st.enabled ? "Active" : "Monitor only";
    if (st.upgrade_pending || (st.version && st.version !== s.ui_version)) {
      showBanner("A new version (" + s.ui_version + ") is installed but the service still runs " + (st.version || "an older version") +
        ". In Control Panel > Task Scheduler, select 'ShareSync Scheduler service' and click Run.");
    } else {
      showBanner(st.config_error ? "Saved settings were not applied: " + st.config_error : "");
    }
  }
  const tb = $("conns").tBodies[0]; tb.replaceChildren();
  for (const c of st.status || []) {
    tb.append(el("tr", {},
      el("td", { text: c.name + " (#" + c.id + ")" }),
      el("td", { text: c.paused ? "Paused" : "Running", class: c.paused ? "state-paused" : "state-running" }),
      el("td", { text: c.desired }),
      el("td", { text: c.reason === "paused by user"
        ? "paused by user (the app leaves it alone; resume it in ShareSync, or press an override button below to hand it to the app)"
        : c.reason }),
      el("td", { text: c.paused ? (c.owned ? "this app" : "someone else") : "" })));
  }
  if (!(st.status || []).length) tb.append(el("tr", {}, el("td", { colspan: "5", class: "muted", text: "No data yet" })));
  // presence column in targets table
  const pres = st.presence || {}, errs = st.presence_errors || {};
  document.querySelectorAll("[data-presence]").forEach((td) => {
    const id = td.dataset.presence, v = pres[id];
    td.textContent = v === true ? "online" : v === false ? "offline" : "unknown";
    if (errs[id]) td.textContent += " (" + errs[id] + ")";
  });
  const ev = $("events"); ev.replaceChildren();
  for (const e of (s.events || []).slice().reverse()) {
    ev.append(el("div", { class: "ev-" + e.level, text: String(e.ts).replace("T", " ") + "  " + e.level.padEnd(7) + " " + e.msg }));
  }
}

async function refreshStatus() {
  try { renderStatus(await api("GET", "status")); }
  catch (e) { showBanner("Could not load status: " + e.message); }
}

// ---------- config editor ----------
function numInput(obj, key, min, max) {
  return el("input", { type: "number", min: String(min), max: String(max), value: String(obj[key]),
    on: { input: (e) => { obj[key] = parseInt(e.target.value, 10); markDirty(); } } });
}
function textInput(obj, key, placeholder) {
  return el("input", { type: "text", value: obj[key] || "", placeholder: placeholder || "",
    on: { input: (e) => { obj[key] = e.target.value.trim(); markDirty(); } } });
}
function select(obj, key, options, onchange) {
  const s = el("select", { on: { change: (e) => { obj[key] = e.target.value; markDirty(); if (onchange) onchange(); } } });
  for (const [v, label] of options) s.append(el("option", { value: v, text: label }));
  s.value = obj[key];
  return s;
}
function connInput(rule) {
  const v = rule.connections === "all" ? "" : rule.connections.join(",");
  return el("input", { type: "text", value: v, placeholder: "all connections",
    on: { input: (e) => {
      const t = e.target.value.trim();
      rule.connections = t === "" ? "all" : t.split(",").map((x) => parseInt(x.trim(), 10));
      markDirty();
    } } });
}

function renderTargets() {
  const tb = $("targets").tBodies[0]; tb.replaceChildren();
  cfg.targets.forEach((t, i) => {
    tb.append(el("tr", {},
      el("td", {}, textInput(t, "id", "laptop")),
      el("td", {}, textInput(t, "host", "192.168.1.50")),
      el("td", {}, numInput(t, "interval_seconds", 5, 3600)),
      el("td", {}, numInput(t, "fail_threshold", 1, 100)),
      el("td", { "data-presence": t.id, class: "muted", text: "…" }),
      el("td", {}, el("button", { class: "danger", text: "Remove",
        on: { click: () => { cfg.targets.splice(i, 1); markDirty(); renderAll(); } } }))));
  });
}

function renderRules() {
  const box = $("rules"); box.replaceChildren();
  const effectOpts = [["pause", "Pause while"], ["allow_only", "Allow only while"]];
  cfg.rules.forEach((r, i) => {
    const row = el("div", { class: "rule" },
      textInput(r, "id", "rule name"), select(r, "effect", effectOpts));
    if (r.kind === "presence") {
      const tOpts = cfg.targets.map((t) => [t.id, t.id || "(unnamed)"]);
      if (!tOpts.length) tOpts.push(["", "(add a device first)"]);
      row.append(select(r, "target", tOpts),
        el("span", { text: "is" }), select(r, "when", [["online", "online"], ["offline", "offline"]]));
    } else {
      row.append(el("span", { text: "inside these times:" }));
      r.windows.forEach((w, j) => {
        const days = el("span", { class: "days" });
        DAYS.forEach((d) => days.append(el("label", {},
          el("input", { type: "checkbox", checked: w.days.includes(d), on: { change: (e) => {
            w.days = e.target.checked ? DAYS.filter((x) => x === d || w.days.includes(x)) : w.days.filter((x) => x !== d);
            markDirty(); } } }), d)));
        row.append(el("div", { class: "window" }, days,
          timeInput(w, "start", false),
          el("span", { text: "to" }),
          timeInput(w, "end", true),
          el("button", { class: "danger", text: "×", title: "Remove time window",
            on: { click: () => { r.windows.splice(j, 1); markDirty(); renderAll(); } } })));
      });
      row.append(el("button", { class: "secondary", text: "+ time window",
        on: { click: () => { r.windows.push({ days: ["mon", "tue", "wed", "thu", "fri"], start: "08:00", end: "18:00" }); markDirty(); renderAll(); } } }));
    }
    row.append(el("span", { text: "connections:" }), connInput(r),
      el("button", { class: "danger", text: "Remove rule",
        on: { click: () => { cfg.rules.splice(i, 1); markDirty(); renderAll(); } } }));
    box.append(row);
  });
  if (!cfg.rules.length) box.append(el("p", { class: "muted", text: "No rules: ShareSync is left running." }));
}

function renderSettings() {
  $("enabled").checked = cfg.enabled;
  $("mechanism").value = cfg.mechanism;
  $("pkgwarn").hidden = cfg.mechanism !== "package";
  $("tick").value = cfg.tick_seconds;
  $("hold").value = cfg.min_hold_seconds;
  $("resumeOnStop").checked = cfg.resume_on_stop;
  const o = cfg.override;
  $("ovstate").textContent = o ? ("Override: " + o.state + (o.until ? " until " + o.until.replace("T", " ") : " until cleared")) : "Automatic";
}

function renderAll() { renderTargets(); renderRules(); renderSettings(); refreshStatus(); }

function nextId(prefix, list) { let i = 1; while (list.some((x) => x.id === prefix + i)) i++; return prefix + i; }

function wire() {
  $("addTarget").onclick = () => { cfg.targets.push({ id: nextId("device", cfg.targets), host: "", interval_seconds: 30, timeout_seconds: 2, fail_threshold: 3, ok_threshold: 1 }); markDirty(); renderAll(); };
  $("addPresence").onclick = () => { cfg.rules.push({ id: nextId("rule", cfg.rules), kind: "presence", effect: "pause", connections: "all", target: (cfg.targets[0] || {}).id || "", when: "online" }); markDirty(); renderAll(); };
  $("addSchedule").onclick = () => { cfg.rules.push({ id: nextId("rule", cfg.rules), kind: "schedule", effect: "allow_only", connections: "all", windows: [{ days: ["mon", "tue", "wed", "thu", "fri"], start: "08:00", end: "18:00" }] }); markDirty(); renderAll(); };
  $("enabled").onchange = (e) => { cfg.enabled = e.target.checked; markDirty(); };
  $("mechanism").onchange = (e) => { cfg.mechanism = e.target.value; $("pkgwarn").hidden = cfg.mechanism !== "package"; markDirty(); };
  $("tick").oninput = (e) => { cfg.tick_seconds = parseInt(e.target.value, 10); markDirty(); };
  $("hold").oninput = (e) => { cfg.min_hold_seconds = parseInt(e.target.value, 10); markDirty(); };
  $("resumeOnStop").onchange = (e) => { cfg.resume_on_stop = e.target.checked; markDirty(); };
  $("save").onclick = async () => {
    try {
      cfg = await api("POST", "config", cfg);
      dirty = false; $("saveMsg").textContent = "Saved. The service applies it within one check interval.";
      renderAll();
    } catch (e) { $("saveMsg").textContent = "Not saved: " + e.message; }
  };
  document.querySelectorAll("[data-ov]").forEach((b) => b.addEventListener("click", async () => {
    const spec = b.dataset.ov;
    let body = { state: null };
    if (spec !== "clear") {
      const [state, mins] = spec.split(":");
      let until = null;
      if (mins) {
        const d = new Date(Date.now() + parseInt(mins, 10) * 60000);
        const p = (n) => String(n).padStart(2, "0");
        until = `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}:00`;
      }
      body = { state, until };
    }
    if (dirty && !confirmDiscard()) return;
    try { cfg = await api("POST", "override", body); dirty = false; $("saveMsg").textContent = ""; renderAll(); }
    catch (e) { showBanner("Override not saved: " + e.message); }
  }));
}

// Override saves the stored config; unsaved edits would be lost. Use an inline note, not a dialog.
function confirmDiscard() {
  $("saveMsg").textContent = "Save or reload your other changes first.";
  return false;
}

async function init() {
  wire();
  try { cfg = await api("GET", "config"); }
  catch (e) { showBanner("Could not load settings: " + e.message); return; }
  renderAll();
  setInterval(refreshStatus, 10000);
}
init();
