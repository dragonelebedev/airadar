/* AI RADAR Latvija — metroloģiskā lauka pārbaude (ātruma salīdzināšana ar atsauces ierīci).
   Vienīgā globālā vārdtelpa: window.MetrologyUI = { mount(el) }.  API: /api/metrology/*
   Dizains «Nakts maiņa»: app.css komponenti (.view__head, .toolbar, .panel, .tbl, .kpis, .field, .chip, .notice, .facts, .btn).
   Statuss = RADAR.shape forma + teksts. «Neatbilst» un «ārpus robežām» – oranžā --high kopa (sarkanais --crit tikai P1). */
(function () {
  "use strict";

  const TX = [
    ["mt_title", "Metroloģiskā lauka pārbaude", "Метрологическая полевая проверка", "Metrological field verification"],
    ["mt_intro", "Sistēmas izmērītais ātrums tiek salīdzināts ar atsauces ierīces (GNSS/LIDAR/radara) mērījumiem kontrolbraucienos. Protokols neaizstāj LNMC tipa apstiprināšanu un verificēšanu.",
      "Скорость, измеренная системой, сравнивается с эталонным прибором (GNSS/LIDAR/радар) в контрольных заездах. Протокол не заменяет утверждение типа и поверку LNMC.",
      "System speed is compared with a reference device (GNSS/LIDAR/radar) in control runs. The protocol does not replace LNMC type approval and verification."],
    ["mt_camera", "Kamera", "Камера", "Camera"],
    ["mt_all_cameras", "Visas kameras", "Все камеры", "All cameras"],
    ["mt_sessions", "Pārbaudes sesijas", "Сессии проверки", "Verification sessions"],
    ["mt_new_session", "Jauna sesija", "Новая сессия", "New session"],
    ["mt_protocols", "Protokoli", "Протоколы", "Protocols"],
    ["mt_criteria", "Pieņemšanas kritēriji", "Критерии приёмки", "Acceptance criteria"],
    ["mt_save", "Saglabāt", "Сохранить", "Save"],
    ["mt_create", "Izveidot", "Создать", "Create"],
    ["mt_cancel", "Atcelt", "Отмена", "Cancel"],
    ["mt_open", "Atvērt", "Открыть", "Open"],
    ["mt_back", "Atpakaļ", "Назад", "Back"],
    ["mt_status_open", "Atvērta", "Открыта", "Open"],
    ["mt_status_closed", "Slēgta", "Закрыта", "Closed"],
    ["mt_none", "Nav ierakstu.", "Записей нет.", "No records."],
    ["mt_f_title", "Nosaukums", "Название", "Title"],
    ["mt_f_location", "Vieta", "Место", "Location"],
    ["mt_f_ref_device", "Atsauces ierīce", "Эталонный прибор", "Reference device"],
    ["mt_f_ref_serial", "Sērijas Nr.", "Серийный №", "Serial No."],
    ["mt_f_ref_cert", "Kalibrācijas sertifikāts", "Сертификат калибровки", "Calibration certificate"],
    ["mt_f_operator", "Pārbaudi veic", "Проверку проводит", "Operator"],
    ["mt_f_conditions", "Apstākļi (laiks, apgaismojums)", "Условия (погода, освещение)", "Conditions (weather, light)"],
    ["mt_f_notes", "Piezīmes", "Примечания", "Notes"],
    ["mt_f_offset", "Pulksteņu nobīde, s", "Смещение часов, с", "Clock offset, s"],
    ["mt_f_window", "Sasaistes logs ±, s", "Окно сопоставления ±, с", "Match window ±, s"],
    ["mt_runs", "Kontrolbraucieni", "Контрольные заезды", "Control runs"],
    ["mt_time", "Laiks", "Время", "Time"],
    ["mt_ref", "Atsauce, km/h", "Эталон, км/ч", "Reference, km/h"],
    ["mt_meas", "Mērīts, km/h", "Измерено, км/ч", "Measured, km/h"],
    ["mt_err", "Kļūda, km/h", "Ошибка, км/ч", "Error, km/h"],
    ["mt_tol", "Robeža", "Допуск", "Tolerance"],
    ["mt_charge", "Inkrimin.", "Вменяемая", "Chargeable"],
    ["mt_lane", "Josla", "Полоса", "Lane"],
    ["mt_plate", "Numurs (neobligāti)", "Номер (необязательно)", "Plate (optional)"],
    ["mt_note", "Piezīme", "Примечание", "Note"],
    ["mt_source", "Avots", "Источник", "Source"],
    ["mt_add_run", "Pievienot braucienu", "Добавить заезд", "Add run"],
    ["mt_now", "Tagad", "Сейчас", "Now"],
    ["mt_csv", "Importēt CSV", "Импорт CSV", "Import CSV"],
    ["mt_csv_hint", "Kolonnas: timestamp, speed_kmh[, lane, plate, note]. Laiks ISO 8601, 'dd.mm.gggg HH:MM:SS' (Rīgas laiks) vai Unix sekundes. Atdalītājs , ; vai TAB.",
      "Колонки: timestamp, speed_kmh[, lane, plate, note]. Время ISO 8601, 'дд.мм.гггг ЧЧ:ММ:СС' (время Риги) или Unix-секунды. Разделитель , ; или TAB.",
      "Columns: timestamp, speed_kmh[, lane, plate, note]. Time ISO 8601, 'dd.mm.yyyy HH:MM:SS' (Riga time) or Unix seconds. Separator , ; or TAB."],
    ["mt_csv_file", "Izvēlēties failu…", "Выбрать файл…", "Choose file…"],
    ["mt_import", "Importēt", "Импортировать", "Import"],
    ["mt_added", "Pievienoti braucieni: {n}", "Добавлено заездов: {n}", "Runs added: {n}"],
    ["mt_errors", "Kļūdas: {n}", "Ошибок: {n}", "Errors: {n}"],
    ["mt_delete", "Dzēst", "Удалить", "Delete"],
    ["mt_evaluate", "Novērtēt", "Оценить", "Evaluate"],
    ["mt_generate", "Izveidot parakstītu protokolu", "Создать подписанный протокол", "Create signed protocol"],
    ["mt_generate_confirm", "Pēc protokola izveides sesija tiks slēgta un braucienus mainīt vairs nevarēs. Turpināt?",
      "После создания протокола сессия будет закрыта, заезды изменить будет нельзя. Продолжить?",
      "After the protocol is created the session is locked and runs can no longer be changed. Continue?"],
    ["mt_result", "Rezultāts", "Результат", "Result"],
    ["mt_pass", "Atbilst", "Соответствует", "Pass"],
    ["mt_fail", "Neatbilst", "Не соответствует", "Fail"],
    ["mt_n_runs", "Braucieni", "Заезды", "Runs"],
    ["mt_n_used", "Izmantoti", "Использовано", "Used"],
    ["mt_mean", "Vidējā nobīde", "Среднее смещение", "Mean bias"],
    ["mt_std", "Standartnovirze", "Ст. отклонение", "Std deviation"],
    ["mt_maxabs", "Maks. |kļūda|", "Макс. |ошибка|", "Max |error|"],
    ["mt_rmse", "RMSE", "RMSE", "RMSE"],
    ["mt_within", "Robežās", "В допуске", "Within tolerance"],
    ["mt_overcharge", "Inkrimin. > atsauce", "Вменяемая > эталона", "Chargeable > reference"],
    ["mt_ci", "95 % TI vidējai", "95 % ДИ среднего", "95 % CI of mean"],
    ["mt_match_rate", "Sasaistīti", "Сопоставлено", "Matched"],
    ["mt_ambiguous", "Neviennozīmīgi", "Неоднозначные", "Ambiguous"],
    ["mt_unmatched", "Nesasaistīti", "Несопоставленные", "Unmatched"],
    ["mt_rejected", "Ierīces noraidīti", "Отклонены прибором", "Rejected by device"],
    ["mt_st_matched", "Sasaistīts", "Сопоставлен", "Matched"],
    ["mt_st_no_match", "Nav caurbrauciena", "Нет проезда", "No passage"],
    ["mt_st_ambiguous", "Neviennozīmīgs", "Неоднозначно", "Ambiguous"],
    ["mt_st_rejected_by_device", "Ierīce noraidīja", "Отклонён прибором", "Rejected by device"],
    ["mt_out_of_tol", "Ārpus robežām", "Вне допуска", "Out of tolerance"],
    ["mt_chk_min_runs", "Izmantoto braucienu skaits", "Число использованных заездов", "Runs used"],
    ["mt_chk_min_match_rate", "Sasaistīto daļa", "Доля сопоставленных", "Match rate"],
    ["mt_chk_share_within_min", "Daļa robežās", "Доля в допуске", "Share within tolerance"],
    ["mt_chk_mean_bias_max_kmh", "|Vidējā nobīde|, km/h", "|Среднее смещение|, км/ч", "|Mean bias|, km/h"],
    ["mt_chk_max_abs_error_max_kmh", "Maks. |kļūda|, km/h", "Макс. |ошибка|, км/ч", "Max |error|, km/h"],
    ["mt_chk_overcharge_max", "Inkriminējamais > atsauces", "Вменяемая > эталона", "Chargeable > reference"],
    ["mt_ok", "Atbilst", "Соответствует", "Pass"],
    ["mt_nok", "Neatbilst", "Не соответствует", "Fail"],
    ["mt_chart", "Kļūda pret atsauces ātrumu (svītrlīnija – pieļaujamā kļūda)", "Ошибка в зависимости от эталонной скорости (пунктир – допуск)",
      "Error vs reference speed (dashed – tolerance)"],
    ["mt_pdf", "PDF", "PDF", "PDF"],
    ["mt_json", "JSON", "JSON", "JSON"],
    ["mt_verify", "Pārbaudīt integritāti", "Проверить целостность", "Verify integrity"],
    ["mt_verified_ok", "Protokols nav mainīts, paraksts derīgs", "Протокол не изменён, подпись действительна", "Protocol unaltered, signature valid"],
    ["mt_verified_bad", "Integritātes pārbaude neizdevās", "Проверка целостности не пройдена", "Integrity check failed"],
    ["mt_c_tol_abs_kmh", "Pieļaujamā kļūda līdz robežātrumam, km/h", "Допуск до порога, км/ч", "Tolerance below switch, km/h"],
    ["mt_c_tol_pct", "Pieļaujamā kļūda virs robežātruma, %", "Допуск выше порога, %", "Tolerance above switch, %"],
    ["mt_c_tol_switch_kmh", "Robežātrums, km/h", "Пороговая скорость, км/ч", "Switch speed, km/h"],
    ["mt_c_min_runs", "Min. braucienu skaits", "Мин. число заездов", "Min. runs"],
    ["mt_c_min_match_rate", "Min. sasaistīto daļa (0–1)", "Мин. доля сопоставленных (0–1)", "Min. match rate (0–1)"],
    ["mt_c_share_within_min", "Min. daļa robežās (0–1)", "Мин. доля в допуске (0–1)", "Min. share within (0–1)"],
    ["mt_c_mean_bias_max_kmh", "Maks. |vidējā nobīde|, km/h", "Макс. |среднее смещение|, км/ч", "Max |mean bias|, km/h"],
    ["mt_c_max_abs_error_max_kmh", "Maks. |kļūda|, km/h (tukšs – nepārbauda)", "Макс. |ошибка|, км/ч (пусто – не проверять)", "Max |error|, km/h (blank – off)"],
    ["mt_c_overcharge_max", "Pieļaujamie pārsodīšanas gadījumi", "Допустимые случаи завышения", "Allowed overcharge cases"],
    ["mt_c_require_valid", "Tikai ticamības pārbaudi izgājuši mērījumi", "Только прошедшие проверку достоверности", "Only plausibility-passed measurements"],
    ["mt_admin_only", "Kritērijus maina tikai administrators.", "Критерии меняет только администратор.", "Only an administrator can change criteria."],
    ["mt_saved", "Saglabāts", "Сохранено", "Saved"],
    ["mt_created_by", "Izveidoja", "Создал", "Created by"],
    ["mt_passage_src", "Caurbraucienu avots", "Источник проездов", "Passage source"],
    ["mt_no_hook", "Izmantota 'passages' tabula (bez ticamības pazīmes). Pieslēdziet metroloģijas āķi kamerā.",
      "Используется таблица 'passages' (без признака достоверности). Подключите метрологический хук в камере.",
      "Using the 'passages' table (no validity flag). Connect the metrology hook in the camera."],
    ["mt_read_only", "Sesija ir slēgta – tikai lasīšanai.", "Сессия закрыта – только чтение.", "Session is locked – read only."],
    // «Nakts maiņa» papildinājumi
    ["mt_loading", "Ielādē…", "Загрузка…", "Loading…"],
    ["mt_err_load", "Neizdevās ielādēt", "Не удалось загрузить", "Could not load"],
    ["mt_u_kmh", "km/h", "км/ч", "km/h"],
    ["mt_status", "Statuss", "Статус", "Status"],
    ["mt_actions", "Darbības", "Действия", "Actions"],
    ["mt_details", "Sesijas dati", "Данные сессии", "Session details"],
    ["mt_rows", "Braucienu salīdzinājums", "Сопоставление заездов", "Run comparison"],
    ["mt_ref_runs", "Atsauces mērījumi", "Эталонные измерения", "Reference measurements"],
    ["mt_has_plate", "ar numuru", "с номером", "with plate"],
    ["mt_csv_text", "CSV saturs", "Содержимое CSV", "CSV content"],
    ["mt_col_check", "Pārbaude", "Проверка", "Check"],
    ["mt_col_value", "Vērtība", "Значение", "Value"],
    ["mt_col_limit", "Robežvērtība", "Предел", "Limit"],
  ];
  const ADD = { lv: {}, ru: {}, en: {} };
  TX.forEach(([k, lv, ru, en]) => { ADD.lv[k] = lv; ADD.ru[k] = ru || lv; ADD.en[k] = en || lv; });
  if (window.I18N) {
    Object.assign(I18N.lv, ADD.lv);
    Object.assign(I18N.ru = I18N.ru || {}, ADD.ru);
    Object.assign(I18N.en = I18N.en || {}, ADD.en);
    // Navigācijas etiķete – tikai, ja i18n.js to vēl nedefinē
    const NAV = { lv: "Metroloģija", ru: "Метрология", en: "Metrology" };
    Object.keys(NAV).forEach((l) => { if (I18N[l] && !I18N[l].nav_metrology) I18N[l].nav_metrology = NAV[l]; });
  }

  const R = () => window.RADAR || {};
  const T = (k, p) => {
    let s = (R().t ? R().t(k) : (ADD.lv[k] || k));
    if (p) s = s.replace(/\{(\w+)\}/g, (_, x) => (p[x] === undefined || p[x] === null ? "" : String(p[x])));
    return s;
  };
  const E = (s) => (R().esc ? R().esc(s) : String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])));
  const api = (p, o) => R().api(p, o);
  const toast = (m) => (R().toast ? R().toast(m) : console.log(m));
  const role = () => ((R().S || {}).me || {}).role || "";
  const canEdit = () => ["supervisor", "admin"].includes(role());
  const isAdmin = () => role() === "admin";
  const lang = () => { try { return LANG; } catch { return "lv"; } };   // eslint-disable-line no-undef
  const loc = () => (lang() === "en" ? "en-GB" : lang() === "ru" ? "ru-RU" : "lv-LV");
  const fmtTs = (ts) => (!ts ? "—" : R().fmtTime ? R().fmtTime(ts) : new Date(ts * 1000).toLocaleString(loc(), { timeZone: "Europe/Riga" }));
  const MINUS = "−";
  // skaitlis pēc valodas (lv: komats), īstā mīnusa zīme; «+» tikai nenulles vērtībai
  const num = (v, d = 2, sign = false) => {
    if (v === null || v === undefined || v === "" || Number.isNaN(Number(v))) return "—";
    const n = Number(v);
    const a = R().fmtNum ? R().fmtNum(Math.abs(n), d) : Math.abs(n).toFixed(d);
    const nz = /[1-9]/.test(a);
    return (nz && n < 0 ? MINUS : nz && sign && n > 0 ? "+" : "") + a;
  };
  // līdz d zīmēm aiz komata bez liekām nullēm (pārbaužu vērtības un robežas); ne-skaitli parāda kā tekstu
  const numMax = (v, d = 4) => {
    if (typeof v !== "number" || Number.isNaN(v)) return E(v ?? "—");
    const a = Math.abs(v).toLocaleString(loc(), { maximumFractionDigits: d });
    return (v < 0 && /[1-9]/.test(a) ? MINUS : "") + a;
  };
  const kmh = () => T("mt_u_kmh");
  const errMsg = (e) => (e && e.message) || String(e);
  const rigaNow = () => {
    const p = new Intl.DateTimeFormat("lv-LV", { timeZone: "Europe/Riga", year: "numeric", month: "2-digit", day: "2-digit",
      hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false }).formatToParts(new Date());
    const g = (t) => (p.find((x) => x.type === t) || {}).value || "";
    return `${g("day")}.${g("month")}.${g("year")} ${g("hour")}:${g("minute")}:${g("second")}`;
  };
  const shp = (kind, tone, o) => (R().shape ? R().shape(kind, tone, o || {}) : "");
  const ico = (name, cls) => `<svg class="i ${cls || ""}" aria-hidden="true"><use href="/static/icons.svg#i-${name}"/></svg>`;
  const errBlock = (msg) => `<div class="notice notice--crit" role="alert">${shp("tri", "high")}<span>${E(msg)}</span></div>`;

  /* statusa čipi: forma + teksts; pildīta forma = vajag cilvēku, kontūra = apstrādāts */
  const sessChip = (status) => (status === "open"
    ? `<span class="chip chip--caut">${shp("dia", "caut")}${E(T("mt_status_open"))}</span>`
    : `<span class="chip chip--handled">${ico("lock", "i--16")}${E(T("mt_status_closed"))}</span>`);
  const passChip = (ok, kOk, kBad) => (ok
    ? `<span class="chip chip--handled">${shp("circ-check", "ok", { filled: false })}${E(T(kOk))}</span>`
    : `<span class="chip chip--high">${shp("tri", "high")}${E(T(kBad))}</span>`);
  const ROW_ST = { no_match: ["circ-dash", "off"], ambiguous: ["dia", "caut"], rejected_by_device: ["circ-x", "off"] };

  let root = null;
  const st = { cam: "", view: "list", sid: null, evalRes: null };

  /* Pārzīmē saknes saturu. Ja fokuss bija saknē (piem., maršrutētāja fokusētajā h1 vai nospiestā pogā),
     to pārceļ uz norādīto elementu vai jauno h1, lai tas nepazustu uz <body>. */
  function paint(html, focusSel) {
    const ae = document.activeElement;
    const had = !!(ae && ae !== root && root.contains(ae));
    root.innerHTML = html;
    if (!had && !focusSel) return;
    const el = (focusSel && root.querySelector(focusSel)) || root.querySelector("h1");
    if (!el) return;
    if (el.tagName === "H1" || el.tagName === "H2") el.tabIndex = -1;
    el.focus({ preventScroll: !focusSel });
  }
  const head = (inner) => `<div class="view__head">${inner}</div>`;
  const loadingShell = () => `${head(`<h1>${E(T("mt_title"))}</h1>`)}<p class="loading-text" aria-busy="true">${E(T("mt_loading"))}</p>`;

  // ================================================================== saraksts
  async function renderList(focusSel) {
    st.view = "list";
    const cams = (R().S || {}).cams || [];
    const q = st.cam ? `?camera_id=${encodeURIComponent(st.cam)}` : "";
    if (!root.querySelector(".view__head")) paint(loadingShell());
    let sessions = [], protocols = [], crit = null;
    try {
      [sessions, protocols, crit] = await Promise.all([
        api(`/api/metrology/sessions${q}`).then((r) => r.items),
        api(`/api/metrology/protocols${q}`).then((r) => r.items),
        api("/api/metrology/criteria"),
      ]);
    } catch (e) { paint(`${head(`<h1>${E(T("mt_title"))}</h1>`)}${errBlock(`${T("mt_err_load")}: ${errMsg(e)}`)}`); return; }
    paint(`
      ${head(`<h1>${E(T("mt_title"))}</h1>
        <div class="toolbar"><div class="field"><label for="mtCam">${E(T("mt_camera"))}</label>
          <select id="mtCam" data-k="cam"><option value="">${E(T("mt_all_cameras"))}</option>
            ${cams.map((c) => `<option value="${E(c.id)}" ${c.id === st.cam ? "selected" : ""}>${E(c.name || c.id)}</option>`).join("")}
          </select></div></div>`)}
      <p class="mt-intro">${E(T("mt_intro"))}</p>
      <div class="mt-grid">
        <section class="panel panel--flush mt-panel" aria-labelledby="mtHSess">
          <div class="panel__head"><h2 id="mtHSess">${E(T("mt_sessions"))}</h2>
            ${canEdit() ? `<button type="button" class="btn btn--sm btn--primary" data-act="new" aria-expanded="false" aria-controls="mtNewForm">${ico("plus", "i--16")}${E(T("mt_new_session"))}</button>` : ""}</div>
          <div data-k="newform" id="mtNewForm"></div>
          ${sessions.length ? `<div class="tbl-wrap"><table class="tbl"><thead><tr><th>${E(T("mt_f_title"))}</th><th>${E(T("mt_camera"))}</th>
            <th>${E(T("mt_time"))}</th><th class="num">${E(T("mt_n_runs"))}</th><th>${E(T("mt_status"))}</th><th><span class="sr-only">${E(T("mt_actions"))}</span></th></tr></thead><tbody>
            ${sessions.map((s) => `<tr><td class="wrap">${E(s.title || s.id)}</td><td>${E(s.camera_id)}</td><td class="num">${E(fmtTs(s.created_at))}</td>
              <td class="num">${num(s.n_runs, 0)}</td>
              <td>${sessChip(s.status)}</td>
              <td class="td-actions"><button type="button" class="btn btn--sm" data-open="${E(s.id)}">${E(T("mt_open"))}</button></td></tr>`).join("")}
            </tbody></table></div>` : `<p class="empty mt-empty">${E(T("mt_none"))}</p>`}
        </section>
        <section class="panel panel--flush mt-panel" aria-labelledby="mtHProt">
          <div class="panel__head"><h2 id="mtHProt">${E(T("mt_protocols"))}</h2></div>
          ${protocols.length ? `<div class="tbl-wrap"><table class="tbl"><thead><tr><th>ID</th><th>${E(T("mt_camera"))}</th><th>${E(T("mt_time"))}</th>
            <th>${E(T("mt_result"))}</th><th><span class="sr-only">${E(T("mt_actions"))}</span></th></tr></thead><tbody>
            ${protocols.map((p) => `<tr><td class="mt-id">${E(p.id)}</td><td>${E(p.camera_id)}</td><td class="num">${E(fmtTs(p.created_at))}</td>
              <td>${passChip(p.passed, "mt_pass", "mt_fail")}</td>
              <td class="td-actions"><a class="btn btn--sm" href="/api/metrology/protocols/${encodeURIComponent(p.id)}/pdf" target="_blank" rel="noopener">${ico("pdf", "i--16")}${E(T("mt_pdf"))}</a>
                <a class="btn btn--sm btn--ghost" href="/api/metrology/protocols/${encodeURIComponent(p.id)}/json" target="_blank" rel="noopener">${ico("download", "i--16")}${E(T("mt_json"))}</a>
                <button type="button" class="btn btn--sm btn--ghost" data-verify="${E(p.id)}">${E(T("mt_verify"))}</button></td></tr>`).join("")}
            </tbody></table></div>` : `<p class="empty mt-empty">${E(T("mt_none"))}</p>`}
        </section>
        <section class="panel mt-panel" aria-labelledby="mtHCrit">${criteriaForm(crit)}</section>
      </div>`, focusSel);
    root.querySelector("[data-k=cam]").onchange = (ev) => { st.cam = ev.target.value; renderList("[data-k=cam]"); };
    const nb = root.querySelector("[data-act=new]");
    if (nb) nb.onclick = () => newForm(root.querySelector("[data-k=newform]"), cams);
    root.querySelectorAll("[data-open]").forEach((b) => { b.onclick = () => openSession(b.dataset.open, "h1"); });
    root.querySelectorAll("[data-verify]").forEach((b) => { b.onclick = () => verifyProtocol(b.dataset.verify); });
    const cf = root.querySelector("[data-k=critform]");
    if (cf) cf.onsubmit = (ev) => { ev.preventDefault(); saveCriteria(cf); };
  }

  const CRIT_KEYS = ["tol_abs_kmh", "tol_pct", "tol_switch_kmh", "min_runs", "min_match_rate", "share_within_min",
    "mean_bias_max_kmh", "max_abs_error_max_kmh", "overcharge_max"];

  function criteriaForm(c) {
    const cr = (c && c.criteria) || {};
    const dis = isAdmin() ? "" : "disabled";
    return `<h2 id="mtHCrit">${E(T("mt_criteria"))}</h2>
      ${isAdmin() ? "" : `<p class="hint mt-lockhint">${ico("lock", "i--16")}<span>${E(T("mt_admin_only"))}</span></p>`}
      <form data-k="critform" class="mt-form mt-critform">
        ${CRIT_KEYS.map((k) => `<div class="field"><label for="mtC_${k}">${E(T("mt_c_" + k))}</label>
          <input id="mtC_${k}" class="input-num" type="number" inputmode="decimal" step="any" name="${k}" value="${E(cr[k] ?? "")}" ${dis}></div>`).join("")}
        <label class="check mt-span"><input type="checkbox" name="require_valid" ${cr.require_valid ? "checked" : ""} ${dis}><span>${E(T("mt_c_require_valid"))}</span></label>
        ${isAdmin() ? `<div class="btn-row mt-span"><button class="btn btn--primary" type="submit">${E(T("mt_save"))}</button></div>` : ""}
      </form>`;
  }

  async function saveCriteria(form) {
    const out = {};
    CRIT_KEYS.forEach((k) => {
      const v = form.elements[k].value.trim();
      out[k] = v === "" ? (k === "max_abs_error_max_kmh" ? null : undefined) : Number(v);
      if (out[k] === undefined) delete out[k];
    });
    out.require_valid = form.elements.require_valid.checked;
    try { await api("/api/metrology/criteria", { method: "PUT", body: JSON.stringify({ criteria: out }) }); toast(T("mt_saved")); }
    catch (e) { toast(errMsg(e)); }
  }

  const META = [["title", "mt_f_title"], ["location", "mt_f_location"], ["reference_device", "mt_f_ref_device"],
    ["reference_serial", "mt_f_ref_serial"], ["reference_cert", "mt_f_ref_cert"], ["operator", "mt_f_operator"],
    ["conditions", "mt_f_conditions"], ["notes", "mt_f_notes"]];

  function newForm(box, cams) {
    box.innerHTML = `<form class="mt-form mt-newform">
        <div class="field"><label for="mtN_camera_id">${E(T("mt_camera"))}</label><select id="mtN_camera_id" name="camera_id" required>
          ${cams.map((c) => `<option value="${E(c.id)}" ${c.id === st.cam ? "selected" : ""}>${E(c.name || c.id)}</option>`).join("")}</select></div>
        ${META.map(([k, l]) => `<div class="field"><label for="mtN_${k}">${E(T(l))}</label><input id="mtN_${k}" name="${k}" maxlength="300"></div>`).join("")}
        <div class="field"><label for="mtN_clock_offset_s">${E(T("mt_f_offset"))}</label><input id="mtN_clock_offset_s" class="input-num" type="number" inputmode="decimal" step="0.01" name="clock_offset_s" value="0"></div>
        <div class="field"><label for="mtN_match_window_s">${E(T("mt_f_window"))}</label><input id="mtN_match_window_s" class="input-num" type="number" inputmode="decimal" step="0.1" min="0.1" max="30" name="match_window_s" value="2"></div>
        <div class="btn-row mt-span"><button class="btn btn--primary" type="submit">${E(T("mt_create"))}</button>
          <button class="btn" type="button" data-act="cancel">${E(T("mt_cancel"))}</button></div>
      </form>`;
    const f = box.querySelector("form");
    const nb = root.querySelector("[data-act=new]");
    if (nb) nb.setAttribute("aria-expanded", "true");
    f.querySelector("[data-act=cancel]").onclick = () => {
      box.innerHTML = "";
      if (nb) { nb.setAttribute("aria-expanded", "false"); nb.focus(); }
    };
    f.onsubmit = async (ev) => {
      ev.preventDefault();
      const body = { camera_id: f.elements.camera_id.value };
      META.forEach(([k]) => { const v = f.elements[k].value.trim(); if (v) body[k] = v; });
      body.clock_offset_s = Number(f.elements.clock_offset_s.value || 0);
      body.match_window_s = Number(f.elements.match_window_s.value || 2);
      try { const s = await api("/api/metrology/sessions", { method: "POST", body: JSON.stringify(body) }); openSession(s.id, "h1"); }
      catch (e) { toast(errMsg(e)); }
    };
    const first = f.querySelector("select, input");
    if (first) first.focus();
  }

  async function verifyProtocol(pid) {
    try {
      const r = await api(`/api/metrology/protocols/${encodeURIComponent(pid)}/verify`);
      toast(r.ok ? T("mt_verified_ok") : `${T("mt_verified_bad")}: ${(r.problems || []).join("; ")}`);
    } catch (e) { toast(errMsg(e)); }
  }

  // apstiprinājums pirms sesijas slēgšanas: window.Dialogs, ja pieejams, citādi pārlūka confirm()
  async function confirmGenerate() {
    const D = window.Dialogs;
    if (D && D.confirmDialog) {
      return D.confirmDialog({ title: T("mt_generate"), body: T("mt_generate_confirm"), confirmLabel: T("mt_generate"), cancelLabel: T("mt_cancel") });
    }
    return window.confirm(T("mt_generate_confirm"));
  }

  // ================================================================== sesija
  async function openSession(sid, focusSel) {
    st.view = "session"; st.sid = sid; st.evalRes = null;
    let s;
    try { s = await api(`/api/metrology/sessions/${encodeURIComponent(sid)}`); }
    catch (e) { toast(errMsg(e)); return renderList(focusSel); }
    const open = s.status === "open" && canEdit();
    const dis = open ? "" : "disabled";
    paint(`
      ${head(`<button type="button" class="btn btn--ghost mt-back" data-act="back">${ico("chevron-left")}${E(T("mt_back"))}</button>
        <h1>${E(s.title || s.id)}</h1>
        ${sessChip(s.status)}
        ${s.protocol_id ? `<a class="btn btn--sm" href="/api/metrology/protocols/${encodeURIComponent(s.protocol_id)}/pdf" target="_blank" rel="noopener">${ico("pdf", "i--16")}${E(T("mt_pdf"))} <span class="mt-id">${E(s.protocol_id)}</span></a>` : ""}`)}
      ${s.status !== "open" ? `<div class="notice notice--info">${ico("lock")}<span>${E(T("mt_read_only"))}</span></div>` : ""}
      <div class="mt-grid">
        <section class="panel mt-panel" aria-labelledby="mtHDet">
          <h2 id="mtHDet">${E(T("mt_details"))}</h2>
          <dl class="facts mt-facts">
            <dt>${E(T("mt_camera"))}</dt><dd>${E(s.camera_id)}</dd>
            ${META.slice(1).map(([k, l]) => `<dt>${E(T(l))}</dt><dd>${E(s[k] || "—")}</dd>`).join("")}
            <dt>${E(T("mt_created_by"))}</dt><dd>${E(s.created_by || "—")}</dd>
            <dt>${E(T("mt_time"))}</dt><dd class="mt-numv">${E(fmtTs(s.created_at))}</dd>
          </dl>
          <form class="mt-form mt-tune" data-k="tune">
            <div class="field"><label for="mtT_off">${E(T("mt_f_offset"))}</label><input id="mtT_off" class="input-num" type="number" inputmode="decimal" step="0.01" name="clock_offset_s" value="${E(s.clock_offset_s ?? 0)}" ${dis}></div>
            <div class="field"><label for="mtT_win">${E(T("mt_f_window"))}</label><input id="mtT_win" class="input-num" type="number" inputmode="decimal" step="0.1" min="0.1" max="30" name="match_window_s" value="${E(s.match_window_s ?? 2)}" ${dis}></div>
            ${open ? `<button class="btn" type="submit">${E(T("mt_save"))}</button>` : ""}
          </form>
        </section>
        ${open ? `<section class="panel mt-panel" aria-labelledby="mtHAdd">
          <h2 id="mtHAdd">${E(T("mt_add_run"))}</h2>
          <form class="mt-form mt-runform" data-k="run">
            <div class="field mt-span"><label for="mtR_ts">${E(T("mt_time"))}</label>
              <div class="mt-row"><input id="mtR_ts" class="input-num" name="ts" required placeholder="dd.mm.gggg HH:MM:SS" autocomplete="off">
                <button class="btn" type="button" data-act="now">${E(T("mt_now"))}</button></div></div>
            <div class="field"><label for="mtR_ref">${E(T("mt_ref"))}</label><input id="mtR_ref" class="input-num" type="number" inputmode="decimal" step="0.01" min="1" max="350" name="ref_kmh" required></div>
            <div class="field"><label for="mtR_lane">${E(T("mt_lane"))}</label><input id="mtR_lane" name="lane" maxlength="20"></div>
            <div class="field"><label for="mtR_plate">${E(T("mt_plate"))}</label><input id="mtR_plate" name="plate" maxlength="12" autocomplete="off" autocapitalize="characters" spellcheck="false"></div>
            <div class="field"><label for="mtR_note">${E(T("mt_note"))}</label><input id="mtR_note" name="note" maxlength="200"></div>
            <div class="btn-row mt-span"><button class="btn btn--primary" type="submit">${ico("plus", "i--16")}${E(T("mt_add_run"))}</button></div>
          </form>
          <h3 class="mt-sub">${E(T("mt_csv"))}</h3>
          <p class="hint" id="mtCsvHint">${E(T("mt_csv_hint"))}</p>
          <div class="field"><label for="mtCsvFile">${E(T("mt_csv_file"))}</label><input id="mtCsvFile" class="mt-file" type="file" accept=".csv,text/csv,text/plain" data-k="file"></div>
          <div class="field"><label for="mtCsvText">${E(T("mt_csv_text"))}</label>
            <textarea id="mtCsvText" data-k="csv" rows="5" class="mt-csv" aria-describedby="mtCsvHint" spellcheck="false" placeholder="timestamp;speed_kmh;lane&#10;02.10.2026 10:15:03.250;61,4;1"></textarea></div>
          <div class="btn-row"><button type="button" class="btn" data-act="import">${E(T("mt_import"))}</button></div>
          <div data-k="csvres" aria-live="polite"></div>
        </section>` : ""}
      </div>
      <section class="panel mt-panel mt-runs" aria-labelledby="mtHRuns">
        <div class="panel__head"><h2 id="mtHRuns">${E(T("mt_runs"))} <span class="mt-count">${num(s.runs.length, 0)}</span></h2>
          <div class="btn-row"><button type="button" class="btn" data-act="eval">${E(T("mt_evaluate"))}</button>
          ${open ? `<button type="button" class="btn btn--primary" data-act="proto">${E(T("mt_generate"))}</button>` : ""}</div></div>
        <div data-k="eval" class="mt-eval" aria-live="polite"></div>
        <div data-k="runs">${runsTable(s.runs, open)}</div>
      </section>`, focusSel);
    root.querySelector("[data-act=back]").onclick = () => renderList("h1");
    const tune = root.querySelector("[data-k=tune]");
    tune.onsubmit = async (ev) => {
      ev.preventDefault();
      try {
        await api(`/api/metrology/sessions/${encodeURIComponent(sid)}`, { method: "PATCH", body: JSON.stringify({
          clock_offset_s: Number(tune.elements.clock_offset_s.value || 0), match_window_s: Number(tune.elements.match_window_s.value || 2) }) });
        toast(T("mt_saved")); evaluate();
      } catch (e) { toast(errMsg(e)); }
    };
    const rf = root.querySelector("[data-k=run]");
    if (rf) {
      rf.querySelector("[data-act=now]").onclick = () => { rf.elements.ts.value = rigaNow(); };
      rf.onsubmit = async (ev) => {
        ev.preventDefault();
        const run = { ts: rf.elements.ts.value.trim(), ref_kmh: Number(String(rf.elements.ref_kmh.value).replace(",", ".")) };
        ["lane", "plate", "note"].forEach((k) => { const v = rf.elements[k].value.trim(); if (v) run[k] = v; });
        try {
          await api(`/api/metrology/sessions/${encodeURIComponent(sid)}/runs`, { method: "POST", body: JSON.stringify({ runs: [run] }) });
          toast(T("mt_added", { n: 1 })); openSession(sid, "#mtR_ts");
        } catch (e) { toast(errMsg(e)); }
      };
      const fileIn = root.querySelector("[data-k=file]");
      fileIn.onchange = () => {
        const f = fileIn.files && fileIn.files[0];
        if (!f) return;
        if (f.size > 2000000) { toast("CSV > 2 MB"); return; }
        const rd = new FileReader();
        rd.onload = () => { root.querySelector("[data-k=csv]").value = String(rd.result || ""); };
        rd.readAsText(f);
      };
      root.querySelector("[data-act=import]").onclick = async () => {
        const csv = root.querySelector("[data-k=csv]").value;
        if (!csv.trim()) return;
        const box = root.querySelector("[data-k=csvres]");
        try {
          const r = await api(`/api/metrology/sessions/${encodeURIComponent(sid)}/runs/csv`, { method: "POST", body: JSON.stringify({ csv }) });
          toast(T("mt_added", { n: r.added }));
          if (r.n_errors) {
            box.innerHTML = `<div class="notice notice--crit mt-csverr" role="alert">${shp("tri", "high")}<div><b>${E(T("mt_errors", { n: r.n_errors }))}</b>
              <ul>${r.errors.map((x) => `<li>${E(x)}</li>`).join("")}</ul></div></div>`;
          } else openSession(sid, "[data-act=import]");
        } catch (e) { box.innerHTML = errBlock(errMsg(e)); }
      };
    }
    root.querySelector("[data-act=eval]").onclick = () => evaluate();
    const pb = root.querySelector("[data-act=proto]");
    if (pb) pb.onclick = async () => {
      if (!(await confirmGenerate())) return;
      pb.disabled = true;
      try {
        const r = await api(`/api/metrology/sessions/${encodeURIComponent(sid)}/protocol`, { method: "POST" });
        toast(`${r.protocol_id}: ${T(r.passed ? "mt_pass" : "mt_fail")}`);
        openSession(sid, "h1");
      } catch (e) { toast(errMsg(e)); pb.disabled = false; }
    };
    root.querySelectorAll("[data-delrun]").forEach((b) => {
      b.onclick = async () => {
        try { await api(`/api/metrology/sessions/${encodeURIComponent(sid)}/runs/${encodeURIComponent(b.dataset.delrun)}`, { method: "DELETE" }); openSession(sid, "#mtHRuns"); }
        catch (e) { toast(errMsg(e)); }
      };
    });
    if (s.runs.length) evaluate();
  }

  function runsTable(runs, open) {
    if (!runs.length) return `<p class="empty mt-empty">${E(T("mt_none"))}</p>`;
    return `<h3 class="mt-sub">${E(T("mt_ref_runs"))}</h3>
      <div class="tbl-wrap"><table class="tbl"><thead><tr><th class="num">#</th><th>${E(T("mt_time"))}</th><th class="num">${E(T("mt_ref"))}</th>
      <th>${E(T("mt_lane"))}</th><th>${E(T("mt_source"))}</th><th>${E(T("mt_note"))}</th>${open ? `<th><span class="sr-only">${E(T("mt_actions"))}</span></th>` : ""}</tr></thead><tbody>
      ${runs.map((r, i) => `<tr><td class="num">${i + 1}</td><td class="num">${E(fmtTs(r.ts))}</td><td class="num">${num(r.ref_kmh, 1)}</td>
        <td>${E(r.lane || "")}</td><td><span class="mt-src">${E(r.source || "")}${r.has_plate ? `${ico("plate", "i--16")}<span class="sr-only">${E(T("mt_has_plate"))}</span>` : ""}</span></td>
        <td class="wrap">${E(r.note || "")}</td>
        ${open ? `<td class="td-actions"><button type="button" class="btn btn--sm btn--ghost" data-delrun="${E(r.id)}">${E(T("mt_delete"))}</button></td>` : ""}</tr>`).join("")}
      </tbody></table></div>`;
  }

  async function evaluate() {
    const box = root.querySelector("[data-k=eval]");
    if (!box) return;
    let r;
    try { r = await api(`/api/metrology/sessions/${encodeURIComponent(st.sid)}/evaluate`); }
    catch (e) { box.innerHTML = errBlock(errMsg(e)); return; }
    st.evalRes = r;
    const s = r.stats;
    const kpi = (lab, val, unit) => `<div class="kpi"><span class="kpi__label">${E(lab)}</span><span class="kpi__value">${val}${unit ? `<span class="mt-unit">${E(unit)}</span>` : ""}</span></div>`;
    const ci = s.ci95_mean_kmh;
    const out = (x) => x.status === "matched" && x.within === false;
    box.innerHTML = `
      ${r.passed
        ? `<div class="notice notice--ok mt-verdict">${shp("circ-check", "ok", { size: 20, filled: false })}<span>${E(T("mt_result"))}: <b>${E(T("mt_pass"))}</b></span></div>`
        : `<div class="notice mt-verdict mt-verdict--fail">${shp("tri", "high", { size: 20 })}<span>${E(T("mt_result"))}: <b>${E(T("mt_fail"))}</b></span></div>`}
      ${r.passage_source === "passages" ? `<div class="notice notice--caut">${shp("dia", "caut")}<span>${E(T("mt_no_hook"))}</span></div>` : ""}
      <div class="kpis kpis--sm mt-kpis">
        ${kpi(T("mt_n_runs"), num(s.n_runs, 0))}
        ${kpi(T("mt_n_used"), num(s.n_used, 0))}
        ${kpi(T("mt_match_rate"), num(100 * (s.match_rate || 0), 0), "%")}
        ${kpi(T("mt_mean"), num(s.mean_error_kmh, 2, true), kmh())}
        ${kpi(T("mt_std"), num(s.std_error_kmh), kmh())}
        ${kpi(T("mt_maxabs"), num(s.max_abs_error_kmh), kmh())}
        ${kpi(T("mt_rmse"), num(s.rmse_kmh), kmh())}
        ${kpi(T("mt_within"), s.n_used ? num(s.n_within, 0) : "—", s.n_used ? `/ ${num(s.n_used, 0)}` : "")}
        ${kpi(T("mt_overcharge"), s.n_used ? num(s.n_overcharge, 0) : "—")}
        ${kpi(T("mt_ci"), ci ? `[${num(ci[0], 2, true)}; ${num(ci[1], 2, true)}]` : "—", ci ? kmh() : "")}
      </div>
      <dl class="mt-counts">
        <div><dt>${E(T("mt_ambiguous"))}</dt><dd>${num(s.n_ambiguous, 0)}</dd></div>
        <div><dt>${E(T("mt_unmatched"))}</dt><dd>${num(s.n_unmatched, 0)}</dd></div>
        <div><dt>${E(T("mt_rejected"))}</dt><dd>${num(s.n_rejected_by_device, 0)}</dd></div>
        <div><dt>${E(T("mt_passage_src"))}</dt><dd class="mt-txt">${E(r.passage_source || "—")}</dd></div>
      </dl>
      <div class="tbl-wrap"><table class="tbl mt-checks"><caption class="sr-only">${E(T("mt_criteria"))}</caption>
        <thead><tr><th>${E(T("mt_col_check"))}</th><th class="num">${E(T("mt_col_value"))}</th><th class="num">${E(T("mt_col_limit"))}</th><th>${E(T("mt_result"))}</th></tr></thead><tbody>
        ${r.checks.map((c) => `<tr class="${c.ok ? "" : "row--high"}"><td class="wrap">${E(T("mt_chk_" + c.code))}</td><td class="num">${numMax(c.value, 4)}</td>
          <td class="num">${numMax(c.limit, 4)}</td><td>${passChip(c.ok, "mt_ok", "mt_nok")}</td></tr>`).join("")}
      </tbody></table></div>
      ${chart(r)}
      <h3 class="mt-sub">${E(T("mt_rows"))}</h3>
      <div class="tbl-wrap"><table class="tbl mt-rows"><thead><tr><th class="num">#</th><th>${E(T("mt_time"))}</th><th class="num">${E(T("mt_ref"))}</th>
        <th class="num">${E(T("mt_meas"))}</th><th class="num">${E(T("mt_err"))}</th><th class="num">${E(T("mt_tol"))}</th>
        <th class="num">${E(T("mt_charge"))}</th><th>${E(T("mt_status"))}</th></tr></thead><tbody>
        ${r.rows.map((x, i) => `<tr class="${out(x) ? "row--high" : ""}"><td class="num">${i + 1}</td><td class="num">${E(fmtTs(x.ts))}</td>
          <td class="num">${num(x.ref_kmh, 1)}</td><td class="num">${num(x.measured_kmh, 1)}</td>
          <td class="num">${num(x.error_kmh, 2, true)}</td><td class="num">${x.tol_kmh != null ? "±" + num(x.tol_kmh) : "—"}</td>
          <td class="num">${numMax(x.chargeable_kmh, 2)}</td>
          <td>${rowStatus(x)}</td></tr>`).join("")}
      </tbody></table></div>`;
  }

  function rowStatus(x) {
    if (x.status === "matched") {
      return x.within === false
        ? `<span class="mt-rst">${shp("tri", "high")}<span>${E(T("mt_st_matched"))}<br><b>${E(T("mt_out_of_tol"))}</b></span></span>`
        : `<span class="mt-rst">${shp("circ-check", "ok", { filled: false })}<span>${E(T("mt_st_matched"))}</span></span>`;
    }
    const d = ROW_ST[x.status] || ["circ", "ink2"];
    return `<span class="mt-rst">${shp(d[0], d[1], { filled: d[0] === "dia" })}<span>${E(T("mt_st_" + x.status))}</span></span>`;
  }

  /* kļūdas izkliede: robežās – aplis (--viz-1), ārpus – trijstūris (--high-icon); pielaide – pārtraukta līnija */
  function chart(r) {
    const pts = r.rows.filter((x) => x.status === "matched" && x.error_kmh != null);
    if (!pts.length) return "";
    const c = r.criteria;
    const tol = (v) => (v <= c.tol_switch_kmh ? c.tol_abs_kmh : v * c.tol_pct / 100);
    let vmin = Math.min(...pts.map((p) => p.ref_kmh)), vmax = Math.max(...pts.map((p) => p.ref_kmh));
    if (vmax - vmin < 10) { vmin -= 5; vmax += 5; }
    const emax = 1.25 * Math.max(...pts.map((p) => Math.abs(p.error_kmh)), tol(vmin), tol(vmax));
    /* viewBox platums ≈ faktiskais platums, lai asu teksts tālrunī nesaruktu; malās neliela atkāpe, lai punkti neguļ uz ass */
    const W = Math.round(Math.min(760, Math.max(320, root && root.clientWidth ? root.clientWidth - 34 : 640))), H = 220, L = 48, B = 24, Tp = 8, Rp = 10;
    const xpad = (vmax - vmin) * 0.04, xa = vmin - xpad, xb = vmax + xpad;
    const X = (v) => L + (v - xa) / (xb - xa) * (W - L - Rp);
    const Y = (e) => Tp + (1 - (e + emax) / (2 * emax)) * (H - Tp - B);
    const band = (sg) => {
      const n = 40, a = [];
      for (let i = 0; i <= n; i++) { const v = xa + (xb - xa) * i / n; a.push(`${X(v).toFixed(1)},${Y(sg * tol(v)).toFixed(1)}`); }
      return a.join(" ");
    };
    const ticksX = [0, 1, 2, 3, 4].map((i) => vmin + (vmax - vmin) * i / 4);
    const ticksY = [-0.8, 0, 0.8].map((f) => f * emax);
    const nOk = pts.filter((p) => p.within).length, nBad = pts.length - nOk;
    const tri = (x, y) => `M${x.toFixed(1)},${(y - 5.5).toFixed(1)}L${(x + 5).toFixed(1)},${(y + 3.5).toFixed(1)}L${(x - 5).toFixed(1)},${(y + 3.5).toFixed(1)}Z`;
    const label = `${T("mt_chart")}: ${T("mt_within")} ${nOk}; ${T("mt_out_of_tol")} ${nBad}`;
    return `<figure class="mt-chart">
      <svg class="mt-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="${E(label)}">
      ${ticksY.map((e) => `<line class="mt-gridl" x1="${L}" x2="${W - Rp}" y1="${Y(e).toFixed(1)}" y2="${Y(e).toFixed(1)}"/>`).join("")}
      <rect class="mt-ax" x="${L}" y="${Tp}" width="${W - L - Rp}" height="${H - Tp - B}"/>
      <line class="mt-zero" x1="${L}" x2="${W - Rp}" y1="${Y(0)}" y2="${Y(0)}"/>
      <polyline class="mt-tolline" points="${band(1)}"/><polyline class="mt-tolline" points="${band(-1)}"/>
      ${ticksX.map((v) => `<text class="mt-tick" x="${X(v)}" y="${H - 6}" text-anchor="middle">${num(v, 0)}</text>`).join("")}
      ${ticksY.map((e) => `<text class="mt-tick" x="${L - 6}" y="${Y(e) + 4}" text-anchor="end">${num(e, 1, true)}</text>`).join("")}
      ${pts.map((p) => {
        const x = X(p.ref_kmh), y = Y(p.error_kmh);
        const tt = `<title>${num(p.ref_kmh, 1)} ${E(kmh())}: ${num(p.error_kmh, 2, true)} ${E(kmh())}</title>`;
        return p.within
          ? `<circle class="mt-pt-ok" cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="4">${tt}</circle>`
          : `<path class="mt-pt-bad" d="${tri(x, y)}">${tt}</path>`;
      }).join("")}
      </svg>
      <figcaption><span>${E(T("mt_chart"))}</span>
        <span class="mt-legend" aria-hidden="true">
          <span><svg viewBox="0 0 12 12" width="12" height="12"><circle class="mt-pt-ok" cx="6" cy="6" r="4"/></svg>${E(T("mt_within"))}</span>
          <span><svg viewBox="0 0 12 12" width="12" height="12"><path class="mt-pt-bad" d="M6,1L11,10H1Z"/></svg>${E(T("mt_out_of_tol"))}</span>
          <span><svg viewBox="0 0 20 12" width="20" height="12"><line class="mt-tolline" x1="0" y1="6" x2="20" y2="6"/></svg>${E(T("mt_tol"))}</span>
        </span></figcaption>
    </figure>`;
  }

  window.MetrologyUI = {
    mount(el) {
      if (!el) return;
      root = el;
      root.classList.add("mt-root");
      // virsraksts uzreiz (sinhroni), lai maršrutētājs var tam pārcelt fokusu, kamēr dati vēl ielādējas
      paint(loadingShell());
      if (st.view === "session" && st.sid) openSession(st.sid); else renderList();
    },
  };
})();
