/* AI RADAR Latvija — operatora konsole: čaula, maršruti, skati (dizaina sistēma «Nakts maiņa»).
   Globālie nosaukumi moduļiem: $, $$, LANG, I18N, VTYPES, FLAGS un window.RADAR = { api, toast, t, esc, S, loadCameras }.
   Lietu rinda un lieta: case.js (CaseUI). Maiņas josla: lane.js (ShiftLane). Dialogi: dialogs.js. Diagrammu tēma: charts-theme.js.
   Kameru iestatīšana: sources.js (SourcesUI), calib.js (CalibStudio), quicksetup.js (QuickSetupUI). */
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
let LANG = (() => { try { return localStorage.getItem("radar_lang") || "lv"; } catch { return "lv"; } })();
if (!["lv", "ru", "en"].includes(LANG)) LANG = "lv";
const t = (k) => (I18N[LANG] && I18N[LANG][k]) || I18N.lv[k] || k;
const tf = (k, o = {}) => t(k).replace(/\{(\w+)\}/g, (_, n) => (o[n] ?? ""));
const vt = (k) => (VTYPES[LANG] && VTYPES[LANG][k]) || VTYPES.lv[k] || k;
const ft = (k) => (FLAGS[LANG] && FLAGS[LANG][k]) || FLAGS.lv[k] || k;
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const TZ = "Europe/Riga", NB = " ", MINUS = "−";
const LOC = () => ({ lv: "lv-LV", ru: "ru-RU", en: "en-GB" }[LANG] || "lv-LV");
const nowS = () => Date.now() / 1000;
const fmtNum = (n, d = 0) => (n == null || n === "" || isNaN(n)) ? "—" : Number(n).toLocaleString(LOC(), { minimumFractionDigits: d, maximumFractionDigits: d });
const fmtTime = (ts) => (ts ? new Date(ts * 1000).toLocaleString(LOC(), { timeZone: TZ, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" }) : "—");
const fmtHMS = (ts) => new Date(ts * 1000).toLocaleTimeString("en-GB", { timeZone: TZ, hourCycle: "h23", hour: "2-digit", minute: "2-digit", second: "2-digit" });
const fmtHM = (ts) => new Date(ts * 1000).toLocaleTimeString("en-GB", { timeZone: TZ, hourCycle: "h23", hour: "2-digit", minute: "2-digit" });
const fmtDate = (ts) => new Date(ts * 1000).toLocaleDateString(LOC(), { timeZone: TZ, day: "2-digit", month: "2-digit", year: "numeric" });
const fmtWhen = (ts) => (fmtDate(ts) === fmtDate(nowS()) ? fmtHMS(ts) : `${fmtDate(ts)} ${fmtHM(ts)}`);
function fmtAge(ts) {
  const s = Math.max(0, nowS() - ts);
  if (s < 60) return `<1${NB}${t("u_min")}`;
  if (s < 3600) return `${Math.floor(s / 60)}${NB}${t("u_min")}`;
  if (s < 86400) { const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60); return `${h}${NB}${t("u_h")}${m ? ` ${m}${NB}${t("u_min")}` : ""}`; }
  return `${Math.floor(s / 86400)}${NB}${t("u_d")}`;
}
const store = {
  get(k, d = null) { try { const v = localStorage.getItem(k); return v == null ? d : v; } catch { return d; } },
  set(k, v) { try { if (v == null) localStorage.removeItem(k); else localStorage.setItem(k, v); } catch { /* privātais režīms */ } },
};
const isPhone = () => matchMedia("(max-width: 767px)").matches;
const isWall = () => document.documentElement.dataset.wall === "1";
const reducedMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
const ROLE_LVL = { operator: 1, supervisor: 2, auditor: 2, admin: 3 };
const roleLvl = () => (S.me ? ROLE_LVL[S.me.role] || 0 : 0);

const S = {
  me: null, sys: null, sysAt: 0, cams: [], caps: new Set(), view: null, arg: null, query: new URLSearchParams(), charts: {}, map: null, markers: {},
  alerts: [], alertsRecent: [], alertsUnacked: 0, reviewCount: 0, summary: null, oldestReview: null,
  ws: "closed", wsObj: null, integrity: null, downs: [], timers: {}, leave: null, firstRoute: true,
  casesFilter: { seg: "review", camera: "", type: "", plate: "", status: "" }, queue: [], ackedLocal: new Set(),
};

/* ======================================================================= API */
async function api(path, opts = {}) {
  const r = await fetch(path, { credentials: "same-origin", headers: { "Content-Type": "application/json" }, ...opts });
  if (r.status === 401 && !path.startsWith("/api/login")) { onUnauthorized(); const e = new Error(t("err_session")); e.status = 401; throw e; }
  if (!r.ok) {
    let msg = r.statusText || String(r.status);
    try { const j = await r.json(); if (j && j.detail) msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch { /* ne JSON */ }
    const e = new Error(msg); e.status = r.status; throw e;
  }
  const ct = r.headers.get("content-type") || "";
  return ct.includes("json") ? r.json() : r;
}
const has = (p) => S.caps.has(p);
const hasPrefix = (p) => { for (const x of S.caps) if (x.startsWith(p)) return true; return false; };
async function loadCaps() {
  try {
    const r = await fetch("/openapi.json", { credentials: "same-origin" });
    if (r.ok) S.caps = new Set(Object.keys((await r.json()).paths || {}));
  } catch { S.caps = new Set(); }
}

/* ======================================================================= tosti */
function toast(msg, o = {}) {
  if (typeof o === "string") o = { type: o };
  const reg = $("#toasts");
  if (!reg) return { close() {} };
  const el = document.createElement("div");
  el.className = `toast${o.type === "error" ? " toast--error" : ""}`;
  const m = document.createElement("span");
  m.className = "toast__msg";
  m.textContent = String(msg ?? "");
  el.append(m);
  let timer = null, left = o.duration || (o.action ? 10000 : 5000), started = Date.now();
  const close = () => { clearTimeout(timer); el.remove(); if (toast.last === api_) toast.last = null; };
  const api_ = { close, el, action: o.action || null };
  if (o.action) {
    const b = document.createElement("button");
    b.type = "button"; b.className = "btn btn--sm";
    b.innerHTML = `${esc(o.action.label)}${o.action.key ? `<kbd>${esc(o.action.key)}</kbd>` : ""}`;
    b.onclick = () => { close(); o.action.run(); };
    el.append(b);
    toast.last = api_;
  }
  const run = () => { started = Date.now(); timer = setTimeout(close, left); };
  const pause = () => { clearTimeout(timer); left -= Date.now() - started; };
  el.addEventListener("mouseenter", pause); el.addEventListener("mouseleave", run);
  el.addEventListener("focusin", pause); el.addEventListener("focusout", run);
  reg.append(el);
  while (reg.children.length > 3) reg.firstElementChild.remove();
  run();
  return api_;
}

/* ======================================================================= ikonas, formas, numura zīme */
const icon = (name, cls = "") => `<svg class="i ${cls}" aria-hidden="true"><use href="/static/icons.svg#i-${name}"/></svg>`;
const SH_FILL = { oct: "5,1 11,1 15,5 15,11 11,15 5,15 1,11 1,5", tri: "8,1.2 15.2,14.6 0.8,14.6", dia: "8,0.8 15.2,8 8,15.2 0.8,8" };
const SH_LINE = { oct: "5.4,2 10.6,2 14,5.4 14,10.6 10.6,14 5.4,14 2,10.6 2,5.4", tri: "8,3.2 13.8,13.6 2.2,13.6", dia: "8,2.2 13.8,8 8,13.8 2.2,8" };
function shape(kind, tone, o = {}) {
  const size = o.size || 12, filled = o.filled !== false;
  const lab = o.label ? `role="img" aria-label="${esc(o.label)}"` : 'aria-hidden="true"';
  const line = (k) => `<polygon points="${SH_LINE[k]}" fill="none" stroke="currentColor" stroke-width="2"/>`;
  const ring = '<circle cx="8" cy="8" r="6" fill="none" stroke="currentColor" stroke-width="2"/>';
  let b;
  switch (kind) {
    case "oct": case "tri": case "dia":
      b = filled ? `<polygon class="st__fill" points="${SH_FILL[kind]}" fill="currentColor"/>` : line(kind); break;
    case "dia-cut": b = '<path class="st__fill" fill="currentColor" fill-rule="evenodd" d="M8 0.8 15.2 8 8 15.2 0.8 8Z M8 5.4 10.6 8 8 10.6 5.4 8Z"/>'; break;
    case "dia-half": b = `${line("dia")}<polygon points="8,2.2 2.2,8 8,13.8" fill="currentColor"/>`; break;
    case "circ-check": b = `${ring}<path d="M4.9 8.3 7.1 10.4 11.2 6" fill="none" stroke="currentColor" stroke-width="1.8"/>`; break;
    case "circ-x": b = `${ring}<path d="M5.7 5.7 10.3 10.3M10.3 5.7 5.7 10.3" fill="none" stroke="currentColor" stroke-width="1.8"/>`; break;
    case "circ-dash": b = '<circle cx="8" cy="8" r="6" fill="none" stroke="currentColor" stroke-width="2" stroke-dasharray="2.6 2.1"/>'; break;
    case "circ-slash": b = `${ring}<path d="M4 12 12 4" fill="none" stroke="currentColor" stroke-width="1.8"/>`; break;
    case "send": b = '<path d="M1.6 7.6 14.4 2 10.4 14.4 7.6 9.2Z M7.6 9.2 14.4 2" fill="none" stroke="currentColor" stroke-width="1.6"/>'; break;
    case "sq": b = filled ? '<rect class="st__fill" x="2" y="2" width="12" height="12" fill="currentColor"/>' : '<rect x="3" y="3" width="10" height="10" fill="none" stroke="currentColor" stroke-width="2"/>'; break;
    default: b = filled ? '<circle class="st__fill" cx="8" cy="8" r="7" fill="currentColor"/>' : ring;
  }
  return `<svg class="st st--${tone}" width="${size}" height="${size}" viewBox="0 0 16 16" ${lab}>${o.title ? `<title>${esc(o.title)}</title>` : ""}${b}</svg>`;
}
function maskPlate(p) {
  const a = String(p || "").split("");
  let n = 0;
  for (let i = a.length - 1; i >= 0 && n < 2; i--) if (/[A-Z0-9]/i.test(a[i])) { a[i] = "*"; n++; }
  return a.join("");
}
/* plateHTML(display, kind, size) — size: "s" | "m" | "l" vai true (vecā saderība = "m") */
function plateHTML(display, kind, size = "s", o = {}) {
  const sz = size === true ? "m" : size || "s";
  const txt = display ? (o.mask ? maskPlate(display) : String(display)) : "?";
  const inner = esc(txt).replace(/\?/g, '<span class="unk">?</span>');
  return `<span class="plate plate--${sz}${display ? "" : " unknown"}" role="img" aria-label="${esc(t("plate_word"))} ${esc(display ? txt : t("plate_unknown"))}"><span class="plate__eu" aria-hidden="true">LV</span><span class="plate__text" aria-hidden="true">${inner}</span></span>`;
}
function hashHTML(h, opts = {}) {
  if (!h) return "—";
  const g = String(h).match(/.{1,4}/g) || [];
  const id = `h${Math.random().toString(36).slice(2, 8)}`;
  return `<div class="hash-block" data-hash="${esc(h)}" id="${id}"><span class="hash">${g.map((x, i) => `<span class="hash__g" data-i="${i}">${esc(x)}</span>`).join("")}</span>
    ${opts.tools === false ? "" : `<div class="hash-tools"><button type="button" class="btn btn--sm" data-hash-copy>${icon("copy", "i--16")}${esc(t("copy"))}</button>
    <button type="button" class="btn btn--sm" data-hash-cmp aria-expanded="false">${icon("compare", "i--16")}${esc(t("compare"))}</button>
    <span class="hash-cmp" hidden><input aria-label="${esc(t("compare_ph"))}" placeholder="${esc(t("compare_ph"))}" spellcheck="false" size="24"> <span class="hash-res" role="status"></span></span></div>`}</div>`;
}
document.addEventListener("click", (e) => {
  const cp = e.target.closest("[data-hash-copy]");
  if (cp) {
    const h = cp.closest(".hash-block").dataset.hash;
    (navigator.clipboard ? navigator.clipboard.writeText(h) : Promise.reject()).then(() => toast(t("copied")), () => toast(h));
    return;
  }
  const cm = e.target.closest("[data-hash-cmp]");
  if (cm) {
    const box = cm.parentElement.querySelector(".hash-cmp");
    box.hidden = !box.hidden;
    cm.setAttribute("aria-expanded", String(!box.hidden));
    if (!box.hidden) box.querySelector("input").focus();
  }
});
document.addEventListener("input", (e) => {
  const inp = e.target.closest(".hash-cmp input");
  if (!inp) return;
  const blk = inp.closest(".hash-block"), h = blk.dataset.hash.toLowerCase(), v = inp.value.trim().toLowerCase().replace(/\s+/g, "");
  const res = blk.querySelector(".hash-res");
  blk.querySelectorAll(".hash__g").forEach((g) => g.classList.remove("bad"));
  if (!v) { res.innerHTML = ""; return; }
  let i = 0;
  while (i < h.length && i < v.length && h[i] === v[i]) i++;
  if (i === h.length && v.length === h.length) res.innerHTML = `${shape("circ", "ok", { filled: false })} ${esc(t("hash_match"))}`;
  else {
    res.innerHTML = `${shape("dia", "caut")} ${esc(tf("hash_diff", { n: i + 1 }))}`;
    const g = blk.querySelector(`.hash__g[data-i="${Math.floor(i / 4)}"]`);
    if (g) g.classList.add("bad");
  }
});

/* statusi */
const prioOf = (a) => a.priority || ({ critical: 1, error: 2, warning: 2, info: 3, notice: 3 }[a.severity] || 4);
const P_TONE = { 1: "crit", 2: "high", 3: "caut", 4: "info" }, P_SHAPE = { 1: "oct", 2: "tri", 3: "dia", 4: "circ" };
function alertShape(a, size = 14) {
  const p = prioOf(a), acked = !!a.acknowledged_at;
  return shape(P_SHAPE[p], acked && p === 4 ? "ink3" : P_TONE[p], { size, filled: !acked && p < 4, label: `P${p}${acked ? `, ${t("al_acked")}` : ""}` });
}
const alertText = (a) => ((a.data && a.data.text_i18n && a.data.text_i18n[LANG]) || (a.data && a.data.text) || "");
const highestPrio = (list) => list.reduce((m, a) => Math.min(m, prioOf(a)), 5);
const minConf = () => (S.sys && S.sys.anpr_min_confidence != null ? S.sys.anpr_min_confidence : 0.6);
const slaS = () => ((S.sys && S.sys.review && S.sys.review.sla_hours) || 48) * 3600;
function caseState(v) {
  if (v.status === "review" || !v.status) {
    if (v.reviewer && !v.reviewer2) return "half";
    if (!v.plate_display || (v.plate_conf || 0) < minConf()) return "plate";
    if (nowS() - v.ts > slaS()) return "late";
    return "review";
  }
  return v.status;
}
const CASE_ST = {
  review: ["dia", "caut", true, "cs_review"], plate: ["dia-cut", "caut", true, "cs_plate"], half: ["dia-half", "caut", true, "cs_half"],
  late: ["dia", "caut", true, "cs_late"], approved: ["circ-check", "ok", false, "cs_approved"], sent: ["send", "ink2", false, "cs_sent"],
  rejected: ["circ-x", "off", false, "cs_rejected"], purged: ["circ-dash", "off", false, "cs_purged"],
};
function caseShape(v, size = 12) {
  const st = caseState(v), d = CASE_ST[st] || CASE_ST.review;
  return shape(d[0], d[1], { size: st === "late" ? size + 4 : size, filled: d[2], label: t(d[3]) });
}
const caseLabel = (v) => t((CASE_ST[caseState(v)] || CASE_ST.review)[3]);
function camState(c) {
  if (c.status === "disabled") return "off";
  if (["error", "ended", "reconnecting", "no_signal", "stopped"].includes(c.status)) return c.status === "stopped" ? "off" : "nosignal";
  if (c.mode === "stats" || (c.rules && !Object.entries(c.rules).some(([k, v]) => v && k !== "registry_checks"))) return "stats";
  if (c.status === "starting" || (c.status === "running" && ((c.fps ?? 0) < 1.5 || !c.calibrated))) return "degraded";
  return "run";
}
const CAM_ST = { run: ["circ", "ok", false, "cam_run"], stats: ["circ-slash", "ink3", false, "cam_stats"], degraded: ["dia", "caut", true, "cam_degraded"], nosignal: ["tri", "high", true, "cam_nosignal"], off: ["circ-dash", "off", false, "cam_off"] };
function camShape(c, size = 12) { const d = CAM_ST[camState(c)]; return shape(d[0], d[1], { size, filled: d[2], label: t(d[3]) }); }
function camStatusText(c) {
  const st = camState(c);
  if (st === "run" || st === "stats") return `${t(CAM_ST[st][3])}; ${fmtNum(c.fps, 1)}${NB}FPS`;
  if (st === "degraded") return c.status === "starting" ? t("cam_starting") : !c.calibrated ? t("cam_uncal") : `${t("cam_lowfps")}; ${fmtNum(c.fps, 1)}${NB}FPS`;
  if (st === "nosignal") {
    const d = S.downs.find((x) => x.cid === c.id && !x.to);
    return `${d ? tf("cam_nosignal_since", { t: fmtHM(d.from) }) : t("cam_nosignal")}${c.error ? `; ${c.error}` : ""}`;
  }
  return t("cam_off");
}
const camName = (id) => { const c = S.cams.find((x) => x.id === id); return c ? c.name : id; };

/* ======================================================================= popoveri */
let POP = null;
function closePop(restore) {
  if (!POP) return;
  const p = POP; POP = null;
  p.anchor.setAttribute("aria-expanded", "false");
  p.el.remove();
  if (p.onClose) p.onClose();
  if (restore && p.anchor.isConnected) p.anchor.focus();
}
function openPop(anchor, html, o = {}) {
  closePop();
  const el = document.createElement("div");
  el.className = `pop ${o.cls || ""}`;
  el.setAttribute("role", o.role || "dialog");
  if (o.label) el.setAttribute("aria-label", o.label);
  el.innerHTML = html;
  document.body.append(el);
  const r = anchor.getBoundingClientRect();
  const w = el.offsetWidth;
  let left = o.alignLeft ? r.left : r.right - w;
  left = Math.max(8, Math.min(left, innerWidth - w - 8));
  el.style.top = `${Math.round(r.bottom + 6)}px`;
  el.style.left = `${Math.round(left)}px`;
  anchor.setAttribute("aria-expanded", "true");
  POP = { el, anchor, onClose: o.onClose };
  if (o.onOpen) o.onOpen(el);
  if (o.focus !== false) (el.querySelector("[autofocus]") || el.querySelector("button, input, select, a"))?.focus();
  return el;
}
document.addEventListener("pointerdown", (e) => { if (POP && !POP.el.contains(e.target) && !POP.anchor.contains(e.target)) closePop(); });

/* ======================================================================= tooltip (lane, rail) */
let TIP = null;
function showTip(anchor, html) {
  hideTip();
  TIP = document.createElement("div");
  TIP.className = "tip"; TIP.setAttribute("role", "tooltip"); TIP.innerHTML = html;
  document.body.append(TIP);
  const r = anchor.getBoundingClientRect();
  const w = TIP.offsetWidth;
  TIP.style.left = `${Math.max(8, Math.min(r.left + r.width / 2 - w / 2, innerWidth - w - 8))}px`;
  TIP.style.top = `${Math.round(r.bottom + 8)}px`;
}
function hideTip() { if (TIP) { TIP.remove(); TIP = null; } }

/* ======================================================================= skaņa (WebAudio, tikai pēc lietotāja žesta) */
const Sound = {
  ctx: null,
  on() { return store.get("airadar.sound", "on") !== "off"; },
  unlock() {
    if (Sound.ctx) return;
    try { const AC = window.AudioContext || window.webkitAudioContext; if (AC) Sound.ctx = new AC(); } catch { Sound.ctx = null; }
  },
  alarm(force) {
    if (!Sound.ctx || (!force && !Sound.on())) return;
    try {
      const c = Sound.ctx, t0 = c.currentTime + 0.02;
      [[880, 0], [660, 0.4]].forEach(([f, d]) => {
        const o = c.createOscillator(), g = c.createGain();
        o.type = "sine"; o.frequency.value = f;
        g.gain.setValueAtTime(0.0001, t0 + d); g.gain.exponentialRampToValueAtTime(0.25, t0 + d + 0.02);
        g.gain.setValueAtTime(0.25, t0 + d + 0.36); g.gain.exponentialRampToValueAtTime(0.0001, t0 + d + 0.4);
        o.connect(g).connect(c.destination); o.start(t0 + d); o.stop(t0 + d + 0.41);
      });
    } catch { /* skaņa nav pieejama */ }
  },
};
["pointerdown", "keydown"].forEach((ev) => document.addEventListener(ev, () => Sound.unlock(), { once: true, capture: true }));

/* ======================================================================= tēma, blīvums, valoda */
const themePref = () => store.get("airadar.theme", "system");
function setTheme(v) {
  if (isWall()) return;
  const d = document.documentElement;
  if (v === "light" || v === "dark") { d.dataset.theme = v; store.set("airadar.theme", v); } else { delete d.dataset.theme; store.set("airadar.theme", null); }
  savePrefs({ theme: v });
}
function setDensity(v) { document.documentElement.dataset.density = v; store.set("airadar.density", v); savePrefs({ density: v }); if (window.ShiftLane) ShiftLane.render(); }
function savePrefs(p) { if (has("/api/me/prefs")) api("/api/me/prefs", { method: "PUT", body: JSON.stringify(p) }).catch(() => {}); }
const segHTML = (opts, cur, attr) => opts.map(([v, l]) => `<button type="button" role="radio" aria-checked="${v === cur}" ${attr}="${esc(v)}">${esc(l)}</button>`).join("");
const langSegHTML = () => ["lv", "ru", "en"].map((l) => `<button type="button" role="radio" aria-checked="${l === LANG}" data-lang="${l}" lang="${l}">${l.toUpperCase()}</button>`).join("");
function applyLang() {
  document.documentElement.lang = LANG;
  $$("[data-i18n]").forEach((el) => { el.textContent = t(el.dataset.i18n); });
  $$("[data-i18n-aria]").forEach((el) => el.setAttribute("aria-label", t(el.dataset.i18nAria)));
  $$("[data-i18n-ph]").forEach((el) => el.setAttribute("placeholder", t(el.dataset.i18nPh)));
  $$("#langSeg, #loginLang").forEach((b) => { b.innerHTML = langSegHTML(); });
  const th = $("#loginTheme");
  if (th) th.innerHTML = [["system", t("theme_system")], ["light", t("theme_light")], ["dark", t("theme_dark")]].map(([v, l]) => `<option value="${v}"${v === themePref() ? " selected" : ""}>${esc(l)}</option>`).join("");
}
function setLang(l) {
  if (!["lv", "ru", "en"].includes(l) || l === LANG) return;
  LANG = l;
  store.set("radar_lang", l);
  applyLang();
  if (S.me) { renderNav(); renderTop(); renderTestbar(); if (window.ShiftLane) ShiftLane.render(); if (isWall()) renderWall(); else route(true); }
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-lang]");
  if (b && b.closest(".seg")) setLang(b.dataset.lang);
});
$("#loginTheme").addEventListener("change", (e) => setTheme(e.target.value));

/* ======================================================================= pieslēgšanās */
const LOCK_N = 5, LOCK_S = 300;
function lockState() { try { return JSON.parse(store.get("airadar.lock", "{}")) || {}; } catch { return {}; } }
function showLogin(msg) {
  stopLive();
  S.me = null;
  $("#app").hidden = true;
  $("#login").hidden = false;
  document.title = "AI RADAR Latvija";
  applyLang();
  loginLockTick();
  if (msg) loginError(msg);
  setTimeout(() => $("#lUser").focus(), 0);
}
function onUnauthorized() {
  const was = !!S.me;
  store.set("airadar.session", null);
  if (!$("#login").hidden && !was) return;
  showLogin(was ? t("err_session") : "");
}
function loginError(msg, fields = []) {
  const sum = $("#loginSummary");
  sum.hidden = false;
  $("#loginSummaryText").textContent = msg;
  ["lUser", "lPass"].forEach((id) => {
    const bad = fields.includes(id);
    $(`#${id}`).setAttribute("aria-invalid", String(bad));
    const er = $(`#${id}Err`);
    er.hidden = !bad;
    er.innerHTML = bad ? `${icon("info", "i--16")}${esc(id === "lUser" && fields.length === 1 ? t("err_required") : msg)}` : "";
  });
  sum.focus();
}
function loginLockTick() {
  clearInterval(S.timers.lock);
  const upd = () => {
    const st = lockState(), left = Math.ceil(((st.until || 0) - Date.now()) / 1000);
    const locked = left > 0;
    $("#lSubmit").disabled = locked;
    $("#lSubmit").setAttribute("aria-disabled", String(locked));
    $("#lLock").hidden = !locked;
    if (locked) $("#lLock").textContent = tf("login_locked", { t: `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}` });
    else { clearInterval(S.timers.lock); if (st.until) store.set("airadar.lock", JSON.stringify({ n: 0 })); }
  };
  upd();
  S.timers.lock = setInterval(upd, 1000);
}
$("#lShow").onclick = () => {
  const p = $("#lPass"), show = p.type === "password";
  p.type = show ? "text" : "password";
  $("#lShow").setAttribute("aria-pressed", String(show));
  $("#lShow").textContent = show ? t("hide_pw") : t("show_pw");
};
$("#loginForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const st = lockState();
  if ((st.until || 0) > Date.now()) return;
  const u = $("#lUser").value.trim(), p = $("#lPass").value;
  const miss = [!u && "lUser", !p && "lPass"].filter(Boolean);
  if (miss.length) { loginError(t("err_login_empty"), miss); return; }
  $("#lSubmit").disabled = true;
  try {
    const r = await fetch("/api/login", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username: u, password: p }) });
    if (!r.ok) {
      const n = (st.n || 0) + 1;
      const lock = r.status === 429 || n >= LOCK_N;
      store.set("airadar.lock", JSON.stringify(lock ? { n: 0, until: Date.now() + LOCK_S * 1000 } : { n }));
      throw new Error(r.status === 401 ? t("err_login") : r.status === 429 ? t("err_login_rate") : `${t("err_login")} (${r.status})`);
    }
    store.set("airadar.lock", JSON.stringify({ n: 0 }));
    store.set("airadar.session", "1");
    $("#loginSummary").hidden = true;
    ["lUser", "lPass"].forEach((id) => { $(`#${id}`).setAttribute("aria-invalid", "false"); $(`#${id}Err`).hidden = true; });
    $("#lPass").value = "";
    await boot();
  } catch (err) {
    loginError(err.message || t("err_login"), ["lPass"]);
  } finally { loginLockTick(); }
});

