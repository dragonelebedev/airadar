/* AI RADAR Latvija — «Maiņas josla» (dizaina zīme): maiņas laika ass ar lietām (augšā), trauksmēm (apakšā),
   dīkstāvēm, «tagad» līniju, skaitītājiem un P1 trauksmes joslu. window.ShiftLane.
   Izmanto app.js globālos: S, t, tf, esc, shape, caseShape, alertShape, caseLabel, prioOf, vt, camName, fmtHM, fmtAge,
   alertText, ackWithUI, Sound, isWall, isPhone, reducedMotion, showTip, hideTip, AL, P_SHAPE, P_TONE, nowS, NB. */
(function () {
  "use strict";
  const L = { el: null, server: null, cases: [], recent: [], active: [], downs: [], counts: { review: 0 }, p1Seen: new Set(), flash: false,
    timers: {}, raf: 0, focusKey: null, built: false };
  const RIGA = new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/Riga", hourCycle: "h23", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit" });

  function rigaParts(ms) {
    const o = {};
    RIGA.formatToParts(new Date(ms)).forEach((x) => { o[x.type] = x.value; });
    return o;
  }
  function rigaToUtc(y, mo, d, h) {
    const guess = Date.UTC(y, mo - 1, d, h);
    const p = rigaParts(guess);
    const off = Date.UTC(+p.year, +p.month - 1, +p.day, +p.hour, +p.minute, +p.second) - guess;
    return guess - off;
  }
  function computeShift() {
    const now = Date.now(), p = rigaParts(now), h = +p.hour;
    let startMs, kind;
    if (h >= 8 && h < 20) { kind = "day"; startMs = rigaToUtc(+p.year, +p.month, +p.day, 8); }
    else if (h >= 20) { kind = "night"; startMs = rigaToUtc(+p.year, +p.month, +p.day, 20); }
    else { kind = "night"; startMs = rigaToUtc(+p.year, +p.month, +p.day, 20) - 86400000; }
    const endMs = startMs + 12 * 3600000;
    return { start: startMs / 1000, end: endMs / 1000, kind, name: t(kind === "day" ? "shift_day" : "shift_night"),
      interval: `${fmtHM(startMs / 1000)}–${fmtHM(endMs / 1000)}`, duty: S.me ? S.me.full_name || S.me.username : "" };
  }
  function shift() {
    const s = L.server;
    if (s && s.start && s.end) {
      const k = s.start > 1e12 ? 1000 : 1;
      const st = s.start / k, en = s.end / k;
      if (en > nowS()) return { start: st, end: en, kind: s.kind || "", name: s.name || t("shift_word"), interval: `${fmtHM(st)}–${fmtHM(en)}`, duty: s.duty || (S.me ? S.me.full_name || S.me.username : "") };
    }
    return computeShift();
  }

  function init(el) {
    L.el = el;
    L.built = false;
    build();
    clearInterval(L.timers.now); clearInterval(L.timers.p1);
    L.timers.now = setInterval(() => {
      const sh = shift();
      if (L.lastStart && Math.abs(sh.start - L.lastStart) > 1) { L.cases = []; if (typeof refreshShiftCases === "function") refreshShiftCases(); }
      render();
    }, 30000);
    L.timers.p1 = setInterval(() => { if (p1List().length && !isWall()) Sound.alarm(); }, 60000);
  }
  function stop() { clearInterval(L.timers.now); clearInterval(L.timers.p1); }

  function build() {
    if (!L.el) return;
    L.el.innerHTML = `<div class="lane__shift" id="laneShift"></div>
      <div class="lane__track" id="laneTrack"></div>
      <div class="lane__counts" id="laneCounts"></div><div id="laneP1" hidden></div>`;
    L.built = true;
    const tr = L.el.querySelector("#laneTrack");
    tr.addEventListener("keydown", onKey);
    tr.addEventListener("click", onClick);
    tr.addEventListener("mouseover", (e) => { const b = e.target.closest(".lane__mark"); if (b) tip(b); });
    tr.addEventListener("mouseout", (e) => { if (e.target.closest(".lane__mark")) hideTip(); });
    tr.addEventListener("focusin", (e) => { const b = e.target.closest(".lane__mark"); if (b) { L.focusKey = b.dataset.k; setRoving(b); tip(b); } });
    tr.addEventListener("focusout", () => hideTip());
    L.el.querySelector("#laneCounts").addEventListener("click", (e) => {
      const b = e.target.closest("[data-go]");
      if (b && !isWall()) location.hash = b.dataset.go;
    });
  }

  /* ---------- dati */
  function setShift(s) { L.server = s; schedule(); }
  function setCases(list) { L.cases = (list || []).slice(); schedule(); }
  function addCase(v) { if (!L.cases.some((x) => x.id === v.id)) L.cases.push(v); schedule(); }
  function setAlerts(recent, active) { L.recent = recent || []; L.active = active || []; checkP1(); schedule(); }
  function setDowns(d) { L.downs = d || []; schedule(); }
  function setCounts(c) { Object.assign(L.counts, c || {}); schedule(); }
  function schedule() { if (L.raf) return; L.raf = requestAnimationFrame(() => { L.raf = 0; render(); }); }

  const p1List = () => L.active.filter((a) => prioOf(a) === 1 && !a.acknowledged_at).sort((a, b) => a.ts - b.ts);
  function checkP1() {
    const fresh = p1List().filter((a) => !L.p1Seen.has(String(a.id)));
    if (!fresh.length) return;
    fresh.forEach((a) => L.p1Seen.add(String(a.id)));
    const a = fresh[fresh.length - 1];
    L.flash = !reducedMotion();
    if (!isWall()) Sound.alarm();
    const live = document.getElementById("liveP1");
    if (live) live.textContent = tf("p1_announce", { x: vt(a.type), c: a.camera_id ? camName(a.camera_id) : t("system"), t: fmtHM(a.ts) });
  }

  /* ---------- zīmēšana */
  function render() {
    if (!L.el || !S.me) return;
    if (!L.built) build();
    const sh = shift();
    L.lastStart = sh.start;
    const span = sh.end - sh.start, now = nowS();
    const pct = (ts) => Math.max(0, Math.min(100, ((ts - sh.start) / span) * 100));
    const wall = isWall();

    L.el.querySelector("#laneShift").innerHTML = `<b>${esc(sh.name)}</b><span>${esc(sh.interval)}</span><span class="lane__duty">${esc(tf("lane_duty", { u: sh.duty }))}</span>`;

    const track = L.el.querySelector("#laneTrack");
    const w = track.clientWidth || 800;
    const every = w / 12 < 34 ? 3 : w / 12 < 52 ? 2 : 1;
    let ticks = "";
    const firstH = Math.ceil(sh.start / 3600) * 3600;
    for (let ts = firstH, i = 0; ts < sh.end; ts += 3600, i++) {
      if (i % every) continue;
      ticks += `<div class="lane__tick" style="left:${pct(ts)}%"><span>${esc(fmtHM(ts).slice(0, 2))}</span></div>`;
    }
    const downs = L.downs.filter((d) => (d.to || now) > sh.start).map((d) => {
      const a = pct(Math.max(d.from, sh.start)), b = pct(d.to || now);
      return `<div class="lane__down" style="left:${a}%;width:${Math.max(0.3, b - a)}%" title="${esc(tf("lane_down", { c: camName(d.cid), t: fmtHM(d.from) }))}"></div>`;
    }).join("");
    const nx = pct(now);

    /* atzīmes: lietas augšā, P1–P3 trauksmes apakšā (P4 netiek rādītas) */
    const items = [];
    L.cases.forEach((v) => { if (v.ts >= sh.start && v.ts <= sh.end) items.push({ up: true, ts: v.ts, v, key: `v${v.id}`, sev: caseSev(v) }); });
    const seenA = new Set();
    [...L.active, ...L.recent].forEach((a) => {
      if (seenA.has(String(a.id))) return;
      seenA.add(String(a.id));
      const p = prioOf(a);
      if (p > 3 || a.ts < sh.start || a.ts > sh.end) return;
      items.push({ up: false, ts: a.ts, a, key: `a${a.id}`, sev: 5 - p + (a.acknowledged_at ? 0 : 1) });
    });
    // Fiksēti 36 px nodalījumi: klasteris (forma + skaitlis, ≤ 34 px) stāv nodalījuma centrā,
    // viena atzīme savā vietā, bet nodalījuma robežās, tāpēc atzīmes nekad nepārklājas.
    const GAP = 36;
    const bins = new Map();
    items.slice().sort((a, b) => a.ts - b.ts).forEach((x) => {
      const px = (pct(x.ts) / 100) * w;
      const k = `${x.up ? "u" : "d"}${Math.floor(px / GAP)}`;
      let g = bins.get(k);
      if (!g) { g = { up: x.up, bin: Math.floor(px / GAP), px0: px, px1: px, list: [] }; bins.set(k, g); }
      g.list.push(x); g.px1 = px;
    });
    const marks = [...bins.values()].sort((a, b) => a.px0 - b.px0);
    const markHTML = marks.map((g) => {
      const b0 = g.bin * GAP;
      const pos = g.list.length > 1 ? b0 + GAP / 2 : Math.min(Math.max(g.px0, b0 + 9), b0 + GAP - 9);
      const mid = (Math.min(Math.max(pos, 9), w - 9) / w) * 100;
      const top = g.list.reduce((m, x) => (x.sev > m.sev ? x : m), g.list[0]);
      const key = g.list.length > 1 ? `g${g.up ? "u" : "d"}${top.key}` : top.key;
      const sh_ = top.v ? caseShape(top.v, 12) : alertShape(top.a, 12);
      const label = g.list.length > 1 ? tf(g.up ? "lane_cluster_cases" : "lane_cluster_alerts", { n: g.list.length, a: fmtHM(g.list[0].ts), b: fmtHM(g.list[g.list.length - 1].ts) }) : itemLabel(top);
      return `<li><button type="button" class="lane__mark lane__mark--${g.up ? "up" : "down"}${g.list.length > 1 ? " is-cluster" : ""}" data-k="${esc(key)}" data-ids="${esc(g.list.map((x) => x.key).join(","))}" style="left:${mid}%" tabindex="-1" aria-label="${esc(label)}">${sh_}${g.list.length > 1 ? `<span aria-hidden="true">${g.list.length}</span>` : ""}</button></li>`;
    }).join("");
    L.items = Object.fromEntries(items.map((x) => [x.key, x]));

    const hadFocus = track.contains(document.activeElement);
    track.innerHTML = `<div class="lane__axis"></div>${ticks}${downs}<div class="lane__future" style="left:${nx}%"></div><div class="lane__now" style="left:${nx}%"></div>
      <ul class="lane__marks" aria-label="${esc(t("lane_marks"))}">${markHTML}</ul>`;
    const btns = [...track.querySelectorAll(".lane__mark")];
    const cur = btns.find((b) => b.dataset.k === L.focusKey) || btns[btns.length - 1];
    if (cur) { cur.tabIndex = 0; if (hadFocus) cur.focus({ preventScroll: true }); }

    /* skaitītāji */
    const act = L.active.filter((a) => !a.acknowledged_at);
    const hp = act.reduce((m, a) => Math.min(m, prioOf(a)), 5);
    const nHp = act.filter((a) => prioOf(a) === hp).length;
    L.el.querySelector("#laneCounts").innerHTML =
      `<button type="button" class="lane__count" data-go="#cases" aria-label="${esc(tf("lane_waiting_aria", { n: L.counts.review }))}">${shape("dia", "caut", { size: 12 })}<span>${esc(t("lane_waiting"))}</span><b>${L.counts.review}</b></button>` +
      (act.length ? `<button type="button" class="lane__count" data-go="#alerts" aria-label="${esc(tf("lane_alerts_aria", { n: nHp, p: hp, all: act.length }))}">${shape(P_SHAPE[hp], P_TONE[hp], { size: 12, filled: hp < 4 })}<span>P${hp}</span><b>${nHp}</b></button>`
        : `<button type="button" class="lane__count" data-go="#alerts">${shape("circ", "ok", { size: 12, filled: false })}<span>${esc(t("lane_no_alerts"))}</span></button>`);

    /* P1 */
    const p1 = p1List(), box = L.el.querySelector("#laneP1");
    if (p1.length) {
      const a = p1[0];
      L.el.dataset.p1 = "1";
      box.hidden = false;
      box.className = "lane__p1";
      box.setAttribute("role", "group");
      box.setAttribute("aria-label", t("p1_bar"));
      const focusIn = box.contains(document.activeElement) ? document.activeElement.dataset.p1 : null;
      box.innerHTML = `<span class="lane__p1-shape${L.flash ? " is-flashing" : ""}">${shape("oct", "crit", { size: wall ? 32 : 22, label: "P1" })}</span>
        <span class="lane__p1-text">P1 ${esc(vt(a.type))}; ${esc(a.camera_id ? camName(a.camera_id) : t("system"))}; ${esc(fmtHM(a.ts))} (${esc(fmtAge(a.ts))})${alertText(a) && !wall ? `; ${esc(alertText(a))}` : ""}</span>
        ${p1.length > 1 ? `<span class="lane__p1-more" aria-label="${esc(tf("p1_more", { n: p1.length - 1 }))}">+${p1.length - 1}</span>` : ""}
        ${wall ? "" : `<button type="button" class="btn btn--sm" data-p1="open">${esc(t("open"))}</button><button type="button" class="btn btn--sm btn--primary" data-p1="ack">${esc(t("ack"))}</button>`}`;
      L.flash = false;
      if (!wall) {
        box.querySelector('[data-p1="open"]').onclick = () => openAlert(a);
        box.querySelector('[data-p1="ack"]').onclick = () => ackWithUI(a);
        if (focusIn) box.querySelector(`[data-p1="${focusIn}"]`)?.focus();
      }
    } else {
      delete L.el.dataset.p1;
      box.hidden = true;
      box.innerHTML = "";
    }
  }
  function caseSev(v) {
    const st = caseState(v);
    return { late: 4, half: 3, plate: 3, review: 2 }[st] || 1;
  }
  function itemLabel(x) {
    if (x.v) {
      const v = x.v, m = v.measured || {};
      return `${caseLabel(v)}, ${fmtHM(v.ts)}, ${camName(v.camera_id)}${m.speed_kmh != null ? `, ${Math.round(m.speed_kmh)} km/h` : ""}`;
    }
    const a = x.a;
    return `P${prioOf(a)} ${vt(a.type)}, ${fmtHM(a.ts)}, ${a.camera_id ? camName(a.camera_id) : t("system")}${a.acknowledged_at ? `, ${t("al_acked")}` : ""}`;
  }
  function tip(b) {
    if (isPhone()) return;
    const keys = (b.dataset.ids || "").split(",").filter(Boolean).map((k) => L.items && L.items[k]).filter(Boolean);
    if (!keys.length) return;
    const rows = keys.slice(0, 6).map((x) => {
      if (x.v) {
        const v = x.v, m = v.measured || {};
        return `<div class="tip__row">${caseShape(v)} <b>${esc(fmtHM(v.ts))}</b> ${esc(caseLabel(v))}; ${esc(camName(v.camera_id))}${v.plate_display ? `; ${esc(v.plate_display)}` : ""}${m.speed_kmh != null ? `; ${Math.round(m.speed_kmh)}${NB}km/h` : ""}</div>`;
      }
      const a = x.a;
      return `<div class="tip__row">${alertShape(a)} <b>${esc(fmtHM(a.ts))}</b> P${prioOf(a)} ${esc(vt(a.type))}; ${esc(a.camera_id ? camName(a.camera_id) : t("system"))}${a.acknowledged_at ? `; ${esc(t("al_acked"))}` : ""}</div>`;
    }).join("") + (keys.length > 6 ? `<div class="muted">${esc(tf("more_n", { n: keys.length - 6 }))}</div>` : "");
    showTip(b, rows);
  }
  function setRoving(b) {
    L.el.querySelectorAll(".lane__mark").forEach((x) => { x.tabIndex = x === b ? 0 : -1; });
  }
  function onKey(e) {
    const b = e.target.closest(".lane__mark");
    if (!b) return;
    const all = [...L.el.querySelectorAll(".lane__mark")].sort((x, y) => parseFloat(x.style.left) - parseFloat(y.style.left));
    const i = all.indexOf(b);
    let n = null;
    if (e.key === "ArrowRight") n = all[Math.min(all.length - 1, i + 1)];
    else if (e.key === "ArrowLeft") n = all[Math.max(0, i - 1)];
    else if (e.key === "Home") n = all[0];
    else if (e.key === "End") n = all[all.length - 1];
    else if (e.key === "Escape") { hideTip(); return; }
    if (n) { e.preventDefault(); e.stopPropagation(); setRoving(n); n.focus(); }
  }
  function onClick(e) {
    const b = e.target.closest(".lane__mark");
    if (!b || isWall()) return;
    hideTip();
    const keys = (b.dataset.ids || "").split(",").filter(Boolean);
    const first = L.items && L.items[keys[0]];
    if (!first) return;
    if (keys.length > 1) { location.hash = first.v ? "#cases" : "#alerts"; return; }
    if (first.v) location.hash = `#case/${first.v.id}`;
    else openAlert(first.a);
  }
  function openAlert(a) {
    AL.sel = a.id;
    AL.seg = a.acknowledged_at ? "all" : "active";
    if (S.view === "alerts") { renderAlertRows(); selectAlert(a.id, prioOf(a) === 1); }
    else location.hash = "#alerts";
  }

  window.ShiftLane = { init, stop, render, shift, setShift, setCases, addCase, setAlerts, setDowns, setCounts };
})();
