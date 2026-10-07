/* AI RADAR Latvija — lietu rinda un lietas izskatīšana (kadri, lupa, līmeņi, numurs, Aprēķins, kontrolsaraksts,
   apstiprināšana / četru acu princips / noraidīšana ar iemesliem / nosūtīšana). window.CaseUI.
   Izmanto app.js globālos (S, api, t, tf, esc, shape, caseShape, caseState, caseLabel, plateHTML, hashHTML, ...). */
(function () {
  "use strict";
  const C = { legal: null, v: null, id: null, frames: [], fi: 0, seen: new Set(), seenT: null, loupe: false, zoom: 4,
    lv: { b: 100, c: 100, inv: false }, orig: false, signOk: false, rejectOpen: false, ownAction: 0, rows: [], sel: -1, allOffset: 0, busy: false };
  const SEGS = ["review", "half", "plate", "late", "all"];
  const STATUSES = ["review", "approved", "sent", "rejected", "purged"];
  const REASONS = [
    { k: "plate", train: false }, { k: "target", train: true }, { k: "detection", train: true },
    { k: "exempt", train: false }, { k: "duplicate", train: false }, { k: "other", train: false, needNote: true },
  ];
  const pred = {
    review: () => true,
    half: (v) => !!v.reviewer && !v.reviewer2,
    plate: (v) => !v.plate_display || (v.plate_conf || 0) < minConf(),
    late: (v) => nowS() - v.ts > slaS(),
  };
  const canDecide = () => !isPhone() && S.me && S.me.role !== "auditor";
  const fineOf = (v) => ((v.sanction || {}).fine_applied);
  const four = () => (S.sys && S.sys.review && S.sys.review.four_eyes_above_eur != null ? S.sys.review.four_eyes_above_eur : 300);
  const normPlate = (s) => String(s || "").toUpperCase().replace(/[\s-]/g, "");

  /* ===================================================================== RINDA */
  async function loadRows(f) {
    if (f.seg !== "all") {
      const filt = f.camera || f.type || f.plate;
      const total = S.reviewCount || 0;
      const off = filt ? 0 : Math.max(0, total - 500);
      const q = new URLSearchParams({ status: "review", limit: "500", offset: String(off) });
      if (f.camera) q.set("camera", f.camera);
      if (f.type) q.set("type", f.type);
      if (f.plate) q.set("plate", f.plate);
      const rows = await api(`/api/violations?${q}`);
      rows.sort((a, b) => a.ts - b.ts);
      return { rows, capped: rows.length >= 500 };
    }
    const q = new URLSearchParams({ limit: String(200 + C.allOffset) });
    if (f.status) q.set("status", f.status);
    if (f.camera) q.set("camera", f.camera);
    if (f.type) q.set("type", f.type);
    if (f.plate) q.set("plate", f.plate);
    const rows = await api(`/api/violations?${q}`);
    return { rows, capped: rows.length >= 200 + C.allOffset };
  }
  function applyQuery(q) {
    const f = S.casesFilter;
    if (q && [...q.keys()].length) {
      if (q.get("seg") && SEGS.includes(q.get("seg"))) f.seg = q.get("seg");
      if (q.has("plate")) { f.plate = q.get("plate"); if (!q.get("seg")) f.seg = "all"; }
      if (q.has("camera")) f.camera = q.get("camera");
      if (q.has("status")) f.status = q.get("status");
    }
  }
  async function queue(el, q) {
    applyQuery(q);
    const f = S.casesFilter;
    C.allOffset = 0;
    const types = Object.keys(VTYPES[LANG] || VTYPES.lv).filter((k) => !/^(no_signal|camera_|plate_mismatch|plate_clone|integrity|blacklist|wanted)/.test(k));
    el.innerHTML = `<div class="view__head"><h1>${esc(t("nav_cases"))}</h1><span class="muted" id="cqTotal"></span></div>
      <div class="toolbar">
        <div class="seg" role="radiogroup" aria-label="${esc(t("filter"))}" id="cqSeg"></div>
        <div class="field" id="cqStatusF"${f.seg === "all" ? "" : " hidden"}><label for="cqStatus">${esc(t("status"))}</label><select id="cqStatus"><option value="">${esc(t("all"))}</option>${STATUSES.map((s) => `<option value="${s}"${f.status === s ? " selected" : ""}>${esc(t("cs_" + s))}</option>`).join("")}</select></div>
        <div class="field"><label for="cqCam">${esc(t("camera"))}</label><select id="cqCam"><option value="">${esc(t("all"))}</option>${S.cams.map((c) => `<option value="${esc(c.id)}"${f.camera === c.id ? " selected" : ""}>${esc(c.name)}</option>`).join("")}</select></div>
        <div class="field"><label for="cqType">${esc(t("type"))}</label><select id="cqType"><option value="">${esc(t("all"))}</option>${types.map((k) => `<option value="${esc(k)}"${f.type === k ? " selected" : ""}>${esc(vt(k))}</option>`).join("")}</select></div>
        <div class="field"><label for="cqPlate">${esc(t("plate_word"))}</label><input id="cqPlate" type="search" value="${esc(f.plate)}" spellcheck="false" autocapitalize="characters" style="width:140px"></div>
      </div>
      <div class="tbl-wrap"><table class="tbl cases-tbl" aria-describedby="cqHint"><caption class="sr-only">${esc(t("nav_cases"))}</caption><thead><tr>
        <th>${esc(t("st_short"))}</th><th>${esc(t("time"))}</th><th>${esc(t("plate_word"))}</th><th class="phone-hide">${esc(t("camera"))}</th>
        <th class="num">${esc(t("speed_short"))}</th><th class="num phone-hide">${esc(t("limit_short"))}</th><th class="num">${esc(t("excess_short"))}</th><th class="num phone-hide">${esc(t("fine"))}</th><th class="num">${esc(t("age"))}</th></tr></thead>
        <tbody id="cqBody"><tr><td colspan="9" class="loading-text">${esc(t("loading"))}</td></tr></tbody></table></div>
      <div class="cases-foot"><span id="cqFoot"></span><button type="button" class="btn btn--sm" id="cqMore" hidden>${esc(t("load_more"))}</button></div>
      <p class="hint" id="cqHint">${esc(t("cq_hint"))}</p>`;
    $("#cqStatus").onchange = () => { f.status = $("#cqStatus").value; reloadQueue(); };
    $("#cqCam").onchange = () => { f.camera = $("#cqCam").value; reloadQueue(); };
    $("#cqType").onchange = () => { f.type = $("#cqType").value; reloadQueue(); };
    let tmr;
    $("#cqPlate").oninput = () => { clearTimeout(tmr); tmr = setTimeout(() => { f.plate = $("#cqPlate").value.trim().toUpperCase(); reloadQueue(); }, 350); };
    $("#cqMore").onclick = () => { C.allOffset += 200; reloadQueue(true); };
    VIEW_KEYS.cases = queueKey;
    await reloadQueue();
  }
  async function reloadQueue(keepSel) {
    const f = S.casesFilter;
    const body = $("#cqBody");
    if (!body) return;
    let res;
    try { res = await loadRows(f); } catch (e) { if (e.status !== 401) body.innerHTML = `<tr><td colspan="9" class="err">${esc(e.message)}</td></tr>`; return; }
    if (S.view !== "cases") return;
    C.base = res.rows;
    renderQueue(res, keepSel);
  }
  function renderQueue(res, keepSel) {
    const f = S.casesFilter;
    const base = C.base || [];
    const cnt = f.seg === "all" ? null : Object.fromEntries(["half", "plate", "late"].map((k) => [k, base.filter(pred[k]).length]));
    const reviewN = f.camera || f.type || f.plate ? base.length : S.reviewCount;
    $("#cqSeg").innerHTML = SEGS.map((s) => {
      const n = s === "review" ? reviewN : s === "all" ? "" : cnt ? cnt[s] : "";
      const sh = { review: shape("dia", "caut", { size: 10 }), half: shape("dia-half", "caut", { size: 10 }), plate: shape("dia-cut", "caut", { size: 10 }), late: shape("dia", "caut", { size: 13 }), all: "" }[s];
      return `<button type="button" role="radio" aria-checked="${f.seg === s}" data-seg="${s}">${sh}${esc(t("seg_" + s))}${n !== "" ? `<span class="count">${n}</span>` : ""}</button>`;
    }).join("");
    $$("#cqSeg [data-seg]").forEach((b) => b.onclick = () => {
      const was = f.seg;
      f.seg = b.dataset.seg;
      $("#cqStatusF").hidden = f.seg !== "all";
      C.allOffset = 0;
      if ((was === "all") !== (f.seg === "all")) reloadQueue(); else renderQueue({ rows: C.base, capped: res.capped });
    });
    const rows = f.seg === "all" || f.seg === "review" ? base : base.filter(pred[f.seg]);
    C.rows = rows;
    S.queue = rows.filter((v) => v.status === "review" || f.seg === "all").map((v) => ({ id: v.id, ts: v.ts, plate_display: v.plate_display, plate_kind: v.plate_kind, plate_conf: v.plate_conf, measured: v.measured, status: v.status, reviewer: v.reviewer, reviewer2: v.reviewer2, camera_id: v.camera_id, type: v.type }));
    S.queueSeg = f.seg;
    if (!keepSel) C.sel = -1;
    $("#cqTotal").textContent = f.seg === "all" ? "" : tf("oldest_first", {});
    $("#cqBody").innerHTML = rows.map((v, i) => {
      const m = v.measured || {}, sanc = v.sanction || {};
      return `<tr class="is-link" data-id="${v.id}" aria-selected="${i === C.sel}">
        <td class="st-cell">${caseShape(v)}</td><td class="num" style="text-align:start">${esc(fmtWhen(v.ts))}</td>
        <td>${plateHTML(v.plate_display, v.plate_kind)}${(v.plate_conf || 0) < minConf() && v.plate_display ? ` <span class="small muted">${fmtNum((v.plate_conf || 0) * 100)}${NB}%</span>` : ""}</td>
        <td class="phone-hide">${esc(camName(v.camera_id))}<br><span class="small muted">${esc(vt(v.type))}</span></td>
        <td class="num">${m.speed_kmh != null ? fmtNum(m.speed_kmh) : "—"}</td><td class="num phone-hide">${m.limit_kmh != null ? fmtNum(m.limit_kmh) : "—"}</td>
        <td class="num excess">${m.excess_kmh != null ? `+${fmtNum(m.excess_kmh)}` : "—"}</td>
        <td class="num phone-hide">${sanc.fine_applied != null ? `${fmtNum(sanc.fine_applied)}${NB}€` : "—"}</td><td class="num">${esc(fmtAge(v.ts))}</td></tr>`;
    }).join("") || `<tr><td colspan="9" class="empty">${esc(f.seg === "all" && !f.plate ? t("no_violations") : f.plate ? t("no_match") : t("queue_empty"))}</td></tr>`;
    $$("#cqBody tr[data-id]").forEach((tr) => tr.onclick = () => { location.hash = `#case/${tr.dataset.id}`; });
    $("#cqFoot").textContent = tf("shown_cases", { n: fmtNum(rows.length) }) + (res.capped && f.seg !== "all" ? `; ${t("capped_500")}` : "");
    $("#cqMore").hidden = !(f.seg === "all" && res.capped);
  }
  function queueKey(e) {
    const rows = $$("#cqBody tr[data-id]");
    if (!rows.length) return;
    const k = e.key.toLowerCase();
    if (k === "j" || k === "k") {
      e.preventDefault();
      C.sel = Math.max(0, Math.min(rows.length - 1, C.sel + (k === "j" ? 1 : -1)));
      rows.forEach((r, i) => r.setAttribute("aria-selected", String(i === C.sel)));
      rows[C.sel].scrollIntoView({ block: "nearest" });
    } else if (k === "enter" && C.sel >= 0) { e.preventDefault(); location.hash = `#case/${rows[C.sel].dataset.id}`; }
  }
  function softReload() { if (S.view === "cases") reloadQueue(true); }

  /* ===================================================================== LIETA */
  const FRAME_ORDER = ["entry", "overview", "vehicle", "plate"];
  function buildFrames(v) {
    const files = v.files || [];
    const jpg = files.filter((f) => f.endsWith(".jpg"));
    const named = FRAME_ORDER.map((k) => jpg.find((f) => f === `${k}.jpg`)).filter(Boolean);
    const rest = jpg.filter((f) => !named.includes(f)).sort();
    const out = [...named, ...rest].map((f) => ({ f, kind: "img", key: f.replace(/\.jpg$/, "") }));
    files.filter((f) => /\.(mp4|webm)$/.test(f)).forEach((f) => out.push({ f, kind: "video", key: "video" }));
    return out;
  }
  const frameName = (fr) => { const k = `fr_${fr.key}`; const v = t(k); return v === k ? fr.key : v; };

  async function open(el, id) {
    if (!id) { location.hash = "#cases"; return; }
    C.id = id;
    if (C.leaveKeys) C.leaveKeys();
    el.innerHTML = `<div class="case-head"><a class="btn btn--ghost btn--sm" href="#cases">${icon("chevron-left", "i--16")}${esc(t("nav_cases"))}</a><h1>${esc(t("case_word"))}</h1></div><div class="skeleton" style="margin:24px;height:320px" aria-busy="true"></div>`;
    const [v] = await Promise.all([api(`/api/violations/${id}`), C.legal ? null : api("/api/legal").then((l) => { C.legal = l; }).catch(() => {}),
      S.queue && S.queue.length ? null : loadRows({ seg: "review" }).then((r) => { S.queue = r.rows.map((x) => ({ ...x })); }).catch(() => {})]);
    if (S.view !== "case" || C.id !== id) return;
    C.v = v;
    C.frames = buildFrames(v);
    const draft = readDraft(id);
    C.fi = 0; C.seen = new Set(); C.loupe = false; C.lv = { b: 100, c: 100, inv: false }; C.orig = false; C.signOk = false; C.rejectOpen = !!draft && canDecide();
    C.typed = "";
    render(el);
    S.leave = () => { clearTimeout(C.seenT); if (C.leaveKeys) C.leaveKeys(); hideLoupe(); };
  }
  function qIndex() { return (S.queue || []).findIndex((x) => x.id === C.id); }
  function render(el) {
    const v = C.v, m = v.measured || {}, phone = isPhone();
    const qi = qIndex(), qn = (S.queue || []).length;
    const qTotal = qn >= 500 && S.reviewCount > qn && (S.queue || []).every((x) => x.status === "review") ? S.reviewCount : qn;
    el.innerHTML = `<div class="case-head">
        <a class="btn btn--ghost btn--sm" href="#cases">${icon("chevron-left", "i--16")}${esc(t("nav_cases"))}</a>
        <h1>${esc(t("case_word"))} <span class="uid">${esc(v.uid)}</span></h1>
        <span class="prio" style="font:var(--t-ui)">${caseShape(v, 14)}${esc(caseLabel(v))}</span>
        ${v.status === "review" && v.reviewer && !v.reviewer2 ? `<span class="chip">${esc(tf("first_by", { u: v.reviewer }))}</span>` : ""}
        <div class="case-head__nav">${qi >= 0 ? `<button type="button" class="btn btn--sm btn--icon" data-nav="-1" aria-label="${esc(t("prev_case"))}" ${qi <= 0 ? "disabled" : ""}>${icon("chevron-left", "i--16")}</button>
          <span>${esc(tf("n_of_m", { n: fmtNum(qi + 1), m: fmtNum(qTotal) }))}</span>
          <button type="button" class="btn btn--sm btn--icon" data-nav="1" aria-label="${esc(t("next_case"))}" ${qi >= qn - 1 ? "disabled" : ""}>${icon("chevron-right", "i--16")}</button>` : ""}</div>
      </div>
      <div class="case-grid">
        <nav class="case-queue" aria-label="${esc(t("queue"))}"><ol>${(S.queue || []).slice(0, 300).map((x) => `<li><a class="cq-item" href="#case/${x.id}" ${x.id === C.id ? 'aria-current="true"' : ""}>${caseShape(x)}<span>${plateHTML(x.plate_display, x.plate_kind)}</span><span class="sp">${x.measured && x.measured.speed_kmh != null ? `${fmtNum(x.measured.speed_kmh)}` : ""}</span><span></span><span class="t">${esc(fmtWhen(x.ts))}; ${esc(camName(x.camera_id))}</span></a></li>`).join("")}</ol></nav>
        <section class="case-stage" aria-label="${esc(t("evidence"))}">
          <div class="stage" id="stage"></div>
          <div class="stage-bar">
            <div class="stage-bar__row">
              <button type="button" class="btn btn--sm btn--icon" id="frPrev" aria-label="${esc(t("frame_prev"))}">${icon("frame-prev", "i--16")}</button>
              <span class="frame-no" id="frNo"></span>
              <button type="button" class="btn btn--sm btn--icon" id="frNext" aria-label="${esc(t("frame_next"))}">${icon("frame-next", "i--16")}</button>
              <div class="timeline" id="timeline" role="tablist" aria-label="${esc(t("frames"))}" style="flex:1;min-width:200px"></div>
            </div>
            <div class="stage-bar__row phone-hide">
              <button type="button" class="btn btn--sm" id="lpBtn" aria-pressed="false">${icon("loupe", "i--16")}${esc(t("loupe"))}<kbd>Z</kbd></button>
              <span class="note" id="lpZoom">${C.zoom}×</span>
              <label>${esc(t("brightness"))}<input type="range" id="lvB" min="50" max="200" step="5" value="${C.lv.b}"></label>
              <label>${esc(t("contrast"))}<input type="range" id="lvC" min="50" max="200" step="5" value="${C.lv.c}"></label>
              <button type="button" class="btn btn--sm" id="lvInv" aria-pressed="${C.lv.inv}">${esc(t("invert"))}</button>
              <button type="button" class="btn btn--sm" id="lvOrig">${icon("original", "i--16")}${esc(t("original"))}<kbd>O</kbd></button>
              <button type="button" class="btn btn--sm" id="lvReset">${esc(t("reset"))}<kbd>0</kbd></button>
            </div>
            <p class="note">${esc(t("view_only_note"))}</p>
          </div>
        </section>
        <aside class="case-panel" id="cpanel" aria-label="${esc(t("decision_panel"))}">${panelHTML(v, m, phone)}</aside>
      </div>`;
    $$("[data-nav]", el).forEach((b) => b.onclick = () => go(+b.dataset.nav));
    bindStage(el);
    bindPanel(el);
    showFrame(0);
    const cur = el.querySelector('.cq-item[aria-current="true"]');
    if (cur) cur.scrollIntoView({ block: "nearest" });
    bindKeys();
  }
  function go(d) {
    const q = S.queue || [], i = qIndex();
    const n = q[i + d];
    if (n) location.hash = `#case/${n.id}`;
  }

  /* ---------- kadri, lupa, līmeņi */
  function bindStage(el) {
    $("#frPrev").onclick = () => showFrame(C.fi - 1);
    $("#frNext").onclick = () => showFrame(C.fi + 1);
    $("#lpBtn").onclick = () => toggleLoupe();
    $("#lvB").oninput = (e) => { C.lv.b = +e.target.value; applyLevels(); };
    $("#lvC").oninput = (e) => { C.lv.c = +e.target.value; applyLevels(); };
    $("#lvInv").onclick = () => { C.lv.inv = !C.lv.inv; applyLevels(); };
    $("#lvReset").onclick = resetLevels;
    const ob = $("#lvOrig");
    ob.addEventListener("pointerdown", () => { C.orig = true; applyLevels(); });
    ["pointerup", "pointerleave"].forEach((ev) => ob.addEventListener(ev, () => { if (C.orig) { C.orig = false; applyLevels(); } }));
    const st = $("#stage");
    st.addEventListener("mousemove", (e) => { C.mx = e.clientX; C.my = e.clientY; if (C.loupe || C.rHold) drawLoupe(); });
    st.addEventListener("mouseleave", () => { if (!C.rHold) hideLoupe(true); });
    st.addEventListener("contextmenu", (e) => { if (e.target.closest(".stage__img")) e.preventDefault(); });
    st.addEventListener("pointerdown", (e) => { if (e.button === 2 && e.target.closest(".stage__img")) { C.rHold = true; C.mx = e.clientX; C.my = e.clientY; drawLoupe(); } });
    document.addEventListener("pointerup", C.onUp = (e) => { if (e.button === 2 && C.rHold) { C.rHold = false; if (!C.loupe) hideLoupe(); } });
    st.addEventListener("wheel", (e) => { if (!(C.loupe || C.rHold)) return; e.preventDefault(); setZoom(C.zoom + (e.deltaY < 0 ? 1 : -1)); }, { passive: false });
  }
  function showFrame(i) {
    if (!C.frames.length) {
      $("#stage").innerHTML = `<div class="cam__off">${icon("camera")}<span>${esc(t("no_files"))}</span></div>`;
      $("#frNo").textContent = "0/0";
      return;
    }
    C.fi = Math.max(0, Math.min(C.frames.length - 1, i));
    const fr = C.frames[C.fi], url = `/api/violations/${C.id}/files/${encodeURIComponent(fr.f)}`;
    const st = $("#stage");
    hideLoupe();
    st.innerHTML = fr.kind === "video"
      ? `<video class="stage__media" src="${url}" controls preload="metadata" aria-label="${esc(t("fr_video"))}"></video>`
      : `<img class="stage__img" src="${url}" alt="${esc(tf("frame_alt", { n: frameName(fr), uid: C.v.uid }))}" draggable="false">`;
    st.insertAdjacentHTML("beforeend", `<span class="stage__label">${esc(tf("frame_label", { n: C.fi + 1, m: C.frames.length, x: frameName(fr) }))}</span><div class="stage__chip" id="lvChip" hidden></div>`);
    const img = st.querySelector("img");
    if (img) img.onerror = () => { img.replaceWith(Object.assign(document.createElement("p"), { className: "note", textContent: t("file_missing") })); };
    $("#frNo").textContent = `${C.fi + 1}/${C.frames.length}`;
    $("#frPrev").disabled = C.fi === 0;
    $("#frNext").disabled = C.fi === C.frames.length - 1;
    renderTimeline();
    applyLevels();
    clearTimeout(C.seenT);
    if (!C.seen.has(fr.f)) {
      C.seenT = setTimeout(() => {
        C.seen.add(fr.f);
        renderTimeline(); updateGates();
        if (has("/api/violations/{vid}/viewed")) api(`/api/violations/${C.id}/viewed`, { method: "POST", body: JSON.stringify({ frame: fr.f }) }).catch(() => {});
      }, 1000);
    }
  }
  function renderTimeline() {
    $("#timeline").innerHTML = C.frames.map((fr, i) => `<button type="button" role="tab" class="timeline__f${C.seen.has(fr.f) ? " seen" : ""}" aria-selected="${i === C.fi}" ${i === C.fi ? 'aria-current="true"' : ""} data-fi="${i}" aria-label="${esc(`${frameName(fr)}${C.seen.has(fr.f) ? `, ${t("seen")}` : ""}`)}">
      <svg viewBox="0 0 14 14" aria-hidden="true">${fr.kind === "video" ? '<path class="tl-mark" d="M3 2 12 7 3 12Z" fill="none" stroke="currentColor" stroke-width="1.5"/>' : '<circle class="tl-mark" cx="7" cy="7" r="5" fill="none" stroke="currentColor" stroke-width="1.5"/>'}</svg><span>${esc(frameName(fr))}</span></button>`).join("");
    $$("#timeline [data-fi]").forEach((b) => b.onclick = () => showFrame(+b.dataset.fi));
  }
  const levelsDirty = () => C.lv.b !== 100 || C.lv.c !== 100 || C.lv.inv;
  const filterCSS = () => (C.orig || !levelsDirty() ? "none" : `brightness(${C.lv.b}%) contrast(${C.lv.c}%)${C.lv.inv ? " invert(1)" : ""}`);
  function applyLevels() {
    const img = $("#stage img, #stage video");
    if (img) img.style.filter = filterCSS();
    const chip = $("#lvChip");
    if (chip) {
      chip.hidden = !levelsDirty();
      chip.innerHTML = levelsDirty() ? `<span>${esc(C.orig ? t("showing_original") : t("view_adjusted"))}</span><button type="button" class="btn btn--sm" data-lvr>${esc(t("reset"))}</button>` : "";
      const r = chip.querySelector("[data-lvr]"); if (r) r.onclick = resetLevels;
    }
    const inv = $("#lvInv"); if (inv) inv.setAttribute("aria-pressed", String(C.lv.inv));
    const b = $("#lvB"), c = $("#lvC"); if (b) b.value = C.lv.b; if (c) c.value = C.lv.c;
    if (C.loupe) drawLoupe();
  }
  function resetLevels() { C.lv = { b: 100, c: 100, inv: false }; applyLevels(); }
  function toggleLoupe() {
    C.loupe = !C.loupe;
    $("#lpBtn")?.setAttribute("aria-pressed", String(C.loupe));
    if (!C.loupe) hideLoupe(); else if (C.mx != null) drawLoupe();
  }
  function setZoom(z) { C.zoom = Math.max(2, Math.min(8, z)); const n = $("#lpZoom"); if (n) n.textContent = `${C.zoom}×`; drawLoupe(); }
  function hideLoupe(soft) { const l = $("#loupe"); if (l) l.remove(); if (!soft) { /* */ } }
  function drawLoupe() {
    const st = $("#stage"), img = st && st.querySelector("img.stage__img");
    if (!img || !img.naturalWidth || C.mx == null) return;
    const r = img.getBoundingClientRect();
    if (C.mx < r.left || C.mx > r.right || C.my < r.top || C.my > r.bottom) { hideLoupe(); return; }
    let l = $("#loupe");
    if (!l) {
      l = document.createElement("div");
      l.className = "loupe"; l.id = "loupe"; l.setAttribute("aria-hidden", "true");
      l.innerHTML = '<canvas width="200" height="200"></canvas><span></span>';
      st.append(l);
    }
    const sr = st.getBoundingClientRect();
    let x = C.mx - sr.left + 24, y = C.my - sr.top - 100;
    if (x + 200 > sr.width) x = C.mx - sr.left - 224;
    y = Math.max(8, Math.min(sr.height - 230, y));
    l.style.left = `${x}px`; l.style.top = `${y}px`;
    const sc = img.naturalWidth / r.width, sw = (200 / C.zoom) * sc;
    const sx = (C.mx - r.left) * sc - sw / 2, sy = (C.my - r.top) * sc - sw / 2;
    const ctx = l.querySelector("canvas").getContext("2d");
    ctx.imageSmoothingEnabled = false;
    ctx.fillStyle = "#000"; ctx.fillRect(0, 0, 200, 200);
    ctx.filter = filterCSS();
    ctx.drawImage(img, sx, sy, sw, sw, 0, 0, 200, 200);
    ctx.filter = "none";
    l.querySelector("span").textContent = `${C.zoom}×`;
  }

  /* ---------- panelis */
  function sanctionRows(v) {
    const s = v.sanction || {}, code = String(s.code || "");
    const parts = code.split(".");
    if (parts[0] !== "speeding" || !C.legal) return null;
    const rows = ((C.legal.speeding_fines || {})[parts[1]]) || null;
    if (!rows) return null;
    const ex = (v.measured || {}).excess_kmh;
    return { cat: parts[1], band: parts[2], rows: rows.map((r) => ({ ...r, applied: `${r.band[0]}-${r.band[1]}` === parts[2] || (ex != null && ex >= r.band[0] && ex <= r.band[1]) })) };
  }
  function aprekinsHTML(v) {
    const m = v.measured || {};
    if (m.speed_kmh == null) return "";
    const sr = sanctionRows(v);
    const lim = m.limit_kmh, ded = m.deduction_kmh, ch = m.chargeable_kmh, ex = m.excess_kmh;
    const z = m.zone || {};
    const max = Math.max(m.speed_kmh, lim || 0) * 1.08;
    const P = (x) => `${Math.max(0, Math.min(100, (x / max) * 100))}%`;
    const ticks = sr && lim != null ? sr.rows.filter((r) => lim + r.band[0] <= max).map((r) => `<span class="apr-bar__tick" style="left:${P(lim + r.band[0])}"><span>+${r.band[0]}</span></span>`).join("") : "";
    const tol = (S.sys && S.sys.review && S.sys.review.speed_verify_tolerance_kmh) || 2.0;
    const sv = m.speed_verify_kmh, diff = sv != null ? Math.abs(sv - m.speed_kmh) : null, mismatch = diff != null && diff > tol;
    C.mismatch = mismatch;
    const s = v.sanction || {};
    return `<section class="cp-sec aprekins" aria-labelledby="aprH"><h2 id="aprH">${esc(t("calc"))}</h2>
      <dl class="apr-rows">
        <dt>${esc(t("measured"))}<small>${esc(t("method_" + m.method) === "method_" + m.method ? m.method || "" : t("method_" + m.method))}${m.sigma_kmh != null ? `; σ ${fmtNum(m.sigma_kmh, 1)}` : ""}</small></dt><dd>${fmtNum(m.speed_kmh, 1)}${NB}km/h</dd>
        ${ded != null ? `<dt>${esc(t("deduction"))}<small>${esc(t("deduction_hint"))}</small></dt><dd>${MINUS}${fmtNum(ded, 1)}${NB}km/h</dd>` : ""}
        ${ch != null ? `<dt>${esc(t("chargeable"))}</dt><dd>${fmtNum(ch)}${NB}km/h</dd>` : ""}
        ${lim != null ? `<dt>${esc(t("limit"))}<small>${esc(zoneText(z))}</small></dt><dd>${MINUS}${fmtNum(lim)}${NB}km/h</dd>` : ""}
        <div class="sep"></div>
        ${ex != null ? `<dt class="big excess">${esc(t("excess"))}</dt><dd class="big excess">+${fmtNum(ex)}${NB}km/h</dd>` : ""}
      </dl>
      ${lim != null && ch != null ? `<div class="apr-bar" role="img" aria-label="${esc(tf("apr_bar_aria", { l: lim, c: ch, m: fmtNum(m.speed_kmh, 1) }))}">
        <span class="apr-bar__seg apr-bar__seg--base" style="width:${P(lim)}"></span>
        <span class="apr-bar__seg apr-bar__seg--charge" style="left:${P(lim)};width:calc(${P(ch)} - ${P(lim)})"></span>
        <span class="apr-bar__seg apr-bar__seg--ded" style="left:${P(ch)};width:calc(${P(m.speed_kmh)} - ${P(ch)})"></span>${ticks}</div>` : ""}
      <dl class="apr-methods">
        ${m.samples != null ? `<dt>${esc(t("samples"))}</dt><dd>${fmtNum(m.samples)}</dd>` : ""}
        ${m.path_m != null ? `<dt>${esc(t("path"))}</dt><dd>${fmtNum(m.path_m, 1)}${NB}m; ${fmtNum(m.duration_s, 2)}${NB}s</dd>` : ""}
        ${sv != null ? `<dt class="${mismatch ? "row--caut" : ""}">${mismatch ? shape("dia", "caut") : ""} ${esc(t("verify_method"))}</dt><dd class="${mismatch ? "row--caut" : ""}">${fmtNum(sv, 1)}${NB}km/h (Δ ${fmtNum(diff, 1)}; ${esc(tf("tolerance", { n: fmtNum(tol, 1) }))})</dd>` : `<dt>${esc(t("verify_method"))}</dt><dd class="muted">${esc(t("not_available"))}</dd>`}
      </dl>
      ${sr ? `<table class="apr-sanction"><caption>${esc(t("fines_table"))}: ${esc(t("cat_" + sr.cat) === "cat_" + sr.cat ? sr.cat : t("cat_" + sr.cat))}</caption><tbody>
        ${sr.rows.map((r) => `<tr class="${r.applied ? "applied" : ""}"${r.applied ? ' aria-current="true"' : ""}><td>+${r.band[0]}${r.band[1] >= 999 ? "" : `–${r.band[1]}`}${NB}km/h</td><td class="num">${r.fine[0] === r.fine[1] ? fmtNum(r.fine[0]) : `${fmtNum(r.fine[0])}–${fmtNum(r.fine[1])}`}${NB}€</td><td class="num">${r.points ? `${r.points}${NB}${esc(t("pts_short"))}` : ""}</td></tr>`).join("")}</tbody></table>` : ""}
      <dl class="dl">
        <dt>${esc(t("sanction"))}</dt><dd>${esc(s.title || "—")}</dd>
        <dt>${esc(t("fine"))}</dt><dd class="num"><b>${s.fine_applied != null ? `${fmtNum(s.fine_applied)}${NB}€` : "—"}</b>${s.points ? `; ${s.points}${NB}${esc(t("pts_short"))}` : ""}${s.driver_points ? ` <span class="small muted">(${esc(tf("driver_points", { n: s.driver_points }))})</span>` : ""}</dd>
        ${s.legal_ref ? `<dt>${esc(t("legal_ref"))}</dt><dd>${esc(s.legal_ref)}${s.owner_liability_ref ? `; ${esc(s.owner_liability_ref)}` : ""}</dd>` : ""}
        <dt>${esc(t("status"))}</dt><dd>${s.verified === false ? `${shape("dia", "caut")} ${esc(t("not_verified"))}` : `${shape("circ", "ok", { filled: false })} ${esc(t("verified"))}`}</dd>
      </dl>
      ${(s.notes || []).length ? `<ul class="small muted" style="margin:0;padding-inline-start:18px">${s.notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>` : ""}
    </section>`;
  }
  function zoneText(z) {
    if (!z) return "";
    const parts = [];
    if (z.type) { const k = `z_${z.type}`; parts.push(t(k) === k ? z.type : t(k)); }
    if (z.posted != null) parts.push(tf("posted", { n: z.posted }));
    if (z.seasonal && z.seasonal.value) parts.push(tf("seasonal", { n: z.seasonal.value, a: z.seasonal.from, b: z.seasonal.to }));
    return parts.join("; ");
  }
  function registryHTML(r) {
    if (!r || typeof r !== "object") return `<span class="muted">${esc(t("no_data"))}</span>`;
    const ins = r.insurance, insOk = ins && typeof ins === "object" ? ins.valid : ins;
    const bits = [];
    const mk = [r.make, r.model].filter(Boolean).join(" ");
    if (mk) bits.push(esc(mk));
    if (r.color) bits.push(esc(r.color));
    if (insOk != null) bits.push(`${esc(t("insurance"))}: ${insOk ? esc(t("valid")) : `<b>${esc(t("invalid"))}</b>`}`);
    if (r.inspection_valid != null) bits.push(`${esc(t("inspection"))}: ${r.inspection_valid ? esc(t("valid")) : `<b>${esc(t("invalid"))}</b>`}${r.inspection_valid_until ? ` (${esc(r.inspection_valid_until)})` : ""}`);
    if (r.found === false) bits.push(esc(t("not_in_registry")));
    return bits.join("<br>") || `<span class="muted">${esc(t("no_data"))}</span>`;
  }
  function panelHTML(v, m, phone) {
    const conf = v.plate_conf || 0, low = conf < minConf() || !v.plate_display;
    const integ = v.integrity;
    const attr = window.RADAR_ATTR ? RADAR_ATTR.vehicleHTML(m.vehicle || null, { vid: v.id }) : "";
    const vcl = v.vclass ? (t("vc_" + v.vclass) === "vc_" + v.vclass ? v.vclass : t("vc_" + v.vclass)) : "";
    return `
      <div id="cpBlocks"></div>
      <section class="cp-sec" aria-labelledby="plH"><h2 id="plH">${esc(t("plate_word"))}</h2>
        <div class="cp-plate">${plateHTML(v.plate_display, v.plate_kind, "l")}
          <span class="meta"><span>${esc(t("ocr_conf"))}</span><b>${low ? shape("dia-cut", "caut") : ""} ${fmtNum(conf * 100)}${NB}%</b>${low ? `<span>${esc(tf("conf_below", { n: fmtNum(minConf() * 100) }))}</span>` : ""}</span></div>
        ${v.status === "review" || v.status === "approved" ? `<div class="field"><label for="plIn">${esc(low ? t("plate_from_image_req") : t("plate_from_image"))}</label>
          <span class="field__hint" id="plHint">${esc(t("plate_hint"))}</span>
          <input id="plIn" aria-describedby="plHint plDiff" spellcheck="false" autocapitalize="characters" autocomplete="off" maxlength="10" style="text-transform:uppercase;font:var(--t-num)" ${phone || !canDecide() ? "readonly" : ""}>
          <div class="diff-line" id="plDiff" aria-live="polite"></div>
          ${canDecide() ? `<div class="btn-row"><button type="button" class="btn btn--sm" id="plCorrect" disabled>${esc(t("correct_plate"))}</button></div>` : ""}</div>` : ""}
      </section>
      <section class="cp-sec" aria-labelledby="fcH"><h2 id="fcH">${esc(t("facts"))}</h2>
        <dl class="dl">
          <dt>${esc(t("violation"))}</dt><dd>${esc(vt(v.type))}</dd>
          <dt>${esc(t("time"))}</dt><dd class="num">${esc(fmtTime(v.ts))}</dd>
          <dt>${esc(t("camera"))}</dt><dd>${esc(camName(v.camera_id))}</dd>
          ${m.location ? `<dt>${esc(t("location"))}</dt><dd>${esc(m.location)}</dd>` : ""}
          <dt>${esc(t("vehicle"))}</dt><dd>${esc([vcl, v.color].filter(Boolean).join(", ") || "—")}</dd>
          <dt>${esc(t("registry"))}</dt><dd>${registryHTML(v.registry)} ${isMock() ? `<span class="chip chip--test">${esc(t("test_data"))}</span>` : ""}</dd>
          ${(v.flags || []).length ? `<dt>${esc(t("flags"))}</dt><dd>${v.flags.map((f) => `<span class="tag">${esc(ft(f))}</span>`).join(" ")}</dd>` : ""}
        </dl>
        ${attr}
      </section>
      ${aprekinsHTML(v)}
      <section class="cp-sec" aria-labelledby="inH"><h2 id="inH">${esc(t("integrity"))}</h2>
        <p class="prio" style="font:var(--t-ui)">${!integ ? `${shape("circ-dash", "off")} ${esc(t("cs_purged"))}` : integ.ok ? `${shape("circ", "ok", { filled: false })} ${esc(t("integrity_ok"))}` : `${shape("oct", "crit")} ${esc(t("integrity_bad"))}`}</p>
        ${integ && !integ.ok ? `<ul class="small">${(integ.problems || []).map((p) => `<li>${esc(p)}</li>`).join("")}</ul>` : ""}
        <dl class="dl"><dt>${esc(t("record_hash"))}</dt><dd>${hashHTML(v.record_hash)}</dd><dt>${esc(t("prev_hash"))}</dt><dd>${hashHTML(v.prev_hash, { tools: false })}</dd></dl>
      </section>
      <section class="cp-sec" aria-labelledby="hsH"><h2 id="hsH">${esc(t("history"))}</h2><dl class="dl">
        <dt>${esc(t("created"))}</dt><dd class="num">${esc(fmtTime(v.created_at || v.ts))}</dd>
        ${v.reviewer ? `<dt>${esc(v.status === "rejected" ? t("rejected_by") : t("reviewed_by"))}</dt><dd>${esc(v.reviewer)}; ${esc(fmtTime(v.reviewed_at))}${v.review_note ? `<br><span class="muted">${esc(v.review_note)}</span>` : ""}</dd>` : ""}
        ${v.reviewer2 ? `<dt>${esc(t("second_reviewer"))}</dt><dd>${esc(v.reviewer2)}; ${esc(fmtTime(v.reviewed2_at))}</dd>` : ""}
        ${v.sent_at ? `<dt>${esc(t("cs_sent"))}</dt><dd class="num">${esc(fmtTime(v.sent_at))}</dd>` : ""}
      </dl></section>
      ${v.status === "review" && canDecide() ? `<section class="cp-sec" aria-labelledby="clH"><h2 id="clH">${esc(t("checklist"))}</h2><ul class="checklist" id="checklist"></ul></section>` : ""}
      <div class="cp-actions" id="cpActions"></div>`;
  }
  function bindPanel() {
    const inp = $("#plIn");
    if (inp) {
      inp.addEventListener("input", () => { C.typed = normPlate(inp.value); renderDiff(); updateGates(); });
      const cb = $("#plCorrect");
      if (cb) cb.onclick = correctPlate;
    }
    renderActions();
    updateGates();
  }
  function renderDiff() {
    const box = $("#plDiff"), cb = $("#plCorrect");
    if (!box) return;
    const ocr = normPlate(C.v.plate || C.v.plate_display), typed = C.typed;
    if (cb) cb.disabled = !typed || typed === ocr || !/^[A-Z0-9]{2,8}$/.test(typed);
    if (!typed) { box.innerHTML = ""; return; }
    let n = 0;
    const chars = typed.split("").map((c, i) => { if (c !== ocr[i]) { n++; return `<span class="diff">${esc(c)}</span>`; } return esc(c); }).join("");
    n += Math.max(0, ocr.length - typed.length);
    box.innerHTML = `<span class="plate plate--m" role="img" aria-label="${esc(typed)}"><span class="plate__eu" aria-hidden="true">LV</span><span class="plate__text" aria-hidden="true">${chars}</span></span>
      <span>${!ocr ? esc(t("no_ocr")) : n ? esc(tf("diff_n", { n })) : esc(t("diff_none"))}</span>`;
  }

  /* ---------- vārti (kas atlicis), bloki, darbības */
  function gates() {
    const v = C.v, low = (v.plate_conf || 0) < minConf() || !v.plate_display;
    const imgs = C.frames.filter((f) => f.kind === "img");
    const framesOk = imgs.every((f) => C.seen.has(f.f));
    const plateFrame = imgs.find((f) => f.key === "plate");
    const plateOk = low ? /^[A-Z0-9]{2,8}$/.test(C.typed || "") : (!plateFrame || C.seen.has(plateFrame.f));
    const integOk = !!(v.integrity && v.integrity.ok);
    const items = [
      { k: "cl_frames", ok: framesOk, auto: true }, { k: low ? "cl_plate_typed" : "cl_plate", ok: plateOk, auto: true },
      { k: "cl_integrity", ok: integOk, auto: true }, { k: "cl_sign", ok: C.signOk, auto: false },
    ];
    const blocks = [];
    if (!integOk && v.integrity) blocks.push({ tone: "crit", k: "blk_integrity" });
    if (C.mismatch) blocks.push({ tone: "caut", k: "blk_methods" });
    if ((v.sanction || {}).verified === false && roleLvl() < 3) blocks.push({ tone: "caut", k: "blk_unverified" });
    const mine = v.reviewer && v.reviewer === S.me.username && !v.reviewer2 && v.status === "review" && (fineOf(v) || 0) >= four();
    return { items, blocks, mine, ready: items.every((x) => x.ok) && !blocks.length && !mine };
  }
  function updateGates() {
    if (!C.v) return;
    const g = gates();
    const cl = $("#checklist");
    if (cl) {
      cl.innerHTML = g.items.map((x) => x.auto
        ? `<li><span class="cl-box${x.ok ? " on" : ""}" aria-hidden="true">${x.ok ? icon("check") : ""}</span><span>${esc(t(x.k))}</span><span class="auto">${esc(x.ok ? t("done") : t("auto_check"))}</span><span class="sr-only">${esc(x.ok ? t("done") : t("not_done"))}</span></li>`
        : `<li><label class="check"><input type="checkbox" id="clSign" ${C.signOk ? "checked" : ""}> ${esc(t(x.k))}</label></li>`).join("");
      const cb = $("#clSign");
      if (cb) cb.onchange = () => { C.signOk = cb.checked; updateGates(); };
    }
    const bl = $("#cpBlocks");
    if (bl) bl.innerHTML = g.blocks.map((b) => `<div class="notice notice--${b.tone}" role="${b.tone === "crit" ? "alert" : "note"}" style="margin:12px 20px 0">${b.tone === "crit" ? shape("oct", "crit") : shape("dia", "caut")}<span>${esc(t(b.k))}</span></div>`).join("");
    const ap = $("#apBtn"), why = $("#apWhy");
    if (ap) {
      ap.setAttribute("aria-disabled", String(!g.ready));
      ap.classList.toggle("is-disabled", !g.ready);
      const left = g.items.filter((x) => !x.ok).map((x) => t(x.k + "_short"));
      why.textContent = g.mine ? t("wait_second") : g.blocks.length ? t(g.blocks[0].k) : left.length ? tf("left_todo", { x: left.join(", ") }) : (fineOf(C.v) || 0) >= four() ? tf("four_eyes_note", { n: four() }) : "";
    }
    const sb = $("#sendBtn");
    if (sb && C.v.integrity && !C.v.integrity.ok) { sb.disabled = true; }
  }
  function renderActions() {
    const box = $("#cpActions"), v = C.v;
    if (!box) return;
    const pdf = `<a class="btn" href="/api/violations/${v.id}/report.pdf" target="_blank" rel="noopener">${icon("pdf", "i--16")}PDF</a>`;
    if (!canDecide()) {
      box.innerHTML = `<p class="why">${esc(isPhone() ? t("phone_readonly") : t("readonly_role"))}</p><div class="btn-row">${pdf}</div>`;
      return;
    }
    if (C.rejectOpen) { renderReject(box); return; }
    if (v.status === "review") {
      box.innerHTML = `<p class="attest">${esc(t("attest"))}</p><p class="why" id="apWhy" aria-live="polite"></p>
        <div class="btn-row">${pdf}<button type="button" class="btn" id="rjBtn">${icon("x", "i--16")}${esc(t("reject"))}<kbd>R</kbd></button>
        <button type="button" class="btn btn--primary" id="apBtn" aria-describedby="apWhy">${icon("check", "i--16")}${esc(t("approve"))}<kbd>A</kbd></button></div>`;
      $("#apBtn").onclick = approve;
      $("#rjBtn").onclick = () => openReject();
    } else if (v.status === "approved") {
      box.innerHTML = `<p class="why">${esc(tf("approved_by", { u: [v.reviewer, v.reviewer2].filter(Boolean).join(", ") }))}</p>
        <div class="btn-row">${pdf}<button type="button" class="btn" id="rjBtn">${icon("x", "i--16")}${esc(t("reject"))}<kbd>R</kbd></button>
        <button type="button" class="btn btn--primary" id="sendBtn">${icon("send", "i--16")}${esc(t("send"))}</button></div>`;
      $("#sendBtn").onclick = send;
      $("#rjBtn").onclick = () => openReject();
    } else {
      box.innerHTML = `<p class="why">${esc(caseLabel(v))}${v.reviewer ? `; ${esc(v.reviewer)}` : ""}</p><div class="btn-row">${pdf}</div>`;
    }
    updateGates();
  }

  async function post(body) {
    C.ownAction = Date.now();
    return api(`/api/violations/${C.id}/review`, { method: "POST", body: JSON.stringify(body) });
  }
  function undoToast(msg, vid) {
    const canUndo = has("/api/violations/{vid}/revert");
    toast(msg, canUndo ? { action: { label: t("undo"), key: "U", run: async () => {
      try { await api(`/api/violations/${vid}/revert`, { method: "POST" }); toast(t("undone")); location.hash = `#case/${vid}`; if (S.view === "case") route(true); }
      catch (e) { toast(e.message, "error"); }
    } } } : {});
  }
  function nextCase(doneId) {
    const q = S.queue || [];
    const i = q.findIndex((x) => x.id === doneId);
    if (i >= 0) q.splice(i, 1);
    const n = q[Math.max(0, i)] || null;
    refreshCounts();
    location.hash = n ? `#case/${n.id}` : "#cases";
  }
  async function approve() {
    const g = gates();
    if (!g.ready) {
      const first = g.items.find((x) => !x.ok);
      toast($("#apWhy").textContent || t("not_ready"), "error");
      if (first && first.k.startsWith("cl_plate_typed")) $("#plIn")?.focus();
      else if (first && first.k === "cl_sign") $("#clSign")?.focus();
      return;
    }
    const v = C.v, low = (v.plate_conf || 0) < minConf() || !v.plate_display;
    const body = { action: "approve", note: "" };
    if (C.typed && (low || C.typed !== normPlate(v.plate))) body.plate = C.typed;
    try {
      const r = await post(body);
      if (r.status === "review" && r.reviewer === S.me.username) { toast(t("approved_wait")); nextCase(v.id); return; }
      undoToast(tf("case_approved", { uid: v.uid }), v.id);
      nextCase(v.id);
    } catch (e) { caseErr(e); }
  }
  async function send() {
    const v = C.v;
    const ok = await Dialogs.confirmDialog({ title: t("send_title"), caseUid: v.uid, plate: v.plate_display, body: t("send_body"), confirmLabel: t("send") });
    if (!ok) return;
    try { await post({ action: "send", note: "" }); toast(tf("case_sent", { uid: v.uid })); route(true); } catch (e) { caseErr(e); }
  }
  async function correctPlate() {
    const p = C.typed, v = C.v;
    if (v.reviewer || v.status === "approved") {
      const ok = await Dialogs.confirmDialog({ title: tf("correct_title", { p }), caseUid: v.uid, plate: v.plate_display, body: t("correct_body"), confirmLabel: t("correct_plate") });
      if (!ok) return;
    }
    try { await post({ action: "correct", plate: p, note: "" }); toast(tf("plate_corrected", { p })); route(true); } catch (e) { caseErr(e); }
  }
  // 409 ar integritātes kļūdu – skaidrs teksts lietotāja valodā, servera detaļas paliek žurnālā
  function caseErr(e) { toast(e.status === 409 && /integrit/i.test(e.message) ? t("err_integrity") : e.message, "error"); }

  /* ---------- noraidīšana */
  const draftKey = (id) => `airadar.rej.${id}`;
  function readDraft(id) { try { return JSON.parse(sessionStorage.getItem(draftKey(id)) || "null"); } catch { return null; } }
  function saveDraft(d) { try { sessionStorage.setItem(draftKey(C.id), JSON.stringify(d)); } catch { /* */ } }
  function clearDraft() { try { sessionStorage.removeItem(draftKey(C.id)); } catch { /* */ } }
  function openReject() { C.rejectOpen = true; renderActions(); }
  function renderReject(box) {
    const d = readDraft(C.id) || { r: "", note: "" };
    box.innerHTML = `<form class="reject-panel" id="rjForm" novalidate>
      <fieldset><legend>${esc(t("reject_reason"))}</legend>
        ${REASONS.map((r, i) => `<label class="reason"><input type="radio" name="rr" value="${r.k}" ${d.r === r.k ? "checked" : ""}><span class="n">${i + 1}</span><span>${esc(t("rr_" + r.k))}${r.train ? `<small>${esc(t("rr_train"))}</small>` : ""}</span></label>`).join("")}
      </fieldset>
      <div class="field"><label for="rjNote">${esc(t("comment"))}</label><span class="field__hint" id="rjHint">${esc(t("rj_hint"))}</span><span class="field__error" id="rjErr" hidden></span>
        <textarea id="rjNote" rows="2" aria-describedby="rjHint rjErr">${esc(d.note)}</textarea></div>
      <div class="btn-row"><button type="button" class="btn" id="rjCancel">${esc(t("cancel"))}<kbd>Esc</kbd></button>
        <button type="submit" class="btn btn--danger">${esc(t("reject"))}<kbd>Ctrl+Enter</kbd></button></div></form>`;
    const f = $("#rjForm");
    const sync = () => saveDraft({ r: (f.querySelector("input[name=rr]:checked") || {}).value || "", note: $("#rjNote").value });
    f.addEventListener("change", sync); $("#rjNote").addEventListener("input", sync);
    f.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); f.requestSubmit(); }
      else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeReject(); }
      else if (/^[1-6]$/.test(e.key) && !e.target.closest("textarea")) { e.preventDefault(); const r = f.querySelectorAll("input[name=rr]")[+e.key - 1]; r.checked = true; r.focus(); sync(); }
    });
    $("#rjCancel").onclick = closeReject;
    f.onsubmit = submitReject;
    (f.querySelector("input[name=rr]:checked") || f.querySelector("input[name=rr]")).focus();
  }
  function closeReject() { C.rejectOpen = false; clearDraft(); renderActions(); $("#rjBtn")?.focus(); }
  async function submitReject(e) {
    e.preventDefault();
    const f = $("#rjForm");
    const rk = (f.querySelector("input[name=rr]:checked") || {}).value, note = $("#rjNote").value.trim();
    const R = REASONS.find((x) => x.k === rk);
    const err = $("#rjErr");
    const msg = !R ? t("rj_need_reason") : R.needNote && !note ? t("rj_need_note") : "";
    if (msg) {
      err.hidden = false; err.textContent = msg;
      if (!R) f.querySelector("input[name=rr]").focus(); else { $("#rjNote").setAttribute("aria-invalid", "true"); $("#rjNote").focus(); }
      return;
    }
    const v = C.v;
    const full = `${I18N.lv["rr_" + rk] || rk}${note ? `: ${note}` : ""}`;
    try {
      await post({ action: "reject", note: full });
      if (R.train && has("/api/training/queue")) api("/api/training/queue", { method: "POST", body: JSON.stringify({ violation_id: v.id, reason: rk, note }) }).catch(() => {});
      clearDraft();
      C.rejectOpen = false;
      undoToast(tf("case_rejected", { uid: v.uid }), v.id);
      nextCase(v.id);
    } catch (er) { toast(er.message, "error"); }
  }

  /* ---------- tastatūra lietas skatā */
  function bindKeys() {
    VIEW_KEYS.case = (e) => {
      const k = e.key;
      if (k === "ArrowRight") { e.preventDefault(); showFrame(C.fi + 1); }
      else if (k === "ArrowLeft") { e.preventDefault(); showFrame(C.fi - 1); }
      else if (k === " ") { const vd = $("#stage video"); if (vd) { e.preventDefault(); if (vd.paused) vd.play(); else vd.pause(); } }
      else if (k === "z" || k === "Z") { e.preventDefault(); toggleLoupe(); }
      else if (k === "+" || k === "=") { e.preventDefault(); setZoom(C.zoom + 1); }
      else if (k === "-") { e.preventDefault(); setZoom(C.zoom - 1); }
      else if (k === "0") { e.preventDefault(); resetLevels(); }
      else if (k === "o" || k === "O") { if (!e.repeat) { C.orig = true; applyLevels(); } e.preventDefault(); }
      else if (k === "j" || k === "J") { e.preventDefault(); go(1); }
      else if (k === "k" || k === "K") { e.preventDefault(); go(-1); }
      else if (k === "n" || k === "N") { const p = $("#plIn"); if (p && !p.readOnly) { e.preventDefault(); p.focus(); } }
      else if ((k === "a" || k === "A") && $("#apBtn")) { e.preventDefault(); approve(); }
      else if ((k === "r" || k === "R") && $("#rjBtn")) { e.preventDefault(); openReject(); }
      else if (k === "u" || k === "U") { if (toast.last && toast.last.action) { e.preventDefault(); const a = toast.last.action; toast.last.close(); a.run(); } }
      else if (k === "Escape" && !C.rejectOpen) { location.hash = "#cases"; }
    };
    const up = (e) => { if ((e.key === "o" || e.key === "O") && C.orig) { C.orig = false; applyLevels(); } };
    document.addEventListener("keyup", up);
    C.leaveKeys = () => { document.removeEventListener("keyup", up); if (C.onUp) document.removeEventListener("pointerup", C.onUp); C.leaveKeys = null; };
  }

  function onReview(ev) {
    if (S.view === "case" && ev.id === C.id && Date.now() - C.ownAction > 4000) {
      toast(t("changed_by_other"));
      route(true);
    }
    if (S.view === "cases") softReload();
  }

  window.CaseUI = { queue, open, softReload, onReview };
})();