/* ======================================================================= čaula: navigācija */
const NAV = [
  { v: "overview", icon: "overview", key: "nav_overview", g: "o" },
  { v: "cases", icon: "case", key: "nav_cases", g: "l", badge: "cases" },
  { v: "alerts", icon: "alarm", key: "nav_alerts", g: "t", badge: "alerts" },
  { v: "cameras", icon: "camera", key: "nav_cameras", g: "k" },
  { v: "training", icon: "training", key: "nav_training", g: "m", min: 2, cap: () => has("/api/training/stats") },
  { v: "stats", icon: "chart", key: "nav_stats", g: "s" },
  { v: "legal", icon: "legal", key: "nav_legal", g: "n" },
  { v: "metrology", icon: "metrology", key: "nav_metrology", cap: () => hasPrefix("/api/metrology/") },
  { v: "audit", icon: "audit", key: "nav_audit", g: "a", min: 2 },
];
const TITLE = { overview: "nav_overview", cases: "nav_cases", case: "case_word", alerts: "nav_alerts", cameras: "nav_cameras", training: "nav_training", stats: "nav_stats", legal: "nav_legal", metrology: "nav_metrology", audit: "nav_audit" };
function renderNav() {
  const items = NAV.filter((n) => (!n.min || roleLvl() >= n.min) && (!n.cap || n.cap()));
  $("#railNav").innerHTML = items.map((n) => `<a class="rail__item" href="#${n.v}" data-view="${n.v}" title="${esc(t(n.key))}">${icon(n.icon)}<span class="rail__label">${esc(t(n.key))}</span><span data-badge="${n.badge || ""}"></span></a>`).join("");
  const bn = ["alerts", "cameras", "cases", "overview"].map((v) => NAV.find((n) => n.v === v));
  $("#bnav").innerHTML = bn.map((n) => `<a href="#${n.v}" data-view="${n.v}">${icon(n.icon)}<span>${esc(t(n.key))}</span><span data-badge="${n.badge || ""}"></span></a>`).join("") +
    `<a href="#" id="bnavMore" role="button" aria-controls="rail" aria-expanded="false">${icon("menu")}<span>${esc(t("more"))}</span></a>`;
  $("#bnavMore").onclick = (e) => { e.preventDefault(); toggleRailOverlay(); };
  const rt = $("#railToggle");
  const closed = document.documentElement.dataset.rail === "closed";
  rt.querySelector("use").setAttribute("href", `/static/icons.svg#i-${closed ? "expand" : "collapse"}`);
  rt.querySelector(".rail__label").textContent = t(closed ? "rail_expand" : "rail_collapse");
  rt.setAttribute("aria-expanded", String(!closed));
  rt.title = t(closed ? "rail_expand" : "rail_collapse");
  markNav();
  updateBadges();
}
function markNav() {
  const v = S.view === "case" ? "cases" : S.view;
  $$("#railNav a, #bnav a[data-view]").forEach((a) => { if (a.dataset.view === v) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); });
}
function badgeHTML(kind, cls = "") {
  if (kind === "cases") {
    const n = S.reviewCount;
    return n ? `<span class="badge ${cls}" aria-label="${esc(`${n} ${t("cs_review")}`)}">${shape("dia", "caut", { size: 10 })}${n}</span>` : "";
  }
  if (kind === "alerts") {
    const n = S.alerts.length;
    if (!n) return "";
    const p = highestPrio(S.alerts);
    return `<span class="badge ${p === 1 ? "badge--crit" : p === 2 ? "badge--high" : ""} ${cls}" aria-label="${esc(`${n} ${t("al_active")}, P${p}`)}">${shape(P_SHAPE[p], P_TONE[p], { size: 10 })}${n}</span>`;
  }
  return "";
}
function updateBadges() {
  $$("#railNav [data-badge]").forEach((s) => { s.innerHTML = badgeHTML(s.dataset.badge, "rail__badge"); });
  $$("#bnav [data-badge]").forEach((s) => { s.innerHTML = badgeHTML(s.dataset.badge); });
  const tc = $("#topCounts");
  if (tc) tc.innerHTML = `<a href="#cases" class="linkbtn" style="text-decoration:none">${badgeHTML("cases")}</a><a href="#alerts" class="linkbtn" style="text-decoration:none">${badgeHTML("alerts")}</a>`;
}
$("#railToggle").onclick = () => {
  const d = document.documentElement, closed = d.dataset.rail !== "closed";
  d.dataset.rail = closed ? "closed" : "open";
  store.set("airadar.rail", d.dataset.rail);
  savePrefs({ rail: d.dataset.rail });
  renderNav();
  setTimeout(() => { if (window.ShiftLane) ShiftLane.render(); if (S.map) S.map.invalidateSize(); }, 220);
};
function toggleRailOverlay(force) {
  const d = document.documentElement, open = force != null ? force : d.dataset.railOverlay !== "open";
  if (open) d.dataset.railOverlay = "open"; else delete d.dataset.railOverlay;
  $("#menuBtn").setAttribute("aria-expanded", String(open));
  const bm = $("#bnavMore"); if (bm) bm.setAttribute("aria-expanded", String(open));
  if (open) $("#railNav a")?.focus();
}
$("#menuBtn").onclick = () => toggleRailOverlay();
document.addEventListener("pointerdown", (e) => {
  if (document.documentElement.dataset.railOverlay === "open" && !e.target.closest("#rail, #menuBtn, #bnavMore")) toggleRailOverlay(false);
});

/* ======================================================================= augšējā josla */
function initials() {
  const n = (S.me.full_name || S.me.username || "?").trim().split(/\s+/);
  return ((n[0] || "?")[0] + (n.length > 1 ? n[n.length - 1][0] : "")).toUpperCase();
}
function renderTop() {
  $("#userBtn").textContent = initials();
  $("#userBtn").setAttribute("aria-label", `${S.me.full_name || S.me.username}, ${t("role_" + S.me.role)}`);
  updateSys();
}
function sysRows() {
  const run = S.cams.filter((c) => ["run", "stats"].includes(camState(c))).length;
  const camTone = S.cams.some((c) => camState(c) === "nosignal") ? "high" : S.cams.some((c) => camState(c) === "degraded") ? "caut" : "ok";
  const mock = isMock();
  const skew = Math.abs(S.clockSkew || 0);
  const integ = S.integrity;
  return [
    { k: "sys_cams", tone: camTone, txt: `${run}/${S.cams.length} ${t("sys_cams_run")}` },
    { k: "sys_anpr", tone: S.sys && S.sys.anpr ? "ok" : "caut", txt: S.sys && S.sys.anpr ? t("sys_ok") : t("sys_anpr_off") },
    { k: "sys_gpu", tone: S.sys && S.sys.gpu ? "ok" : "caut", txt: (S.sys && S.sys.gpu) || "CPU" },
    { k: "sys_registries", tone: mock ? "caut" : "ok", txt: mock ? t("test_data") : t("sys_connected") },
    { k: "sys_chain", tone: !integ ? "ink3" : integ.ok ? "ok" : "crit", txt: !integ ? t("chain_unchecked") : integ.ok ? tf("chain_ok_n", { n: fmtNum(integ.checked) }) : t("chain_broken"), at: integ ? fmtHM(integ.at) : "" },
    { k: "sys_time", tone: skew < 1000 ? "ok" : "caut", txt: tf("sys_skew", { n: skew < 1000 ? `${Math.round(skew)}${NB}ms` : `${fmtNum(skew / 1000, 1)}${NB}s` }) },
    { k: "sys_ws", tone: S.ws === "open" ? "ok" : "high", txt: S.ws === "open" ? t("sys_ws_open") : t("sys_ws_closed") },
  ];
}
const TONE_RANK = { crit: 4, high: 3, caut: 2, ink3: 0, ok: 1 };
const toneShape = (tone, size = 12) => tone === "crit" ? shape("oct", "crit", { size }) : tone === "high" ? shape("tri", "high", { size }) : tone === "caut" ? shape("dia", "caut", { size }) : shape("circ", tone, { size, filled: false });
function updateSys() {
  if (!S.me) return;
  const rows = sysRows();
  const worst = rows.reduce((m, r) => (TONE_RANK[r.tone] > TONE_RANK[m] ? r.tone : m), "ok");
  $("#sysShape").innerHTML = toneShape(worst, 14);
  $("#sysBtn").setAttribute("aria-label", `${t("system")}: ${t("tone_" + worst)}`);
  if (POP && POP.el.classList.contains("pop--sys")) fillSys(POP.el);
  const kc = $("#ovKpis"); if (kc && S.view === "overview") renderOvKpis();
}
function fillSys(el) {
  el.innerHTML = `<div class="pop__sec"><span class="pop__title">${esc(t("system"))}</span>
    ${sysRows().map((r) => `<div class="sysrow">${toneShape(r.tone)}<span><b>${esc(t(r.k))}</b><br><span class="muted">${esc(r.txt)}</span></span><small>${esc(r.at || "")}</small></div>`).join("")}</div>
    <div class="pop__sec"><div class="sysrow">${icon(Sound.on() ? "sound" : "sound-off", "i--16")}<span><b>${esc(t("sys_sound"))}</b><br><span class="muted">${esc(Sound.on() ? t("sound_on") : t("sound_off"))}</span></span>
      <span class="btn-row"><button type="button" class="btn btn--sm" data-snd="toggle">${esc(Sound.on() ? t("sound_mute") : t("sound_unmute"))}</button><button type="button" class="btn btn--sm" data-snd="test">${esc(t("sound_test"))}</button></span></div></div>
    <div class="pop__sec small muted">${esc(t("device"))}: ${esc(S.sys ? S.sys.device_id : "")}<br>${esc(t("legal_rev"))}: ${esc(S.sys ? S.sys.legal_revision : "")}</div>
    ${roleLvl() >= 2 ? `<div class="pop__sec"><button type="button" class="btn btn--sm" data-verify>${icon("lock", "i--16")}${esc(t("verify_chain"))}</button></div>` : ""}`;
  el.querySelectorAll("[data-snd]").forEach((b) => b.onclick = () => {
    if (b.dataset.snd === "test") { Sound.unlock(); Sound.alarm(true); return; }
    store.set("airadar.sound", Sound.on() ? "off" : "on");
    toast(Sound.on() ? t("sound_on") : t("sound_off"));
    fillSys(el);
  });
  const vb = el.querySelector("[data-verify]");
  if (vb) vb.onclick = () => { closePop(); location.hash = "#audit"; setTimeout(verifyChain, 50); };
}
$("#sysBtn").onclick = (e) => {
  if (POP && POP.anchor === e.currentTarget) { closePop(); return; }
  openPop(e.currentTarget, "", { cls: "pop--sys", label: t("system"), onOpen: fillSys });
  POP.el.style.width = "360px";
};
$("#userBtn").onclick = (e) => {
  if (POP && POP.anchor === e.currentTarget) { closePop(); return; }
  const dens = document.documentElement.dataset.density || "regular";
  openPop(e.currentTarget, `<div class="pop__sec"><b>${esc(S.me.full_name || S.me.username)}</b><span class="muted small">${esc(S.me.username)}; ${esc(t("role_" + S.me.role))}</span></div>
    <div class="pop__sec"><span class="pop__title" id="pmTheme">${esc(t("theme"))}</span><div class="seg seg--sm" role="radiogroup" aria-labelledby="pmTheme">${segHTML([["system", t("theme_system")], ["light", t("theme_light")], ["dark", t("theme_dark")]], themePref(), "data-theme-v")}</div></div>
    <div class="pop__sec"><span class="pop__title" id="pmDens">${esc(t("density"))}</span><div class="seg seg--sm" role="radiogroup" aria-labelledby="pmDens">${segHTML([["compact", t("dens_compact")], ["regular", t("dens_regular")], ["touch", t("dens_touch")]], dens, "data-dens")}</div></div>
    <div class="pop__sec" style="padding:4px 0">
      <button type="button" class="menu-item" data-um="keys" role="menuitem">${icon("keyboard")}${esc(t("shortcuts"))}</button>
      <button type="button" class="menu-item" data-um="pw" role="menuitem">${icon("lock")}${esc(t("change_pw"))}</button>
      <button type="button" class="menu-item menu-item--danger" data-um="logout" role="menuitem">${icon("logout")}${esc(t("sign_out"))}</button>
    </div>`, { label: t("user_menu"), onOpen(el) {
    el.querySelectorAll("[data-theme-v]").forEach((b) => b.onclick = () => { setTheme(b.dataset.themeV); el.querySelectorAll("[data-theme-v]").forEach((x) => x.setAttribute("aria-checked", String(x === b))); });
    el.querySelectorAll("[data-dens]").forEach((b) => b.onclick = () => { setDensity(b.dataset.dens); el.querySelectorAll("[data-dens]").forEach((x) => x.setAttribute("aria-checked", String(x === b))); });
    el.querySelector('[data-um="keys"]').onclick = () => { closePop(); showShortcuts(); };
    el.querySelector('[data-um="pw"]').onclick = () => { closePop(); changePassword(); };
    el.querySelector('[data-um="logout"]').onclick = logout;
  } });
  POP.el.style.width = "300px";
};
async function logout() {
  closePop();
  await api("/api/logout", { method: "POST" }).catch(() => {});
  store.set("airadar.session", null);
  location.hash = "";
  location.reload();
}
async function changePassword() {
  const v = await Dialogs.formDialog({
    title: t("change_pw"), submitLabel: t("change_pw"),
    fields: [
      { name: "old", label: t("pw_old"), type: "password", required: true, autocomplete: "current-password" },
      { name: "new", label: t("pw_new"), type: "password", required: true, autocomplete: "new-password", hint: t("pw_hint") },
    ],
    validate: (x) => (x.new && x.new.length < 8 ? { new: t("pw_hint") } : {}),
  });
  if (!v) return;
  try { await api("/api/password", { method: "POST", body: JSON.stringify(v) }); toast(t("saved")); } catch (e) { toast(e.message, "error"); }
}

/* pulkstenis */
function tickClock() {
  const n = nowS();
  $("#clock").textContent = fmtHMS(n);
  const m = fmtHM(n);
  if ($("#clockSr").textContent !== m) $("#clockSr").textContent = m;
}

/* testa režīms */
const isMock = () => !!S.sys && ((S.sys.registries && S.sys.registries.mode === "mock") || S.sys.registry === "mock");
function renderTestbar() {
  const tb = $("#testbar");
  tb.hidden = !isMock();
  if (isMock()) tb.innerHTML = `${shape("dia", "caut")}<span>${esc(t("test_mode_bar"))}</span>`;
}

/* ======================================================================= meklēšana (ar mērķi) */
const PURPOSES = ["case_review", "police", "subject", "other"];
function openSearch() {
  const q = $("#q");
  if (POP && POP.anchor === q) return;
  const last = (() => { try { return JSON.parse(sessionStorage.getItem("airadar.purpose") || "{}"); } catch { return {}; } })();
  openPop(q, `<form class="pop__sec" id="searchPanel" novalidate>
      <div class="field"><label for="spPurpose">${esc(t("search_purpose"))}</label>
        <select id="spPurpose" name="purpose" required><option value="">${esc(t("choose"))}</option>${PURPOSES.map((p) => `<option value="${p}"${last.purpose === p ? " selected" : ""}>${esc(t("purpose_" + p))}</option>`).join("")}</select></div>
      <div class="field" data-other ${last.purpose === "other" ? "" : "hidden"}><label for="spOther">${esc(t("purpose_other_text"))}</label><input id="spOther" name="other" value="${esc(last.other || "")}"></div>
      <div class="field"><label for="spRef">${esc(t("search_ref"))}</label><span class="field__hint">${esc(t("search_ref_hint"))}</span><input id="spRef" name="ref" value="${esc(last.ref || "")}"></div>
      <p class="hint" id="spWhy"></p>
      <div class="btn-row btn-row--end"><button type="submit" class="btn btn--primary" id="spGo" aria-describedby="spWhy">${icon("search", "i--16")}${esc(t("search"))}</button></div>
      <div id="spRes"></div>
    </form>`, { cls: "search-panel", alignLeft: true, focus: false, label: t("search_ph"), onOpen(el) {
    const f = el.querySelector("form");
    const sync = () => {
      const p = f.purpose.value, ok = !!p && (p !== "other" || f.other.value.trim()) && !!$("#q").value.trim();
      el.querySelector("[data-other]").hidden = p !== "other";
      const go = el.querySelector("#spGo");
      go.setAttribute("aria-disabled", String(!ok));
      go.disabled = false;
      el.querySelector("#spWhy").textContent = !$("#q").value.trim() ? t("search_need_plate") : ok ? t("search_audited") : t("search_need_purpose");
      return ok;
    };
    f.addEventListener("input", sync); f.addEventListener("change", sync); q.addEventListener("input", sync);
    sync();
    f.addEventListener("submit", (e) => { e.preventDefault(); if (!sync()) { f.purpose.focus(); return; } runSearch(f); });
  } });
}
async function runSearch(f) {
  const plate = $("#q").value.trim().toUpperCase();
  const p = { purpose: f.purpose.value, other: f.other.value.trim(), ref: f.ref.value.trim() };
  try { sessionStorage.setItem("airadar.purpose", JSON.stringify(p)); } catch { /* */ }
  if (has("/api/search")) {
    const res = f.querySelector("#spRes");
    res.innerHTML = `<p class="loading-text">${esc(t("loading"))}</p>`;
    try {
      const q = new URLSearchParams({ plate, purpose: p.purpose === "other" ? `other: ${p.other}` : p.purpose, ref: p.ref });
      const r = await api(`/api/search?${q}`);
      const rows = Array.isArray(r) ? r : r.results || r.violations || [];
      res.innerHTML = rows.length ? `<ul class="checklist">${rows.slice(0, 20).map((v) => `<li>${caseShape(v)}<a href="#case/${v.id}">${plateHTML(v.plate_display, v.plate_kind)}</a><span class="small muted">${esc(fmtWhen(v.ts))}</span></li>`).join("")}</ul>` : `<p class="empty">${esc(t("search_none"))}</p>`;
    } catch (e) { res.innerHTML = `<p class="err">${esc(e.message)}</p>`; }
    return;
  }
  closePop();
  S.casesFilter = { ...S.casesFilter, seg: "all", plate, status: "" };
  location.hash = `#cases?plate=${encodeURIComponent(plate)}`;
  if (S.view === "cases") route(true);
}
$("#q").addEventListener("input", () => { if ($("#q").value.trim()) openSearch(); });
$("#q").addEventListener("focus", () => { if ($("#q").value.trim()) openSearch(); });
$("#searchForm").addEventListener("submit", (e) => {
  e.preventDefault();
  if (!$("#q").value.trim()) return;
  openSearch();
  const f = $("#searchPanel");
  if (f) f.requestSubmit();
});

/* ======================================================================= īsinājumtaustiņi */
const keysOn = () => store.get("airadar.keys", "on") !== "off";
async function showShortcuts() {
  const rows = [
    ["/", "k_search"], ["g o … g a", "k_goto"], ["?", "k_help"], ["Esc", "k_esc"], ["P", "k_pause"], ["J / K", "k_jk"],
    ["A", "k_approve"], ["R", "k_reject"], ["N", "k_plate"], ["U", "k_undo"], ["← / →, Space", "k_frames"], ["Z, + / −", "k_loupe"], ["O", "k_orig"], ["0", "k_levels"],
  ];
  const ok = await Dialogs.confirmDialog({
    title: t("shortcuts"),
    bodyHTML: `<table class="tbl"><tbody>${rows.map(([k, d]) => `<tr><td class="num" style="white-space:nowrap">${k.split(", ").map((x) => `<kbd>${esc(x)}</kbd>`).join(" ")}</td><td>${esc(t(d))}</td></tr>`).join("")}</tbody></table>
      <p class="hint">${esc(t("k_note"))}</p><p><b>${esc(keysOn() ? t("k_single_on") : t("k_single_off"))}</b></p>`,
    confirmLabel: keysOn() ? t("k_disable") : t("k_enable"), cancelLabel: t("close"),
  });
  if (ok) { store.set("airadar.keys", keysOn() ? "off" : "on"); savePrefs({ shortcuts: keysOn() ? "on" : "off" }); toast(keysOn() ? t("k_single_on") : t("k_single_off")); }
}
let gPending = 0;
const GO = Object.fromEntries(NAV.filter((n) => n.g).map((n) => [n.g, n.v]));
const VIEW_KEYS = {};
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    if (POP) { closePop(true); e.preventDefault(); return; }
    if (document.documentElement.dataset.railOverlay === "open") { toggleRailOverlay(false); $("#menuBtn").focus(); return; }
    hideTip();
    if (isWall() && S.me) { location.href = `${location.pathname}#overview`; return; }
  }
  if (!S.me || e.defaultPrevented || isWall()) return;
  if (document.querySelector("dialog[open], [aria-modal='true']")) return;
  if (e.target.closest && e.target.closest("input, textarea, select, [contenteditable='true']")) return;
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  const k = e.key;
  if (k === "/") { e.preventDefault(); $("#q").focus(); return; }
  if (k === "?") { e.preventDefault(); showShortcuts(); return; }
  if (!keysOn()) return;
  if (gPending && Date.now() - gPending < 1500) {
    gPending = 0;
    const v = GO[k.toLowerCase()];
    if (v) { e.preventDefault(); location.hash = `#${v}`; }
    return;
  }
  if (k === "g") { gPending = Date.now(); return; }
  const h = VIEW_KEYS[S.view];
  if (h) h(e);
});

/* ======================================================================= dati un tiešraide */
function trackDowntime(cams) {
  const t0 = nowS();
  cams.forEach((c) => {
    const bad = camState(c) === "nosignal";
    const open = S.downs.find((d) => d.cid === c.id && !d.to);
    if (bad && !open) S.downs.push({ cid: c.id, from: t0, to: null });
    if (!bad && open) open.to = t0;
  });
  if (S.downs.length > 200) S.downs.splice(0, S.downs.length - 200);
}
async function refreshCams() {
  try {
    const cams = await api("/api/cameras");
    trackDowntime(cams);
    S.cams = cams;
    updateSys();
    if (window.ShiftLane) ShiftLane.setDowns(S.downs);
    if (S.view === "overview") updateCamTiles();
    if (isWall()) updateWallCams();
  } catch { /* nākamajā reizē */ }
}
async function refreshAlerts() {
  try {
    const [un, recent] = await Promise.all([api("/api/alerts?unacked=true&limit=200"), api("/api/alerts?limit=200")]);
    S.alerts = un.filter((a) => !S.ackedLocal.has(a.id));
    S.alertsRecent = recent;
    S.alertsUnacked = S.alerts.length;
    updateBadges();
    if (window.ShiftLane) ShiftLane.setAlerts(S.alertsRecent, activeAlertsWithSynthetic());
    if (S.view === "overview") { renderPinned(); renderOvKpis(); }
    if (isWall()) renderWallFeed();
  } catch { /* */ }
}
function activeAlertsWithSynthetic() {
  const list = [...S.alerts];
  if (S.integrity && !S.integrity.ok && !S.ackedLocal.has("integrity")) {
    list.push({ id: "integrity", type: "integrity_broken", camera_id: "", severity: "critical", ts: S.integrity.at / 1000 || nowS(), data: { text: t("chain_broken") }, synthetic: true });
  }
  return list;
}
async function refreshCounts() {
  try {
    const s = await api("/api/stats/summary?hours=24");
    S.summary = s;
    S.reviewCount = ((s.by_status || []).find((x) => x.status === "review") || {}).n || 0;
    if (S.reviewCount) {
      const o = await api(`/api/violations?status=review&limit=1&offset=${Math.max(0, S.reviewCount - 1)}`).catch(() => []);
      S.oldestReview = o[0] || null;
    } else S.oldestReview = null;
    updateBadges();
    if (window.ShiftLane) ShiftLane.setCounts({ review: S.reviewCount });
    if (S.view === "overview") { renderOvKpis(); renderTraffic(); }
    if (isWall()) renderWallKpis();
  } catch { /* */ }
}
async function refreshShiftCases() {
  if (!window.ShiftLane) return;
  const sh = ShiftLane.shift();
  if (!sh) return;
  try { ShiftLane.setCases(await api(`/api/violations?status=review&since=${Math.floor(sh.start)}&limit=500`)); } catch { /* */ }
}
let dbT = {};
const debounce = (k, fn, ms) => { clearTimeout(dbT[k]); dbT[k] = setTimeout(fn, ms); };
function startLive() {
  stopLive();
  tickClock();
  S.timers.clock = setInterval(tickClock, 1000);
  S.timers.cams = setInterval(refreshCams, 10000);
  S.timers.alerts = setInterval(refreshAlerts, 15000);
  S.timers.counts = setInterval(refreshCounts, 30000);
  S.timers.shift = setInterval(refreshShiftCases, 60000);
  S.timers.feedSum = setInterval(announceFeed, 30000);
  connectWS();
}
function stopLive() {
  ["clock", "cams", "alerts", "counts", "shift", "feedSum"].forEach((k) => clearInterval(S.timers[k]));
  clearTimeout(S.timers.ws);
  if (S.wsObj) { const w = S.wsObj; S.wsObj = null; w.onclose = null; try { w.close(); } catch { /* */ } }
  if (window.ShiftLane) ShiftLane.stop();
}
function connectWS() {
  if (S.wsObj || !S.me) return;
  let ws;
  try { ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`); } catch { return; }
  S.wsObj = ws;
  ws.onopen = () => { S.ws = "open"; updateSys(); };
  ws.onmessage = (m) => { try { onEvent(JSON.parse(m.data)); } catch { /* bojāts notikums */ } };
  ws.onclose = () => { S.ws = "closed"; S.wsObj = null; updateSys(); if (S.me) S.timers.ws = setTimeout(connectWS, 3000); };
}
const FEEDSUM = { v: 0, a: {} };
function announceFeed() {
  const parts = [];
  if (FEEDSUM.v) parts.push(tf("sum_viol", { n: FEEDSUM.v }));
  Object.entries(FEEDSUM.a).forEach(([p, n]) => parts.push(tf("sum_alert", { n, p })));
  if (parts.length) $("#liveFeed").textContent = parts.join(", ");
  FEEDSUM.v = 0; FEEDSUM.a = {};
}
function onEvent(ev) {
  if (ev.kind === "violation") {
    FEEDSUM.v++;
    const v = { id: ev.id, uid: ev.uid, type: ev.type, camera_id: ev.camera_id, plate_display: ev.plate, ts: ev.ts, measured: ev.measured, status: "review",
      plate_conf: (ev.flags || []).includes("plate_low_confidence") || !ev.plate ? 0 : 1, sanction: { fine_applied: ev.fine }, flags: ev.flags };
    Feed.push({ kind: "violation", v });
    if (window.ShiftLane) ShiftLane.addCase(v);
    debounce("counts", refreshCounts, 2000);
    if (S.view === "cases" && window.CaseUI) debounce("cases", () => CaseUI.softReload(), 2500);
  } else if (ev.kind === "alert") {
    const a = { id: ev.id, type: ev.type, camera_id: ev.camera_id, severity: ev.severity, data: ev.data || {}, ts: ev.ts, snapshot: null, acknowledged_at: null };
    const p = prioOf(a);
    FEEDSUM.a[`P${p}`] = (FEEDSUM.a[`P${p}`] || 0) + 1;
    S.alerts.unshift(a);
    S.alertsRecent.unshift(a);
    S.alertsUnacked = S.alerts.length;
    updateBadges();
    if (p === 4) toast(`P4 ${vt(a.type)}; ${camName(a.camera_id)}`, { duration: 5000 });
    Feed.push({ kind: "alert", a });
    if (window.ShiftLane) ShiftLane.setAlerts(S.alertsRecent, activeAlertsWithSynthetic());
    if (S.view === "overview") { renderPinned(); renderOvKpis(); }
    if (S.view === "alerts") debounce("alerts", () => viewAlerts($("#v-alerts"), null, null, true), 800);
    if (isWall()) renderWallFeed();
  } else if (ev.kind === "review") {
    debounce("counts", refreshCounts, 1000);
    debounce("shift", refreshShiftCases, 1500);
    if (window.CaseUI) CaseUI.onReview(ev);
  } else if (ev.kind === "passage") {
    if ((S.view === "overview" || isWall()) && !S.timers.pass) S.timers.pass = setTimeout(() => { S.timers.pass = null; refreshCounts(); }, 10000);
  }
}

/* trauksmju kvitēšana */
async function ackAlert(a, comment) {
  if (a.synthetic) { S.ackedLocal.add(a.id); }
  else await api(`/api/alerts/${a.id}/ack`, { method: "POST", body: JSON.stringify({ comment: comment || "" }) });
  S.alerts = S.alerts.filter((x) => x.id !== a.id);
  const r = S.alertsRecent.find((x) => x.id === a.id);
  if (r) { r.acknowledged_at = nowS(); r.acknowledged_by = S.me.username; }
  S.alertsUnacked = S.alerts.length;
  updateBadges();
  if (window.ShiftLane) ShiftLane.setAlerts(S.alertsRecent, activeAlertsWithSynthetic());
  if (S.view === "overview") { renderPinned(); renderOvKpis(); Feed.render(); }
  refreshAlerts();
}
async function ackWithUI(a) {
  let comment = "";
  if (prioOf(a) === 1) {
    const v = await Dialogs.formDialog({
      title: tf("ack_p1_title", { x: vt(a.type) }), submitLabel: t("ack"),
      fields: [{ name: "comment", label: t("ack_comment"), type: "textarea", required: true, hint: t("ack_comment_hint") }],
    });
    if (!v) return false;
    comment = v.comment;
  }
  try { await ackAlert(a, comment); toast(t("al_acked_toast")); return true; } catch (e) { toast(e.message, "error"); return false; }
}

/* ======================================================================= lente (pārskats, siena) */
const Feed = {
  items: [], pending: [], paused: false, hover: false, seeded: false,
  norm(x) { return x; },
  held() { const l = $("#feedList"); return Feed.paused || Feed.hover || (l && l.scrollTop > 4); },
  push(item) {
    item.isNew = true;
    item.at = Date.now();
    if (Feed.held()) { Feed.pending.unshift(item); Feed.renderNew(); return; }
    Feed.items.unshift(item);
    if (Feed.items.length > 200) Feed.items.length = 200;
    const l = $("#feedList");
    if (l) { l.insertAdjacentHTML("afterbegin", feedItemHTML(item, isWall())); while (l.children.length > 200) l.lastElementChild.remove(); }
    setTimeout(() => { item.isNew = false; const el = document.querySelector(`[data-feed="${feedKey(item)}"]`); if (el) el.classList.remove("is-new"); }, 5000);
  },
  flush() {
    Feed.items = [...Feed.pending, ...Feed.items].slice(0, 200);
    Feed.pending = [];
    Feed.render();
    const l = $("#feedList"); if (l) l.scrollTop = 0;
  },
  renderNew() {
    const b = $("#feedNew");
    if (!b) return;
    b.hidden = !Feed.pending.length;
    b.textContent = tf("feed_new", { n: Feed.pending.length });
  },
  render() {
    const l = $("#feedList");
    if (!l) return;
    l.innerHTML = Feed.items.map((x) => feedItemHTML(x, isWall())).join("") || `<li class="feed-more">${esc(t("feed_empty"))}</li>`;
    Feed.renderNew();
  },
  async seed() {
    if (Feed.seeded) return;
    Feed.seeded = true;
    try {
      const [vs, al] = await Promise.all([api("/api/violations?limit=40"), api("/api/alerts?limit=20")]);
      Feed.items = [...vs.map((v) => ({ kind: "violation", v })), ...al.map((a) => ({ kind: "alert", a }))]
        .sort((x, y) => (y.v || y.a).ts - (x.v || x.a).ts).slice(0, 200);
    } catch { Feed.seeded = false; }
  },
  togglePause() {
    Feed.paused = !Feed.paused;
    const b = $("#feedPause");
    if (b) { b.setAttribute("aria-pressed", String(Feed.paused)); b.innerHTML = `${icon(Feed.paused ? "play" : "pause", "i--16")}${esc(Feed.paused ? t("feed_resume") : t("feed_pause"))}<kbd>P</kbd>`; }
    if (!Feed.paused && !Feed.hover) Feed.flush();
  },
};
const feedKey = (x) => (x.kind === "violation" ? `v${x.v.id}` : `a${x.a.id}`);
function feedItemHTML(x, wall) {
  if (x.kind === "violation") {
    const v = x.v, m = v.measured || {};
    const sp = m.speed_kmh != null ? `<span class="num">${fmtNum(m.speed_kmh, 0)}${NB}km/h</span>` : "";
    const lim = m.limit_kmh != null ? `<span>${esc(t("zone_word"))} ${fmtNum(m.limit_kmh)}</span>` : "";
    const ex = m.excess_kmh != null ? `<span class="num excess">+${fmtNum(m.excess_kmh)}</span>` : "";
    const fine = v.sanction && v.sanction.fine_applied != null ? `<span class="num">${fmtNum(v.sanction.fine_applied)}${NB}€</span>` : "";
    return `<li class="feed-item${x.isNew ? " is-new" : ""}" data-feed="v${v.id}">${caseShape(v)}<span class="feed-item__t">${esc(fmtHMS(v.ts))}</span>
      <div class="feed-item__body"><span class="feed-item__title">${esc(vt(v.type))}</span>
        <div class="feed-item__row"><span>${esc(camName(v.camera_id))}</span>${plateHTML(v.plate_display, v.plate_kind, "s", { mask: wall })}${sp}${lim}${ex}${wall ? "" : fine}</div></div>
      ${wall ? "" : `<a class="btn btn--sm feed-item__act" href="#case/${v.id}">${esc(t("open"))}</a>`}</li>`;
  }
  const a = x.a, p = prioOf(a), acked = !!a.acknowledged_at;
  return `<li class="feed-item${x.isNew ? " is-new" : ""}" data-feed="a${a.id}">${alertShape(a, 16)}<span class="feed-item__t">${esc(fmtHMS(a.ts))}</span>
    <div class="feed-item__body"><span class="feed-item__title">P${p} ${esc(vt(a.type))}</span>
      <div class="feed-item__row"><span>${esc(camName(a.camera_id))}</span>${a.data && a.data.plate ? plateHTML(a.data.plate, null, "s", { mask: wall }) : ""}${wall ? "" : `<span>${esc(alertText(a))}</span>`}</div></div>
    ${wall ? "" : acked ? `<span class="chip chip--handled feed-item__act">${esc(t("al_acked"))}</span>` : `<button type="button" class="btn btn--sm feed-item__act" data-ack="${a.id}">${esc(t("ack"))}</button>`}</li>`;
}
function pinnedHTML(wall) {
  const pins = S.alerts.filter((a) => prioOf(a) <= 2).sort((a, b) => prioOf(a) - prioOf(b) || a.ts - b.ts);
  if (!pins.length) return "";
  return pins.slice(0, 3).map((a) => {
    const p = prioOf(a);
    return `<div class="feed-item feed-item--${P_TONE[p]}">${alertShape(a, 16)}<span class="feed-item__t">${esc(fmtHMS(a.ts))}</span>
      <div class="feed-item__body"><span class="feed-item__title">P${p} ${esc(vt(a.type))}</span><div class="feed-item__row"><span>${esc(camName(a.camera_id))}</span><span>${esc(fmtAge(a.ts))}</span>${wall ? "" : `<span>${esc(alertText(a))}</span>`}</div></div>
      ${wall ? "" : `<button type="button" class="btn btn--sm feed-item__act" data-ack="${esc(a.id)}">${esc(t("ack"))}</button>`}</div>`;
  }).join("") + (pins.length > 3 ? `<a class="feed-more" href="#alerts">${esc(tf("more_n", { n: pins.length - 3 }))}</a>` : "");
}
function renderPinned() { const el = $("#feedPinned"); if (el) el.innerHTML = pinnedHTML(isWall()); }
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-ack]");
  if (!b || b.closest(".view--alerts-table")) return;
  const id = b.dataset.ack;
  const a = S.alerts.find((x) => String(x.id) === id) || S.alertsRecent.find((x) => String(x.id) === id);
  if (!a) return;
  b.disabled = true;
  if (await ackWithUI(a)) { const li = b.closest("[data-feed]"); if (li) { const it = Feed.items.find((x) => x.kind === "alert" && String(x.a.id) === id); if (it) it.a.acknowledged_at = nowS(); li.outerHTML = feedItemHTML(it || { kind: "alert", a: { ...a, acknowledged_at: nowS() } }); } }
  else b.disabled = false;
});

/* ======================================================================= maršrutēšana */
const VIEWS = {
  overview: viewOverview,
  cases: (el, arg, q) => (window.CaseUI ? CaseUI.queue(el, q) : moduleMissing(el, "nav_cases")),
  case: (el, arg) => (window.CaseUI ? CaseUI.open(el, +arg) : moduleMissing(el, "case_word")),
  alerts: viewAlerts, cameras: viewCameras, training: viewTraining, stats: viewStats, legal: viewLegal, metrology: viewMetrology, audit: viewAudit,
};
function parseHash() {
  let h = (location.hash || "").slice(1);
  let q = "";
  const qi = h.indexOf("?");
  if (qi >= 0) { q = h.slice(qi + 1); h = h.slice(0, qi); }
  let [v, ...rest] = h.split("/");
  v = decodeURIComponent(v || "");
  if (v === "violations") v = "cases";
  if (!VIEWS[v]) v = isPhone() ? "alerts" : "overview";
  if ((v === "audit" || v === "training") && roleLvl() < 2) v = isPhone() ? "alerts" : "overview";
  return { v, arg: rest.join("/"), q: new URLSearchParams(q) };
}
function moduleMissing(el, key) {
  el.innerHTML = `<div class="view__head"><h1 tabindex="-1">${esc(t(key))}</h1></div><div class="panel"><p class="empty">${esc(t("module_unavailable"))}</p></div>`;
}
function errorBlock(e) { return `<div class="notice notice--crit" role="alert">${shape("tri", "high")}<span>${esc(t("err_load"))}: ${esc(e.message || e)}</span></div>`; }
let routeSeq = 0;
async function route(rerender) {
  if (!S.me || isWall()) return;
  const { v, arg, q } = parseHash();
  const changed = v !== S.view || arg !== S.arg;
  if (!changed && !rerender && v !== "cases") return;
  if (S.leave) { const lv = S.leave; S.leave = null; try { lv(); } catch { /* */ } }
  S.view = v; S.arg = arg; S.query = q;
  const mySeq = ++routeSeq;
  $$("#main > section").forEach((sec) => { sec.hidden = sec.id !== `v-${v}`; });
  markNav(); closePop(); hideTip();
  if (document.documentElement.dataset.railOverlay === "open") toggleRailOverlay(false);
  document.title = `${t(TITLE[v])}, AI RADAR Latvija`;
  const el = $(`#v-${v}`);
  try { await VIEWS[v](el, arg, q); } catch (e) {
    if (e.status === 401) return;
    if (mySeq === routeSeq) { const out = v === "cameras" ? $("#camsOut") : v === "stats" ? $("#statsOut") : el; out.innerHTML = errorBlock(e); }
  }
  if (mySeq !== routeSeq) return;
  if (changed) {
    $("#main").scrollTop = 0;
    if (!S.firstRoute) { const h1 = el.querySelector("h1"); if (h1) { h1.tabIndex = -1; h1.focus({ preventScroll: true }); } }
  }
  S.firstRoute = false;
}
window.addEventListener("hashchange", () => route());

/* ======================================================================= PĀRSKATS */
function viewOverview(el) {
  const mode = store.get("airadar.camview", "grid");
  el.innerHTML = `<div class="view__head"><h1>${esc(t("nav_overview"))}</h1><span class="muted">${esc(t("last_24h"))}</span>
      <a class="btn" href="?wall=1#overview" target="_blank" rel="noopener">${icon("wall")}${esc(t("wall"))}</a></div>
    <div class="kpis" id="ovKpis"></div>
    <div><h2 class="sr-only">${esc(t("traffic_24h"))}</h2><div class="kpis kpis--sm" id="ovTraffic" aria-label="${esc(t("traffic_24h"))}"></div></div>
    <div class="ov-grid">
      <section class="panel ov-cams" aria-labelledby="ovCamH">
        <div class="panel__head"><h2 id="ovCamH">${esc(t("nav_cameras"))}</h2>
          <div class="seg" role="radiogroup" aria-label="${esc(t("cam_view"))}" id="ovCamSeg">${segHTML([["grid", t("view_grid")], ["map", t("view_map")], ["list", t("view_list")]], mode, "data-cv")}</div></div>
        <div id="ovCamBody"></div>
      </section>
      <section class="panel panel--flush feed" aria-labelledby="feedH">
        <div class="feed__head"><h2 id="feedH">${esc(t("live_events"))}</h2>
          <button type="button" class="btn btn--sm btn--ghost" id="feedPause" aria-pressed="false">${icon("pause", "i--16")}${esc(t("feed_pause"))}<kbd>P</kbd></button></div>
        <div class="feed__pinned" id="feedPinned"></div>
        <button type="button" class="btn btn--sm feed__new" id="feedNew" hidden></button>
        <ol class="feed__list" id="feedList" aria-label="${esc(t("live_events"))}"></ol>
      </section>
    </div>`;
  Feed.paused = false; Feed.hover = false;
  $("#feedPause").onclick = Feed.togglePause;
  $("#feedNew").onclick = Feed.flush;
  const fl = $("#feedList");
  fl.addEventListener("mouseenter", () => { Feed.hover = true; });
  fl.addEventListener("mouseleave", () => { Feed.hover = false; if (!Feed.paused && fl.scrollTop <= 4 && Feed.pending.length) Feed.flush(); });
  fl.addEventListener("scroll", () => { if (fl.scrollTop <= 4 && !Feed.paused && !Feed.hover && Feed.pending.length) Feed.flush(); });
  $$("#ovCamSeg [data-cv]").forEach((b) => b.onclick = () => {
    store.set("airadar.camview", b.dataset.cv);
    $$("#ovCamSeg [data-cv]").forEach((x) => x.setAttribute("aria-checked", String(x === b)));
    renderCamBody(b.dataset.cv);
  });
  renderOvKpis(); renderTraffic(); renderPinned();
  renderCamBody(mode);
  Feed.seed().then(() => { if (S.view === "overview") Feed.render(); });
  Feed.render();
  S.leave = () => { stopStreams(el); destroyMap(); };
  VIEW_KEYS.overview = (e) => { if (e.key.toLowerCase() === "p") { e.preventDefault(); Feed.togglePause(); } };
}
function kpiHTML(o) {
  const tag = o.href ? "a" : "div";
  return `<${tag} class="kpi"${o.href ? ` href="${o.href}"` : ""}><span class="kpi__label">${esc(o.label)}</span><span class="kpi__value">${o.shape || ""}${esc(o.value)}</span>${o.ctx != null ? `<span class="kpi__ctx">${esc(o.ctx)}</span>` : ""}</${tag}>`;
}
function ovKpiData() {
  const s = S.summary || { by_type: [] };
  const nViol = (s.by_type || []).reduce((a, b) => a + b.n, 0);
  const al = S.alerts.length, hp = highestPrio(S.alerts);
  const run = S.cams.filter((c) => ["run", "stats"].includes(camState(c))).length;
  const nosig = S.cams.filter((c) => camState(c) === "nosignal").length;
  const integ = S.integrity;
  return [
    { label: t("k_viol_24h"), value: fmtNum(nViol), ctx: t("last_24h"), href: "#cases?seg=all" },
    { label: t("cs_review"), value: fmtNum(S.reviewCount), shape: S.reviewCount ? shape("dia", "caut", { size: 16 }) : "", ctx: S.oldestReview ? tf("oldest", { t: fmtAge(S.oldestReview.ts) }) : t("none_waiting"), href: "#cases" },
    { label: t("al_active"), value: fmtNum(al), shape: al ? shape(P_SHAPE[hp], P_TONE[hp], { size: 16, label: `P${hp}` }) : "", ctx: al ? tf("highest_p", { p: hp }) : t("none_active"), href: "#alerts" },
    { label: t("nav_cameras"), value: `${run}${NB}/${NB}${S.cams.length}`, shape: nosig ? shape("tri", "high", { size: 16 }) : "", ctx: nosig ? tf("cams_nosig_n", { n: nosig }) : t("cams_all_ok"), href: "#cameras" },
    { label: t("sys_chain"), value: !integ ? "—" : integ.ok ? t("chain_whole") : t("chain_broken_short"), shape: !integ ? "" : integ.ok ? shape("circ", "ok", { size: 16, filled: false }) : shape("oct", "crit", { size: 16 }), ctx: integ ? tf("checked_at", { t: fmtHM(integ.at / 1000) }) : t("chain_unchecked"), href: roleLvl() >= 2 ? "#audit" : null },
  ];
}
function renderOvKpis() { const el = $("#ovKpis"); if (el) el.innerHTML = ovKpiData().map(kpiHTML).join(""); }
function renderTraffic() {
  const el = $("#ovTraffic"), s = S.summary;
  if (!el || !s) return;
  el.innerHTML = [
    { label: t("k_vehicles_l"), value: fmtNum(s.vehicles) }, { label: t("k_avg_l"), value: s.avg_speed != null ? `${fmtNum(s.avg_speed, 1)}${NB}km/h` : "—" },
    { label: t("k_v85_l"), value: s.v85 != null ? `${fmtNum(s.v85)}${NB}km/h` : "—" }, { label: t("k_compliance_l"), value: s.compliance != null ? `${fmtNum(s.compliance, 1)}${NB}%` : "—" },
  ].map(kpiHTML).join("");
}
function stopStreams(root) { $$("img[data-stream]", root).forEach((i) => { i.removeAttribute("src"); }); }
function camTileHTML(c, wall) {
  const st = camState(c), live = ["run", "stats", "degraded"].includes(st) && c.status !== "starting";
  const paused = !wall && reducedMotion();
  const src = `/api/cameras/${encodeURIComponent(c.id)}/${paused ? "snapshot" : "stream"}`;
  return `<div class="cam${paused ? " is-paused" : ""}" data-id="${esc(c.id)}">
    <div class="cam__stage">${live ? `<img data-stream alt="${esc(tf("cam_live_alt", { n: c.name }))}" src="${src}">` : `<div class="cam__off">${icon("camera")}<span>${esc(camStatusText(c))}</span></div>`}
      ${wall || !live ? "" : `<div class="cam__ctl"><button type="button" class="btn btn--sm" data-cam-pause="${esc(c.id)}" aria-pressed="${paused}">${icon(paused ? "play" : "pause", "i--16")}${esc(paused ? t("play") : t("pause"))}</button></div>`}</div>
    <div class="cam__cap"><span class="cam__name">${esc(c.name)}</span><span class="cam__st" data-st>${camShape(c)}<span>${esc(camStatusText(c))}</span></span>
      ${!wall && qsCTA(c) ? `<button type="button" class="btn btn--sm cam__qs" data-cam-qs="${esc(c.id)}" aria-label="${esc(tf("cam_qs_for", { n: c.name }))}">${icon("levels", "i--16")}${esc(t("cam_qs"))}</button>` : ""}</div></div>`;
}
/* nekalibrētai strādājošai kamerai — aicinājums uz ātro iestatīšanu (tikai administratoram, kas to var pabeigt) */
const qsCTA = (c) => c.calibrated === false && roleLvl() >= 3 && qsReady();
function renderCamBody(mode) {
  const body = $("#ovCamBody");
  if (!body) return;
  stopStreams(body); destroyMap();
  if (mode === "map") {
    body.innerHTML = `<div class="ov-map" id="map" role="region" aria-label="${esc(t("camera_map"))}"></div>`;
    drawMap();
  } else if (mode === "list") {
    body.innerHTML = `<div class="tbl-wrap"><table class="tbl"><thead><tr><th>${esc(t("st_short"))}</th><th>${esc(t("camera"))}</th><th class="num">FPS</th><th class="num">${esc(t("tracks"))}</th></tr></thead><tbody>
      ${S.cams.map((c) => `<tr><td class="st-cell">${camShape(c)}</td><td><b>${esc(c.name)}</b><br><span class="small muted">${esc(camStatusText(c))}</span></td><td class="num">${fmtNum(c.fps, 1)}</td><td class="num">${fmtNum(c.tracks)}</td></tr>`).join("")}</tbody></table></div>`;
  } else {
    body.innerHTML = `<div class="camwall" id="camwall">${S.cams.map((c) => camTileHTML(c)).join("") || `<p class="empty">${esc(t("cams_hint"))}</p>`}</div>`;
    body.dataset.sig = camSig(true);
    bindCamTiles(body);
  }
}
/* flīžu paraksts: mainās tiešraides stāvoklis (vai, ja cta, kalibrācijas aicinājums) → flīzes zīmē no jauna */
const camSig = (cta) => S.cams.map((c) => `${c.id}:${["run", "stats", "degraded"].includes(camState(c)) && c.status !== "starting" ? 1 : 0}${cta && qsCTA(c) ? "q" : ""}`).join(",");
function bindCamTiles(root) {
  $$("[data-cam-qs]", root).forEach((b) => b.onclick = () => openQuickSetup(b.dataset.camQs));
  $$("[data-cam-pause]", root).forEach((b) => b.onclick = (e) => {
    e.stopPropagation();
    const tile = b.closest(".cam"), img = tile.querySelector("img"), paused = !tile.classList.contains("is-paused");
    tile.classList.toggle("is-paused", paused);
    img.src = `/api/cameras/${encodeURIComponent(tile.dataset.id)}/${paused ? "snapshot" : "stream"}?t=${Date.now()}`;
    b.setAttribute("aria-pressed", String(paused));
    b.innerHTML = `${icon(paused ? "play" : "pause", "i--16")}${esc(paused ? t("play") : t("pause"))}`;
  });
}
function updateCamTiles() {
  const body = $("#ovCamBody");
  if (!body) return;
  const mode = store.get("airadar.camview", "grid");
  if (mode === "grid" && body.dataset.sig !== camSig(true)) { renderCamBody("grid"); return; }
  if (mode === "list") { renderCamBody("list"); return; }
  if (mode === "map") { drawMarkers(); return; }
  S.cams.forEach((c) => {
    const st = body.querySelector(`.cam[data-id="${CSS.escape(c.id)}"] [data-st]`);
    if (st) st.innerHTML = `${camShape(c)}<span>${esc(camStatusText(c))}</span>`;
  });
}
function destroyMap() { if (S.map) { try { S.map.remove(); } catch { /* */ } S.map = null; S.markers = {}; } }
function drawMap() {
  const box = $("#map");
  if (!box) return;
  const off = () => {
    if (box.querySelector(".map-off")) return;
    box.insertAdjacentHTML("beforeend", `<div class="map-off" role="status"><span>${esc(t("map_offline"))}</span><button type="button" class="linkbtn" data-cv-list>${esc(t("view_list_link"))}</button></div>`);
    box.querySelector("[data-cv-list]").onclick = () => { $('#ovCamSeg [data-cv="list"]')?.click(); };
  };
  if (!window.L) { off(); return; }
  S.map = L.map(box, { zoomControl: true, attributionControl: true }).setView([56.88, 24.6], 7);
  const url = (S.sys && S.sys.map_tiles_url) || "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
  const layer = L.tileLayer(url, { maxZoom: 19, attribution: (S.sys && S.sys.map_tiles_attribution) || "© OpenStreetMap" }).addTo(S.map);
  let errs = 0;
  layer.on("tileerror", () => { if (++errs >= 2) off(); });
  drawMarkers(true);
  setTimeout(() => S.map && S.map.invalidateSize(), 60);
}
function drawMarkers(fit) {
  if (!S.map || !window.L) return;
  Object.values(S.markers).forEach((m) => m.remove());
  S.markers = {};
  const pts = [];
  S.cams.forEach((c) => {
    const loc = c.location || {};
    if (loc.lat == null || loc.lon == null) return;
    pts.push([loc.lat, loc.lon]);
    const html = `<span style="display:grid;place-items:center;width:20px;height:20px;border-radius:50%;background:var(--s1);box-shadow:0 0 0 1px var(--line-strong)">${camShape(c, 14)}</span>`;
    S.markers[c.id] = L.marker([loc.lat, loc.lon], { icon: L.divIcon({ className: "map-marker", html, iconSize: [20, 20], iconAnchor: [10, 10] }), title: c.name, keyboard: true })
      .addTo(S.map).bindPopup(`<b>${esc(c.name)}</b><br>${esc([loc.road, loc.km != null ? `${loc.km}${NB}km` : "", loc.direction].filter(Boolean).join(", "))}<br>${esc(camStatusText(c))}`);
  });
  if (fit && pts.length) S.map.fitBounds(pts, { padding: [40, 40], maxZoom: 11 });
}

/* ======================================================================= TRAUKSMES */
const AL = { seg: "active", prio: "", sel: null };
async function viewAlerts(el, arg, q, soft) {
  if (!soft) {
    el.innerHTML = `<div class="view__head"><h1>${esc(t("nav_alerts"))}</h1>
        <div class="seg" role="radiogroup" aria-label="${esc(t("filter"))}" id="alSeg"></div>
        <div class="field toolbar"><label for="alPrio">${esc(t("priority"))}</label><select id="alPrio"><option value="">${esc(t("all"))}</option>${[1, 2, 3, 4].map((p) => `<option value="${p}">P${p}</option>`).join("")}</select></div></div>
      <div class="tbl-wrap view--alerts-table"><table class="tbl" aria-describedby="alHint"><thead><tr><th>${esc(t("st_short"))}</th><th>${esc(t("event"))}</th><th class="phone-hide">${esc(t("camera"))}</th><th class="phone-hide">${esc(t("time"))}</th><th>${esc(t("age"))}</th><th><span class="sr-only">${esc(t("actions"))}</span></th></tr></thead><tbody id="alBody"></tbody></table></div>
      <p class="hint" id="alHint">${esc(t("al_hint"))}</p>
      <section class="panel" id="alDetail" hidden aria-live="polite"></section>`;
    $("#alPrio").value = AL.prio;
    $("#alPrio").onchange = () => { AL.prio = $("#alPrio").value; renderAlertRows(); };
  }
  try { S.alertsRecent = await api("/api/alerts?limit=200"); } catch (e) { if (e.status === 401) return; throw e; }
  renderAlertRows();
  VIEW_KEYS.alerts = alertsKey;
}
function alertList() {
  let rows;
  if (AL.seg === "active") rows = activeAlertsWithSynthetic();
  else if (AL.seg === "acked") rows = S.alertsRecent.filter((a) => a.acknowledged_at);
  else rows = [...activeAlertsWithSynthetic().filter((a) => a.synthetic), ...S.alertsRecent];
  if (AL.prio) rows = rows.filter((a) => prioOf(a) === +AL.prio);
  return AL.seg === "active" ? rows.sort((a, b) => prioOf(a) - prioOf(b) || a.ts - b.ts) : rows.sort((a, b) => b.ts - a.ts);
}
function renderAlertRows() {
  const seg = $("#alSeg");
  if (!seg) return;
  seg.innerHTML = segHTML([["active", `${t("al_active_seg")} ${activeAlertsWithSynthetic().length}`], ["acked", t("al_acked_seg")], ["all", t("all")]], AL.seg, "data-alseg");
  $$("[data-alseg]", seg).forEach((b) => b.onclick = () => { AL.seg = b.dataset.alseg; AL.sel = null; renderAlertRows(); });
  const rows = alertList();
  $("#alBody").innerHTML = rows.map((a) => {
    const p = prioOf(a), acked = !!a.acknowledged_at;
    const cls = !acked && p === 1 ? "row--crit" : !acked && p === 2 ? "row--high" : "";
    return `<tr class="is-link ${cls}" data-aid="${esc(a.id)}" aria-selected="${String(AL.sel) === String(a.id)}" tabindex="-1">
      <td class="st-cell"><span class="prio">${alertShape(a)}P${p}</span></td>
      <td class="wrap"><b>${esc(vt(a.type))}</b>${alertText(a) ? `<br><span class="small muted">${esc(alertText(a))}</span>` : ""}</td>
      <td class="phone-hide">${esc(a.camera_id ? camName(a.camera_id) : t("system"))}</td>
      <td class="num phone-hide">${esc(fmtWhen(a.ts))}</td><td class="num">${esc(fmtAge(a.ts))}</td>
      <td class="td-actions">${acked ? `<span class="chip chip--handled">${esc(t("al_acked"))}</span>` : `<button type="button" class="btn btn--sm" data-al-ack="${esc(a.id)}">${esc(t("ack"))}</button>`}</td></tr>`;
  }).join("") || `<tr><td colspan="6" class="empty">${esc(AL.seg === "active" ? t("no_active_alerts") : t("no_alerts"))}</td></tr>`;
  $$("#alBody tr[data-aid]").forEach((tr) => tr.onclick = (e) => { if (e.target.closest("button")) return; selectAlert(tr.dataset.aid); });
  $$("#alBody [data-al-ack]").forEach((b) => b.onclick = async () => {
    const a = alertList().find((x) => String(x.id) === b.dataset.alAck);
    if (!a) return;
    if (prioOf(a) === 1) { selectAlert(a.id, true); return; }
    b.disabled = true;
    if (await ackWithUI(a)) renderAlertRows(); else b.disabled = false;
  });
  if (AL.sel != null) renderAlertDetail();
}
function selectAlert(id, focusComment) {
  AL.sel = id;
  $$("#alBody tr[data-aid]").forEach((tr) => tr.setAttribute("aria-selected", String(tr.dataset.aid === String(id))));
  renderAlertDetail(focusComment);
}
function renderAlertDetail(focusComment) {
  const box = $("#alDetail");
  const a = [...activeAlertsWithSynthetic(), ...S.alertsRecent].find((x) => String(x.id) === String(AL.sel));
  if (!box || !a) { if (box) box.hidden = true; return; }
  const p = prioOf(a), acked = !!a.acknowledged_at, d = a.data || {};
  box.hidden = false;
  box.innerHTML = `<div class="panel__head"><h2>${alertShape(a, 16)} P${p} ${esc(vt(a.type))}</h2></div>
    <div class="alert-detail"><div>${a.snapshot ? `<img src="/api/alerts/${encodeURIComponent(a.id)}/snapshot" alt="${esc(tf("al_snap_alt", { x: vt(a.type) }))}" loading="lazy">` : `<p class="muted">${esc(t("al_no_snap"))}</p>`}</div>
    <div><dl class="dl">
      <dt>${esc(t("al_first"))}</dt><dd class="num">${esc(fmtTime(a.ts))}</dd>
      <dt>${esc(t("camera"))}</dt><dd>${esc(a.camera_id ? camName(a.camera_id) : t("system"))}</dd>
      ${alertText(a) ? `<dt>${esc(t("description"))}</dt><dd>${esc(alertText(a))}</dd>` : ""}
      ${d.plate ? `<dt>${esc(t("plate_word"))}</dt><dd>${plateHTML(d.plate, null, "m")}</dd>` : ""}
      ${d.registry ? `<dt>${esc(t("registry"))}</dt><dd>${esc(d.registry)} ${isMock() ? `<span class="chip chip--test">${esc(t("test_data"))}</span>` : ""}</dd>` : ""}
      ${d.seen ? `<dt>${esc(t("al_seen"))}</dt><dd>${esc(d.seen)}</dd>` : ""}
      <dt>${esc(t("status"))}</dt><dd>${acked ? esc(tf("al_acked_by", { u: a.acknowledged_by || "", t: fmtWhen(a.acknowledged_at) })) : esc(t("al_active_one"))}</dd>
    </dl>
    ${acked ? "" : `<form class="ack-inline" id="ackForm" novalidate><label class="sr-only" for="ackC">${esc(t("ack_comment"))}</label>
      <input id="ackC" placeholder="${esc(p === 1 ? t("ack_comment_req") : t("ack_comment_opt"))}" ${p === 1 ? 'required aria-required="true"' : ""}>
      <button type="submit" class="btn btn--primary">${esc(t("ack"))}<kbd>Ctrl+Enter</kbd></button></form>`}</div></div>`;
  const f = $("#ackForm");
  if (f) {
    const c = $("#ackC");
    c.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); f.requestSubmit(); } });
    f.onsubmit = async (e) => {
      e.preventDefault();
      if (p === 1 && !c.value.trim()) { c.setAttribute("aria-invalid", "true"); c.focus(); toast(t("ack_comment_needed"), "error"); return; }
      try { await ackAlert(a, c.value.trim()); toast(t("al_acked_toast")); renderAlertRows(); } catch (er) { toast(er.message, "error"); }
    };
    if (focusComment) c.focus();
  }
}
function alertsKey(e) {
  const rows = $$("#alBody tr[data-aid]");
  if (!rows.length) return;
  const i = rows.findIndex((r) => r.getAttribute("aria-selected") === "true");
  const k = e.key.toLowerCase();
  if (k === "j" || k === "k") {
    e.preventDefault();
    const n = rows[Math.max(0, Math.min(rows.length - 1, i + (k === "j" ? 1 : -1)))] || rows[0];
    selectAlert(n.dataset.aid); n.scrollIntoView({ block: "nearest" });
  } else if (k === "a" && i >= 0) {
    e.preventDefault();
    const a = alertList().find((x) => String(x.id) === rows[i].dataset.aid);
    if (a && !a.acknowledged_at) { if (prioOf(a) === 1) selectAlert(a.id, true); else ackWithUI(a).then((ok) => ok && renderAlertRows()); }
  } else if (k === "enter" && i >= 0) { e.preventDefault(); $("#alDetail")?.scrollIntoView({ block: "nearest" }); }
}

/* ======================================================================= KAMERAS */
const CAMV = { seg: "all", q: "" };
/* Kameru iestatīšanu veic moduļi: avots — SourcesUI (sources.js), kalibrācija, zonas, joslas un noteikumi —
   CalibStudio (calib.js), "kamera darbā dažās minūtēs" — QuickSetupUI (quicksetup.js). */
const calibReady = () => !!(window.CalibStudio && hasPrefix("/api/calib/"));
/* ātrās iestatīšanas statusu drīkst skatīt vecākais operators un auditors (tikai lasīšanai), mainīt — administrators */
const qsReady = () => !!(window.QuickSetupUI && hasPrefix("/api/autosetup/")) && roleLvl() >= 2;
function openQuickSetup(cid) {
  if (qsReady()) QuickSetupUI.open(cid || undefined);
  else toast(t(roleLvl() < 2 ? "err_forbidden" : "module_unavailable"), "error");
}
function openCalib(cid) {
  if (calibReady()) CalibStudio.open(cid);
  else toast(t("module_unavailable"), "error");
}
function openAddCamera() {
  if (window.SourcesUI && hasPrefix("/api/sources/")) {
    const known = new Set(S.cams.map((c) => c.id));
    // sources.js pats paziņo "saglabāts" un pārlādē kameras; šeit tikai nākamais solis jaunai kamerai
    SourcesUI.openWizard({ onSaved: (cid) => {
      if (!cid || known.has(cid)) return;
      if (qsReady() && roleLvl() >= 3) QuickSetupUI.open(cid);
      else if (calibReady()) toast(t("cam_added_calib"), { action: { label: t("calibrate"), run: () => openCalib(cid) } });
    } });
    return;
  }
  // bez avotu vedņa jaunu kameru var izveidot kalibrācijas studijas iestatījumos (ID, avots, vieta, noteikumi)
  openCalib(null);
}
async function loadCameras() {
  try { S.cams = await api("/api/cameras"); trackDowntime(S.cams); } catch (e) { if (e.status === 401) return; }
  updateSys();
  if (S.view === "cameras") renderCamTable();
  if (S.view === "overview") updateCamTiles();
}
async function viewCameras() {
  const out = $("#camsOut");
  out.innerHTML = `<div class="view__head"><h1>${esc(t("nav_cameras"))}</h1>
      <input type="search" id="camQ" aria-label="${esc(t("cam_search"))}" placeholder="${esc(t("cam_search"))}" value="${esc(CAMV.q)}" style="width:220px">
      <button type="button" class="btn" id="discoverBtn">${icon("search")}${esc(t("discover"))}</button>
      ${qsReady() ? `<button type="button" class="btn" id="qsBtn">${icon("levels")}${esc(t("cam_qs"))}</button>` : ""}
      <button type="button" class="btn btn--primary" id="addCamBtn">${icon("plus")}${esc(t("add_camera"))}</button></div>
    <div class="toolbar"><div class="seg" role="radiogroup" aria-label="${esc(t("filter"))}" id="camSeg"></div></div>
    <p class="hint">${esc(t("cams_hint"))}</p>
    <div id="discoverOut"></div>
    <div class="tbl-wrap"><table class="tbl"><thead><tr><th>${esc(t("st_short"))}</th><th>${esc(t("code"))}</th><th>${esc(t("cam_name_place"))}</th><th class="phone-hide">${esc(t("rules"))}</th><th class="phone-hide">${esc(t("calibration"))}</th><th class="num">FPS</th><th><span class="sr-only">${esc(t("actions"))}</span></th></tr></thead><tbody id="camBody"></tbody></table></div>`;
  $("#addCamBtn").onclick = openAddCamera;
  $("#discoverBtn").onclick = discover;
  if ($("#qsBtn")) $("#qsBtn").onclick = () => openQuickSetup();
  $("#camQ").oninput = () => { CAMV.q = $("#camQ").value.trim().toLowerCase(); renderCamTable(); };
  await loadCameras();
  renderCamTable();
}
function camRulesText(c) {
  const r = c.rules || {}, z = c.zone || {};
  const on = Object.entries(r).filter(([k, v]) => v && k !== "registry_checks").map(([k]) => k);
  if (!on.length) return t("cam_stats");
  const first = on.includes("speeding") ? `${t("rule_speed")} ${z.posted ?? ""}` : vt(on[0]);
  return on.length > 1 ? `${first}; +${on.length - 1}` : first;
}
function renderCamTable() {
  const body = $("#camBody");
  if (!body) return;
  const groups = { all: S.cams, problems: S.cams.filter((c) => ["nosignal", "degraded", "off"].includes(camState(c))), stats: S.cams.filter((c) => camState(c) === "stats") };
  $("#camSeg").innerHTML = segHTML([["all", `${t("all")} ${groups.all.length}`], ["problems", `${t("cam_problems")} ${groups.problems.length}`], ["stats", `${t("cam_stats")} ${groups.stats.length}`]], CAMV.seg, "data-camseg");
  $$("#camSeg [data-camseg]").forEach((b) => b.onclick = () => { CAMV.seg = b.dataset.camseg; renderCamTable(); });
  const rows = groups[CAMV.seg].filter((c) => !CAMV.q || `${c.id} ${c.name} ${(c.location || {}).road || ""}`.toLowerCase().includes(CAMV.q));
  const admin = roleLvl() >= 3;
  const qs = !!(window.QuickSetupUI && hasPrefix("/api/autosetup/"));
  body.innerHTML = rows.map((c) => {
    const loc = c.location || {};
    return `<tr data-cid="${esc(c.id)}"><td class="st-cell" title="${esc(camStatusText(c))}">${camShape(c)}</td>
      <td class="num">${esc(c.id)}</td>
      <td class="wrap"><div class="cam-row-name"><b>${esc(c.name)}</b>${qs ? `<span class="qs-mode" data-qsmode="${esc(c.id)}"></span>` : ""}<small>${esc([loc.road, loc.km != null ? `${loc.km}${NB}km` : "", loc.direction].filter(Boolean).join(", "))}; ${esc(camStatusText(c))}</small></div></td>
      <td class="phone-hide">${esc(camRulesText(c))}</td>
      <td class="phone-hide num">${c.calibrated ? `${fmtNum(c.calib_error_m, 2)}${NB}m` : `<span class="muted">${esc(t("no"))}</span>`}</td>
      <td class="num">${fmtNum(c.fps, 1)}</td>
      <td class="td-actions"><span class="btn-row" style="justify-content:flex-end;flex-wrap:nowrap">
        <button type="button" class="btn btn--sm phone-hide" data-calib="${esc(c.id)}">${icon("calib", "i--16")}${esc(t("calibrate"))}</button>
        <button type="button" class="btn btn--sm" data-restart="${esc(c.id)}">${icon("refresh", "i--16")}${esc(t("restart"))}</button>
        <button type="button" class="btn btn--sm btn--icon phone-hide" data-more="${esc(c.id)}" aria-haspopup="menu" aria-expanded="false" aria-label="${esc(tf("more_actions", { n: c.name }))}">${icon("more", "i--16")}</button></span></td></tr>`;
  }).join("") || `<tr><td colspan="7" class="empty">${esc(S.cams.length ? t("no_match") : t("cams_hint"))}</td></tr>`;
  $$("[data-calib]", body).forEach((b) => b.onclick = () => openCalib(b.dataset.calib));
  $$("[data-restart]", body).forEach((b) => b.onclick = async () => {
    b.disabled = true;
    try { await api(`/api/cameras/${encodeURIComponent(b.dataset.restart)}/restart`, { method: "POST" }); toast(tf("cam_restarted", { n: camName(b.dataset.restart) })); setTimeout(loadCameras, 1500); }
    catch (e) { toast(e.message, "error"); b.disabled = false; }
  });
  $$("[data-more]", body).forEach((b) => b.onclick = () => {
    const cid = b.dataset.more;
    const wiz = window.SourcesUI && hasPrefix("/api/sources/");
    openPop(b, `<div class="pop__sec" style="padding:4px 0" role="none">
      ${qsReady() ? `<button type="button" class="menu-item" role="menuitem" data-m="qs">${icon("levels")}${esc(t("cam_qs"))}</button>` : ""}
      ${wiz ? `<button type="button" class="menu-item" role="menuitem" data-m="src">${icon("camera")}${esc(t("cam_source"))}</button>` : ""}
      <button type="button" class="menu-item" role="menuitem" data-m="edit">${icon("calib")}${esc(t("edit"))}</button>
      ${admin ? `<button type="button" class="menu-item menu-item--danger" role="menuitem" data-m="del">${icon("x")}${esc(t("cam_delete"))}</button>` : ""}</div>`,
    { role: "menu", label: camName(cid), onOpen(el) {
      el.querySelector('[data-m="edit"]').onclick = () => { closePop(); openCalib(cid); };
      const qb = el.querySelector('[data-m="qs"]');
      if (qb) qb.onclick = () => { closePop(true); openQuickSetup(cid); };
      const s = el.querySelector('[data-m="src"]');
      if (s) s.onclick = async () => { closePop(); const cam = await api(`/api/cameras/${encodeURIComponent(cid)}/config`).catch(() => null); SourcesUI.openWizard({ cid, cam, onSaved: () => loadCameras() }); };
      const d = el.querySelector('[data-m="del"]');
      if (d) d.onclick = () => { closePop(); deleteCamera(cid); };
    } });
  });
  // režīma čipi (monitorings / sodi / bloķēts / mācās) rindās <span data-qsmode>
  if (qs) QuickSetupUI.decorate(body);
}
async function deleteCamera(cid) {
  let open = [];
  try { open = await api(`/api/violations?status=review&camera=${encodeURIComponent(cid)}&limit=500`); } catch { /* */ }
  if (open.length) {
    const go = await Dialogs.confirmDialog({ title: t("cam_cant_delete"), body: tf("cam_has_cases", { n: open.length >= 500 ? "500+" : open.length }), confirmLabel: t("view_cases"), cancelLabel: t("close") });
    if (go) { S.casesFilter = { ...S.casesFilter, seg: "review", camera: cid }; location.hash = `#cases?camera=${encodeURIComponent(cid)}`; }
    return;
  }
  const ok = await Dialogs.confirmDialog({
    title: t("cam_delete"), danger: true, confirmLabel: t("cam_delete"),
    bodyHTML: `<p>${esc(tf("cam_delete_body", { n: camName(cid) }))}</p>`,
    requireText: cid, requireLabel: tf("cam_type_code", { c: cid }),
  });
  if (!ok) return;
  try { await api(`/api/cameras/${encodeURIComponent(cid)}`, { method: "DELETE" }); toast(tf("cam_deleted", { n: cid })); loadCameras(); } catch (e) { toast(e.message, "error"); }
}
async function discover() {
  const out = $("#discoverOut");
  out.innerHTML = `<p class="loading-text" aria-busy="true">${esc(t("discovering"))}</p>`;
  try {
    const r = await api("/api/discover");
    out.innerHTML = r.length ? `<div class="tbl-wrap"><table class="tbl"><caption class="sr-only">${esc(t("discover"))}</caption><thead><tr><th>IP</th><th>ONVIF</th></tr></thead><tbody>${r.map((x) => `<tr><td class="num">${esc(x.ip)}</td><td class="small">${esc(x.xaddrs)}</td></tr>`).join("")}</tbody></table></div>`
      : `<p class="muted">${esc(t("discover_none"))}</p>`;
  } catch (e) { out.innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}

/* ======================================================================= APMĀCĪBA, METROLOĢIJA */
function viewTraining() {
  const root = $("#trainingRoot");
  if (window.TrainingUI && has("/api/training/stats")) {
    TrainingUI.mount(root);
    S.leave = () => { try { TrainingUI.unmount && TrainingUI.unmount(); } catch { /* */ } };
  } else moduleMissing(root, "nav_training");
}
function viewMetrology() {
  const root = $("#metrologyRoot");
  if (window.MetrologyUI && hasPrefix("/api/metrology/")) MetrologyUI.mount(root);
  else moduleMissing(root, "nav_metrology");
}

/* ======================================================================= STATISTIKA */
const ST = { hours: "24", mode: {} };
function chartPanel(id, titleKey) {
  const m = ST.mode[id] || "chart";
  return `<section class="panel" aria-labelledby="${id}H"><div class="panel__head"><h2 class="h3" id="${id}H" style="font:var(--t-h3)">${esc(t(titleKey))}</h2>
    <div class="seg seg--sm" role="radiogroup" aria-label="${esc(t("display"))}">${segHTML([["chart", t("chart")], ["table", t("table")]], m, `data-cm="${id}" data-cmv`)}</div></div>
    <div class="chart-box" id="${id}Box"${m === "table" ? " hidden" : ""}><canvas id="${id}" role="img"></canvas></div><div class="chart-tbl" id="${id}Tbl"${m === "table" ? "" : " hidden"}></div></section>`;
}
async function viewStats() {
  const out = $("#statsOut");
  out.innerHTML = `<div class="view__head"><h1>${esc(t("nav_stats"))}</h1>
      <div class="field toolbar"><label for="sHours">${esc(t("period"))}</label><select id="sHours">${[["1", "1 h"], ["24", "24 h"], ["168", "7 d"], ["720", "30 d"]].map(([v, l]) => `<option value="${v}"${v === ST.hours ? " selected" : ""}>${l}</option>`).join("")}</select></div></div>
    <div class="kpis" id="skpis" aria-busy="true"></div>
    <div class="charts">${chartPanel("chVolume", "ch_volume")}${chartPanel("chSpeed", "ch_speed")}${chartPanel("chTypes", "ch_types")}${chartPanel("chClasses", "ch_classes")}</div>`;
  $("#sHours").onchange = () => { ST.hours = $("#sHours").value; loadStats(); };
  out.addEventListener("click", (e) => {
    const b = e.target.closest("[data-cmv]");
    if (!b) return;
    const id = b.dataset.cm;
    ST.mode[id] = b.dataset.cmv;
    b.parentElement.querySelectorAll("button").forEach((x) => x.setAttribute("aria-checked", String(x === b)));
    $(`#${id}Box`).hidden = ST.mode[id] === "table";
    $(`#${id}Tbl`).hidden = ST.mode[id] !== "table";
  });
  S.leave = () => { Object.values(S.charts).forEach((c) => { try { ChartsTheme.unregister(c); c.destroy(); } catch { /* */ } }); S.charts = {}; };
  await loadStats();
}
function mkChart(id, cfg, recolor, summary, tableHTML) {
  if (S.charts[id]) { try { ChartsTheme.unregister(S.charts[id]); S.charts[id].destroy(); } catch { /* */ } }
  const cv = $(`#${id}`);
  if (!cv) return;
  cv.setAttribute("aria-label", summary);
  $(`#${id}Tbl`).innerHTML = tableHTML;
  if (!window.Chart) { $(`#${id}Box`).hidden = true; $(`#${id}Tbl`).hidden = false; return; }
  ChartsTheme.apply();
  const c = ChartsTheme.colors();
  recolor(cfg, c);
  S.charts[id] = ChartsTheme.register(new Chart(cv, cfg), (ch, cc) => recolor(ch.config, cc));
}
const tblHTML = (cap, heads, rows) => `<table class="tbl"><caption>${esc(cap)}</caption><thead><tr>${heads.map((h, i) => `<th${i ? ' class="num"' : ""}>${esc(h)}</th>`).join("")}</tr></thead><tbody>${rows.map((r) => `<tr>${r.map((x, i) => `<td${i ? ' class="num"' : ""}>${esc(x)}</td>`).join("")}</tr>`).join("") || `<tr><td colspan="${heads.length}" class="empty">${esc(t("no_data"))}</td></tr>`}</tbody></table>`;
async function loadStats() {
  const h = ST.hours;
  const [s, tr] = await Promise.all([api(`/api/stats/summary?hours=${h}`), api(`/api/stats/traffic?hours=${h}`)]);
  if (S.view !== "stats") return;
  const nViol = s.by_type.reduce((a, b) => a + b.n, 0), eur = s.by_type.reduce((a, b) => a + (b.eur || 0), 0);
  $("#skpis").removeAttribute("aria-busy");
  $("#skpis").innerHTML = [
    { label: t("k_vehicles_l"), value: fmtNum(s.vehicles) }, { label: t("k_violations_l"), value: fmtNum(nViol) }, { label: t("k_fines_l"), value: `${fmtNum(Math.round(eur))}${NB}€` },
    { label: t("k_avg_l"), value: s.avg_speed != null ? `${fmtNum(s.avg_speed, 1)}${NB}km/h` : "—" }, { label: t("k_v85_l"), value: s.v85 != null ? `${fmtNum(s.v85)}${NB}km/h` : "—" },
    { label: t("k_compliance_l"), value: s.compliance != null ? `${fmtNum(s.compliance, 1)}${NB}%` : "—" },
  ].map(kpiHTML).join("");
  const lbl = tr.map((b) => new Date(b.bucket * 1000).toLocaleString(LOC(), { timeZone: TZ, hour: "2-digit", minute: "2-digit", hourCycle: "h23", ...(+h > 24 ? { day: "2-digit", month: "2-digit" } : {}) }));
  const maxI = tr.reduce((m, b, i) => (b.count > (tr[m] || {}).count ? i : m), 0);
  mkChart("chVolume", { type: "bar", data: { labels: lbl, datasets: [
    { label: t("k_vehicles_l"), data: tr.map((b) => b.count), yAxisID: "y", order: 2, pointStyle: "rect" },
    { label: t("k_avg_l"), data: tr.map((b) => b.avg_speed), type: "line", yAxisID: "y1", order: 1, pointStyle: "triangle", pointRadius: 4, borderWidth: 2, tension: 0 }] },
    options: { scales: { y: { beginAtZero: true }, y1: { position: "right", beginAtZero: true, grid: { drawOnChartArea: false } } } } },
  (cfg, c) => { const d = cfg.data.datasets; d[0].backgroundColor = c.v1; d[0].borderColor = c.v1; d[1].borderColor = c.v2; d[1].backgroundColor = c.v2; },
  tr.length ? tf("sum_volume", { n: fmtNum(tr.reduce((a, b) => a + b.count, 0)), max: fmtNum((tr[maxI] || {}).count), at: lbl[maxI] || "" }) : t("no_data"),
  tblHTML(t("ch_volume"), [t("time"), t("k_vehicles_l"), t("k_avg_l")], tr.map((b, i) => [lbl[i], fmtNum(b.count), b.avg_speed != null ? fmtNum(b.avg_speed, 1) : "—"])));
  const hist = s.speed_hist || [];
  mkChart("chSpeed", { type: "bar", data: { labels: hist.map(([k]) => `${k}–${+k + 5}`), datasets: [
    { label: t("below_v85"), data: hist.map(([k, n]) => (s.v85 && +k + 5 >= s.v85 ? null : n)), stack: "s", pointStyle: "rect" },
    { label: t("above_v85"), data: hist.map(([k, n]) => (s.v85 && +k + 5 >= s.v85 ? n : null)), stack: "s", pointStyle: "triangle" }] },
    options: { scales: { x: { stacked: true }, y: { stacked: true, beginAtZero: true } } } },
  (cfg, c) => { const d = cfg.data.datasets; d[0].backgroundColor = c.v1; d[1].backgroundColor = c.v2; },
  hist.length ? tf("sum_speed", { v85: s.v85 ?? "—" }) : t("no_data"),
  tblHTML(t("ch_speed"), ["km/h", t("k_vehicles_l")], hist.map(([k, n]) => [`${k}–${+k + 5}`, fmtNum(n)])));
  mkChart("chTypes", { type: "bar", data: { labels: s.by_type.map((x) => vt(x.type)), datasets: [{ label: t("k_violations_l"), data: s.by_type.map((x) => x.n), pointStyle: "rect" }] },
    options: { indexAxis: "y", plugins: { legend: { display: false } }, scales: { x: { beginAtZero: true } } } },
  (cfg, c) => { cfg.data.datasets[0].backgroundColor = c.v2; },
  s.by_type.length ? tf("sum_types", { n: fmtNum(nViol) }) : t("no_data"),
  tblHTML(t("ch_types"), [t("type"), t("k_violations_l"), "EUR"], s.by_type.map((x) => [vt(x.type), fmtNum(x.n), fmtNum(x.eur || 0)])));
  const cls = Object.entries(s.classes || {}).sort((a, b) => b[1] - a[1]);
  mkChart("chClasses", { type: "bar", data: { labels: cls.map(([k]) => t("vc_" + k) === "vc_" + k ? k : t("vc_" + k)), datasets: [{ label: t("k_vehicles_l"), data: cls.map(([, n]) => n), pointStyle: "rect" }] },
    options: { indexAxis: "y", plugins: { legend: { display: false } }, scales: { x: { beginAtZero: true } } } },
  (cfg, c) => { cfg.data.datasets[0].backgroundColor = c.v1; },
  cls.length ? tf("sum_classes", { n: fmtNum(cls.reduce((a, b) => a + b[1], 0)) }) : t("no_data"),
  tblHTML(t("ch_classes"), [t("vclass"), t("k_vehicles_l")], cls.map(([k, n]) => [t("vc_" + k) === "vc_" + k ? k : t("vc_" + k), fmtNum(n)])));
  const fl = $("#vaFleet");
  if (window.RADAR_ATTR && S.me && S.me.role !== "operator" && has("/api/attributes/fleet")) { fl.hidden = false; RADAR_ATTR.mountFleet(fl, "", h); }
  else fl.hidden = true;
}

/* ======================================================================= NORMATĪVI */
const CAT_KEY = { light_rural: "cat_light_rural", light_urban: "cat_light_urban", heavy_rural: "cat_heavy_rural", heavy_urban: "cat_heavy_urban" };
const verCell = (ok) => (ok === false ? `<span class="prio" style="font:var(--t-ui)">${shape("dia", "caut")}${esc(t("not_verified"))}</span>` : `<span class="prio" style="font:var(--t-ui)">${shape("circ", "ok", { filled: false })}${esc(t("verified"))}</span>`);
const range = (a, b) => (a === b ? fmtNum(a) : `${fmtNum(a)}–${fmtNum(b)}`);
async function viewLegal(el) {
  el.innerHTML = `<div class="view__head"><h1>${esc(t("nav_legal"))}</h1></div><div class="skeleton" style="height:240px" aria-busy="true"></div>`;
  const L = await api("/api/legal");
  if (S.view !== "legal") return;
  const sl = L.speed_limits || {}, me = L.measurement_error || {}, ol = L.owner_liability || {}, mw = sl.motorway;
  const four = S.sys && S.sys.review ? S.sys.review.four_eyes_above_eur : null;
  const isMwWinter = (x) => mw && (x.from === mw.winter_from || /automaģistr|motorway/i.test(x.name || ""));
  const fineTbl = (rows) => {
    // ja visām rindām statuss vienāds, to rāda vienreiz zem tabulas (rindas paliek zemas)
    const same = rows.length && rows.every((r) => r.verified === rows[0].verified);
    return `<div class="tbl-wrap"><table class="tbl tbl--fit"><thead><tr><th>${esc(t("excess_kmh"))}</th><th class="num">${esc(t("fine_eur"))}</th><th class="num">${esc(t("points"))}*</th><th>${esc(t("ban"))}*</th>${same ? "" : `<th>${esc(t("status"))}</th>`}</tr></thead><tbody>
    ${rows.map((r) => `<tr><td class="num" style="text-align:start">${fmtNum(r.band[0])}–${r.band[1] >= 999 ? "" : fmtNum(r.band[1])}</td><td class="num">${range(r.fine[0], r.fine[1])}${r.warning_possible ? `<br><span class="small muted">${esc(t("or_warning"))}</span>` : ""}</td>
      <td class="num">${r.points || "—"}</td><td style="white-space:nowrap">${r.ban_months ? `${range(r.ban_months[0], r.ban_months[r.ban_months.length - 1])}${NB}${esc(t("months"))}` : "—"}</td>${same ? "" : `<td class="wrap">${verCell(r.verified)}</td>`}</tr>`).join("")}</tbody></table></div>${same ? `<p class="hint" style="margin-top:8px">${verCell(rows[0].verified)}</p>` : ""}`;
  };
  const srcs = (L.meta && L.meta.sources) || {};
  let extra = "";
  if (has("/api/legal/sources")) {
    try {
      const xs = await api("/api/legal/sources");
      const list = Array.isArray(xs) ? xs : Object.entries(xs.sources || xs).map(([k, v]) => ({ id: k, ...(typeof v === "object" ? v : { title: v }) }));
      extra = list.map((x) => `<li>${x.url ? `<a href="${esc(x.url)}" target="_blank" rel="noopener noreferrer">${esc(x.title || x.id)}</a>` : esc(x.title || x.id)}${x.checked ? ` <span class="small muted">${esc(x.checked)}</span>` : ""}</li>`).join("");
    } catch { /* nav obligāts */ }
  }
  el.innerHTML = `<div class="view__head"><h1>${esc(t("nav_legal"))}</h1><span class="muted">${esc(tf("legal_rev_src", { r: (L.meta || {}).revision || "" }))}</span></div>
    <div class="legal-grid">
      <section class="panel"><h2 class="panel__title" style="font:var(--t-h3)">${esc(t("legal_base"))}</h2>
        <dl class="facts">
          <dt>${esc(t("meas_err_below"))}</dt><dd class="num">${fmtNum(me.below_100_kmh)}${NB}km/h</dd>
          <dt>${esc(t("meas_err_above"))}</dt><dd class="num">${fmtNum(me.above_100_pct)}${NB}%</dd>
          <dt>${esc(t("uncertainty"))}</dt><dd class="num">${fmtNum(me.sigma_k || 2)}σ</dd>
          <dt>${esc(t("enforce_from"))}</dt><dd class="num">+${fmtNum(L.enforcement_min_excess_kmh)}${NB}km/h</dd>
          ${four != null ? `<dt>${esc(t("four_eyes"))}</dt><dd class="num">${esc(tf("from_eur", { n: fmtNum(four) }))}</dd>` : ""}
          <dt>${esc(t("liability"))}</dt><dd>${esc(t("liability_owner"))}${ol.legal_ref ? ` (${esc(ol.legal_ref)})` : ""}</dd>
          <dt>${esc(t("status"))}</dt><dd>${verCell(me.verified)}</dd>
        </dl>${me.note ? `<p class="hint" style="margin-top:12px">${esc(me.note)}</p>` : ""}</section>
      <section class="panel"><h2 class="panel__title" style="font:var(--t-h3)">${esc(t("speed_limits"))}</h2>
        <div class="tbl-wrap"><table class="tbl"><thead><tr><th>${esc(t("zone_col"))}</th><th class="num">${esc(t("light_veh"))}</th><th class="num">${esc(t("heavy_veh"))}</th></tr></thead><tbody>
          <tr><td>${esc(t("z_residential"))}</td><td class="num">${fmtNum(sl.residential_zone)}</td><td class="num">${fmtNum(sl.residential_zone)}</td></tr>
          <tr><td>${esc(t("z_urban"))}</td><td class="num">${fmtNum(sl.urban)}</td><td class="num">${fmtNum(sl.urban)}</td></tr>
          ${sl.rural_paved ? `<tr><td>${esc(t("z_rural_paved"))}</td><td class="num">${fmtNum(sl.rural_paved.light)}</td><td class="num">${fmtNum(sl.rural_paved.heavy)}</td></tr>` : ""}
          ${sl.rural_gravel ? `<tr><td>${esc(t("z_rural_gravel"))}</td><td class="num">${fmtNum(sl.rural_gravel.light)}</td><td class="num">${fmtNum(sl.rural_gravel.heavy)}</td></tr>` : ""}
          ${mw ? `<tr><td>${esc(t("z_motorway"))}</td><td class="num">${fmtNum(mw.car ?? mw.light)}</td><td class="num">${fmtNum(mw.heavy)}</td></tr>` : ""}
          ${(sl.seasonal || []).map((x) => `<tr><td>${esc(x.name)} (${esc(x.from)}–${esc(x.to)})</td><td class="num">${fmtNum(x.value)}</td><td class="num">${fmtNum(isMwWinter(x) ? mw.heavy : (x.value_heavy ?? x.value))}</td></tr>`).join("")}
        </tbody></table></div><p class="hint" style="margin-top:8px">${verCell(sl.verified)}</p></section>
      ${Object.entries(L.speeding_fines || {}).map(([k, rows]) => `<section class="panel"><h2 class="panel__title" style="font:var(--t-h3)">${esc(t("fines_table"))}: ${esc(CAT_KEY[k] ? t(CAT_KEY[k]) : k)}</h2>${fineTbl(rows)}</section>`).join("")}
      <section class="panel"><h2 class="panel__title" style="font:var(--t-h3)">${esc(t("other_fines"))}</h2>
        <div class="tbl-wrap"><table class="tbl"><thead><tr><th>${esc(t("violation"))}</th><th class="num">${esc(t("fine_eur"))}</th><th class="num">${esc(t("points"))}</th><th>${esc(t("status"))}</th></tr></thead><tbody>
        ${Object.values(L.other_fines || {}).map((r) => `<tr><td class="wrap">${esc(r.title)}</td><td class="num">${range(r.fine[0], r.fine[1])}</td><td class="num">${r.points || "—"}</td><td class="wrap">${verCell(r.verified)}</td></tr>`).join("")}</tbody></table></div>
        <p class="hint" style="margin-top:8px">${esc(t("legal_footnote"))}</p></section>
      <section class="panel"><h2 class="panel__title" style="font:var(--t-h3)">${esc(t("legal_sources"))}</h2>
        <ul class="checklist">${Object.entries(srcs).map(([k, v]) => `<li><b class="num">${esc(k)}</b> ${v.url ? `<a href="${esc(v.url)}" target="_blank" rel="noopener noreferrer">${esc(v.title || k)}</a>` : esc(v.title || k)}</li>`).join("")}${extra}</ul>
        ${(L.meta || {}).primary_access ? `<p class="hint" style="margin-top:8px">${esc(L.meta.primary_access)}</p>` : ""}</section>
    </div>`;
}

/* ======================================================================= AUDITS */
const AU = { limit: 300, user: "", action: "", q: "", sel: null, rows: [] };
async function verifyChain() {
  const line = $("#chainLine");
  if (line) line.innerHTML = `<span>${esc(t("chain_checking"))}</span><div class="progress" style="flex:1;min-width:120px" role="progressbar" aria-label="${esc(t("chain_checking"))}"><div style="width:100%"></div></div>`;
  try {
    const r = await api("/api/integrity/verify");
    S.integrity = { ...r, at: Date.now() };
  } catch (e) { if (line) line.innerHTML = `<span class="err">${esc(e.message)}</span>`; return; }
  updateSys();
  if (window.ShiftLane) ShiftLane.setAlerts(S.alertsRecent, activeAlertsWithSynthetic());
  renderChain();
}
function renderChain() {
  const line = $("#chainLine"), bad = $("#chainBad");
  if (!line) return;
  const r = S.integrity;
  if (!r) { line.innerHTML = `${shape("circ", "ink3", { filled: false })}<span>${esc(t("chain_unchecked"))}</span>`; if (bad) bad.innerHTML = ""; return; }
  line.innerHTML = r.ok ? `${shape("circ", "ok", { filled: false, size: 16 })}<span><b>${esc(t("chain_whole"))}</b>, ${esc(tf("chain_links", { n: fmtNum(r.checked) }))}; ${esc(tf("checked_at", { t: fmtHM(r.at / 1000) }))}</span>`
    : `${shape("oct", "crit", { size: 16 })}<span><b>${esc(t("chain_broken"))}</b>; ${esc(tf("checked_at", { t: fmtHM(r.at / 1000) }))}</span>`;
  if (bad) bad.innerHTML = r.ok ? "" : `<div class="tbl-wrap"><table class="tbl"><thead><tr><th>${esc(t("case_word"))}</th><th>${esc(t("problems"))}</th></tr></thead><tbody>${(r.bad || []).map((b) => `<tr class="row--crit"><td class="num">${esc(b.uid)}</td><td class="wrap">${esc((b.problems || []).join("; "))}</td></tr>`).join("")}</tbody></table></div>`;
}
async function viewAudit(el) {
  const sup = roleLvl() >= 2;
  el.innerHTML = `<div class="view__head"><h1>${esc(t("nav_audit"))}</h1>
      ${sup ? `<button type="button" class="btn btn--primary" id="verifyBtn">${icon("lock")}${esc(t("verify_chain"))}</button>` : ""}</div>
    <section class="panel"><h2 class="panel__title" style="font:var(--t-h3)">${esc(t("chain_title"))}</h2><p class="hint" style="margin-bottom:12px">${esc(t("chain_hint"))}</p>
      <div class="chain-line" id="chainLine" role="status"></div><div id="chainBad" style="margin-top:12px"></div></section>
    <div class="toolbar" id="auFilters">
      <div class="field"><label for="auUser">${esc(t("a_user"))}</label><select id="auUser"></select></div>
      <div class="field"><label for="auAct">${esc(t("a_action"))}</label><select id="auAct"></select></div>
      <div class="field"><label for="auQ">${esc(t("a_object"))}</label><input id="auQ" type="search" value="${esc(AU.q)}"></div>
    </div>
    <div class="audit-grid"><div><div class="tbl-wrap" style="max-height:60vh"><table class="tbl"><caption class="sr-only">${esc(t("audit_log"))}</caption><thead><tr><th>${esc(t("time"))}</th><th>${esc(t("a_user"))}</th><th>${esc(t("a_action"))}</th><th>${esc(t("a_object"))}</th><th class="phone-hide">IP</th></tr></thead><tbody id="auBody"></tbody></table></div>
      <div class="cases-foot" style="margin-top:8px"><span id="auCount"></span><button type="button" class="btn btn--sm" id="auMore">${esc(t("load_more"))}</button></div></div>
      <aside class="panel" id="auSide" aria-live="polite"><p class="muted">${esc(t("audit_pick"))}</p></aside></div>`;
  if (sup) $("#verifyBtn").onclick = verifyChain;
  renderChain();
  $("#auMore").onclick = () => { AU.limit += 200; loadAudit(); };
  $("#auQ").oninput = () => { AU.q = $("#auQ").value.trim().toLowerCase(); renderAudit(); };
  $("#auUser").onchange = () => { AU.user = $("#auUser").value; renderAudit(); };
  $("#auAct").onchange = () => { AU.action = $("#auAct").value; renderAudit(); };
  await loadAudit();
}
async function loadAudit() {
  try { AU.rows = await api(`/api/audit?limit=${AU.limit}`); }
  catch (e) { if (e.status === 401) return; $("#auBody").innerHTML = `<tr><td colspan="5" class="err">${esc(e.status === 403 ? t("err_forbidden") : e.message)}</td></tr>`; return; }
  const users = [...new Set(AU.rows.map((r) => r.username).filter(Boolean))].sort();
  const acts = [...new Set(AU.rows.map((r) => r.action).filter(Boolean))].sort();
  $("#auUser").innerHTML = `<option value="">${esc(t("all"))}</option>${users.map((u) => `<option${u === AU.user ? " selected" : ""}>${esc(u)}</option>`).join("")}`;
  $("#auAct").innerHTML = `<option value="">${esc(t("all"))}</option>${acts.map((a) => `<option value="${esc(a)}"${a === AU.action ? " selected" : ""}>${esc(actName(a))}</option>`).join("")}`;
  renderAudit();
}
const actName = (a) => { const k = `act_${a}`; const v = t(k); return v === k ? a : v; };
function renderAudit() {
  const rows = AU.rows.filter((r) => (!AU.user || r.username === AU.user) && (!AU.action || r.action === AU.action) && (!AU.q || `${r.target || ""} ${r.ip || ""}`.toLowerCase().includes(AU.q)));
  $("#auCount").textContent = tf("shown_n", { n: fmtNum(rows.length), m: fmtNum(AU.rows.length) });
  $("#auMore").hidden = AU.rows.length < AU.limit;
  $("#auBody").innerHTML = rows.map((r) => `<tr class="is-link" data-au="${r.id}" aria-selected="${AU.sel === r.id}"><td class="num" style="text-align:start">${esc(fmtWhen(r.ts))}</td><td>${esc(r.username)}</td><td>${esc(actName(r.action))}</td><td class="num" style="text-align:start;max-width:260px;overflow:hidden;text-overflow:ellipsis">${esc(r.target || "")}</td><td class="phone-hide num" style="text-align:start">${esc(r.ip || "")}</td></tr>`).join("")
    || `<tr><td colspan="5" class="empty">${esc(t("no_match"))}</td></tr>`;
  $$("#auBody tr[data-au]").forEach((tr) => tr.onclick = () => { AU.sel = +tr.dataset.au; $$("#auBody tr").forEach((x) => x.setAttribute("aria-selected", String(x === tr))); renderAuditSide(); });
}
function renderAuditSide() {
  const r = AU.rows.find((x) => x.id === AU.sel), box = $("#auSide");
  if (!r || !box) return;
  let det = r.details;
  if (typeof det === "string") { try { det = JSON.parse(det); } catch { /* teksts */ } }
  const detHTML = det && typeof det === "object"
    ? Object.entries(det).map(([k, v]) => `<dt>${esc(k)}</dt><dd>${/^[0-9a-f]{64}$/i.test(String(v)) ? hashHTML(String(v)) : esc(typeof v === "object" ? JSON.stringify(v) : v)}</dd>`).join("")
    : det ? `<dt>${esc(t("details"))}</dt><dd>${esc(det)}</dd>` : "";
  box.innerHTML = `<h2 class="panel__title" style="font:var(--t-h3)">${esc(actName(r.action))}</h2><dl class="dl">
    <dt>${esc(t("time"))}</dt><dd class="num">${esc(fmtTime(r.ts))}</dd><dt>${esc(t("a_user"))}</dt><dd>${esc(r.username)}</dd>
    <dt>${esc(t("a_object"))}</dt><dd>${/^[0-9a-f]{64}$/i.test(r.target || "") ? hashHTML(r.target) : esc(r.target || "—")}</dd><dt>IP</dt><dd class="num">${esc(r.ip || "—")}</dd>${detHTML}</dl>`;
}

/* ======================================================================= SIENA (?wall=1) */
function renderWall() {
  const el = $("#v-wall");
  $$("#main > section").forEach((s) => { s.hidden = s.id !== "v-wall"; });
  el.innerHTML = `<h1 class="sr-only">${esc(t("wall"))}</h1><div class="kpis" id="wallKpis"></div>
    <div class="wall__grid"><div class="camwall" id="wallCams"></div>
      <section class="panel panel--flush feed" aria-labelledby="wallFeedH"><div class="feed__head"><h2 id="wallFeedH">${esc(t("live_events"))}</h2></div>
        <div class="feed__pinned" id="feedPinned"></div><ol class="feed__list" id="feedList"></ol></section></div>`;
  document.title = `${t("wall")}, AI RADAR Latvija`;
  renderWallKpis(); updateWallCams(true); renderPinned();
  Feed.seed().then(() => Feed.render());
  let tm = null;
  const wake = () => { document.documentElement.classList.remove("hide-cursor"); clearTimeout(tm); tm = setTimeout(() => document.documentElement.classList.add("hide-cursor"), 3000); };
  document.addEventListener("mousemove", wake);
  wake();
}
function renderWallKpis() {
  const el = $("#wallKpis");
  if (!el) return;
  const d = ovKpiData().slice(0, 4).map((x) => ({ ...x, href: null }));
  el.innerHTML = d.map(kpiHTML).join("");
}
function updateWallCams(force) {
  const el = $("#wallCams");
  if (!el) return;
  if (force || el.dataset.sig !== camSig()) { el.innerHTML = S.cams.map((c) => camTileHTML(c, true)).join(""); el.dataset.sig = camSig(); return; }
  S.cams.forEach((c) => { const st = el.querySelector(`.cam[data-id="${CSS.escape(c.id)}"] [data-st]`); if (st) st.innerHTML = `${camShape(c, 16)}<span>${esc(camStatusText(c))}</span>`; });
}
function renderWallFeed() { renderPinned(); renderWallKpis(); }

/* ======================================================================= palaišana */
async function boot() {
  try { S.me = await api("/api/me"); } catch { if (!S.me) showLogin(); return; }
  store.set("airadar.session", "1");
  try { S.sys = await api("/api/system"); S.sysAt = Date.now(); S.clockSkew = S.sys.time ? S.sys.time * 1000 - Date.now() : 0; } catch (e) { if (e.status === 401) return; S.sys = {}; }
  await loadCaps();
  if (has("/api/me/prefs")) {
    try {
      const p = await api("/api/me/prefs");
      if (p.theme && !isWall()) { if (p.theme === "system") { delete document.documentElement.dataset.theme; store.set("airadar.theme", null); } else { document.documentElement.dataset.theme = p.theme; store.set("airadar.theme", p.theme); } }
      if (p.density) { document.documentElement.dataset.density = p.density; store.set("airadar.density", p.density); }
      if (p.shortcuts) store.set("airadar.keys", p.shortcuts);
    } catch { /* noklusējums */ }
  }
  $("#login").hidden = true;
  $("#app").hidden = false;
  applyLang();
  renderNav(); renderTop(); renderTestbar();
  if (window.ShiftLane) ShiftLane.init($("#lane"));
  await Promise.all([refreshCams(), refreshAlerts(), refreshCounts()]);
  if (window.ShiftLane) {
    if (has("/api/shift")) { try { ShiftLane.setShift(await api("/api/shift")); } catch { /* aprēķina lokāli */ } }
    refreshShiftCases();
  }
  startLive();
  if (isWall()) renderWall();
  else { S.firstRoute = true; S.view = null; route(true); }
}

window.RADAR = { api, toast, t, esc, S, loadCameras, tf, shape, plateHTML, caseShape, alertShape, camShape, fmtNum, fmtTime, openCalib, openAddCamera, openQuickSetup };
window.addEventListener("resize", () => { if (window.ShiftLane) debounce("laneR", () => ShiftLane.render(), 150); });
document.addEventListener("DOMContentLoaded", () => {
  applyLang();
  if (store.get("airadar.session") !== "1") { showLogin(); return; }
  boot().catch(() => showLogin());
});
