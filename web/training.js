/* AI RADAR — apmācības lapa: datu kopas pārskats, iezīmēšanas darbgalds, apmācības darbi, modeļu reģistrs.
   Globālais objekts: TrainingUI = { mount(containerEl), unmount() }.
   Izmanto window.RADAR = { api, toast, t, esc, shape, fmtNum, fmtTime }, window.Dialogs, ChartsTheme un globālo Chart (Chart.js).
   Dizains «Nakts maiņa»: app.css komponenti (.view__head, .tabs, .panel, .tbl, .kpi, .field, .chip, .notice); statuss = forma + teksts. */
(function () {
  "use strict";

  const TR = {
    lv: {
      tr_title: "Apmācība", tr_tab_overview: "Datu kopa", tr_tab_label: "Iezīmēšana", tr_tab_jobs: "Apmācības darbi",
      tr_tab_models: "Modeļi", tr_tab_synth: "Sintētiskie numuri",
      tr_frames: "Kadri", tr_plates: "Numuru izgriezumi", tr_verified: "Pārbaudīti", tr_queue: "Rindā pārbaudei",
      tr_disk: "Diska izmantojums", tr_quota: "kvota", tr_collect: "Datu vākšana", tr_on: "ieslēgta", tr_off: "izslēgta",
      tr_camera: "Kamera", tr_collect_cam: "Vākt", tr_last: "Pēdējais", tr_rejected: "Noraidīti", tr_bytes: "Apjoms",
      tr_classes: "Klases (iezīmes)", tr_by_day: "Pa dienām", tr_split: "Sadale train / val", tr_reasons: "Grūto piemēru iemesli",
      tr_privacy: "Apmācības dati ir personas dati (numuri, cilvēki). Piekļuve tikai administratoram; glabāšanas termiņš",
      tr_days: "d.", tr_settings: "Iestatījumi", tr_save: "Saglabāt", tr_saved: "Saglabāts",
      tr_frame_interval: "Kadrs ik (s)", tr_quota_gb: "Kvota (GB)", tr_retention: "Glabāt nepārbaudītus (d.)",
      tr_blur: "Personu aizmiglošana", tr_blur_faces: "sejas", tr_blur_full: "viss siluets", tr_blur_none: "nē",
      tr_mode_frame: "Transportlīdzekļi (kadri)", tr_mode_plate: "Numura zīmes", tr_all_cams: "visas kameras",
      tr_none_left: "Rindā vairs nav ierakstu. Lieliski!", tr_accept: "Apstiprināt", tr_reject: "Noraidīt",
      tr_skip: "Izlaist", tr_prev: "Iepriekšējais", tr_class: "Klase", tr_add_hint: "Velciet tukšā vietā – jauns rāmis; 1–9 – klase; Del – dzēst izvēlēto rāmi; Enter – apstiprināt; → izlaist; ← atpakaļ.",
      tr_priority: "Nenoteiktība", tr_reasons_item: "Iemesli", tr_split_item: "Kopa", tr_pseudo: "pseidoiezīme",
      tr_plate_text: "Numura teksts", tr_candidates: "OCR kandidāti (klikšķis – izvēlēties)", tr_foreign: "Ārvalstu numurs",
      tr_lv_ok: "Derīgs LV formāts", tr_lv_bad: "Neatbilst LV formātam", tr_vote: "balsojums",
      tr_submitted: "Saglabāts", tr_rejected_ok: "Noraidīts", tr_boxes: "rāmji",
      tr_new_job: "Jauns darbs", tr_start: "Sākt", tr_type: "Tips", tr_status: "Statuss", tr_progress: "Progress",
      tr_created: "Izveidots", tr_user: "Lietotājs", tr_cancel: "Atcelt", tr_log: "Žurnāls", tr_result: "Rezultāts",
      tr_job_train_ocr: "LV OCR apmācība", tr_job_train_vehicle_detector: "Transportlīdzekļu detektors",
      tr_job_train_plate_detector: "Numuru detektors (YOLO11n)", tr_job_evaluate: "Novērtēšana",
      tr_job_relabel: "Pseidoiezīmju uzlabošana", tr_job_export_dataset: "Datu kopas eksports", tr_job_gpu_check: "GPU pārbaude",
      tr_st_queued: "Rindā", tr_st_running: "Darbojas", tr_st_cancelling: "Atceļ", tr_st_done: "Pabeigts",
      tr_st_failed: "Kļūda", tr_st_cancelled: "Atcelts", tr_no_jobs: "Darbu vēl nav.", tr_no_models: "Šim tipam modeļu vēl nav.", tr_no_events: "Notikumu vēl nav.",
      tr_kind_vehicle_detector: "Transportlīdzekļu detektors", tr_kind_plate_detector: "Numuru detektors",
      tr_kind_plate_ocr: "Numuru OCR", tr_active: "Aktīvs", tr_candidate: "Kandidāts", tr_retired: "Atsaukts",
      tr_promote: "Aktivizēt", tr_rollback: "Atgriezt iepriekšējo", tr_evaluate: "Novērtēt", tr_metric: "Galvenā metrika",
      tr_delta: "Δ pret aktīvo", tr_notes: "Piezīmes", tr_force_reason: "Kandidāts nav pierādīti labāks. Ievadiet pamatojumu piespiedu aktivizēšanai (tiks auditēts):",
      tr_promoted: "Modelis aktivizēts", tr_rolled: "Atgriezts iepriekšējais modelis", tr_eval_started: "Novērtēšana sākta",
      tr_events: "Reģistra notikumi", tr_synth_more: "Ģenerēt citus", tr_synth_note: "Sintētiskās LV zīmes (tīrā un augmentētā – kā no kameras). Izmanto OCR un numuru detektora apmācībā.",
      tr_param_steps: "Soļi", tr_param_synth_samples: "Sintētiski paraugi", tr_param_epochs: "Epohas", tr_param_batch: "Partija",
      tr_param_imgsz: "Attēla izmērs", tr_param_model: "Modelis", tr_confirm_start: "Sākt darbu uz GPU?",
      tr_err: "Kļūda", tr_loading: "Ielādē…", tr_eval_kind: "Kontroles kopa", tr_pseudo_eval: "pseido", tr_verified_eval: "pārbaudīta", tr_synth_eval: "sintētiska",
      // «Nakts maiņa» papildinājumi
      tr_mode: "Režīms", tr_time: "Laiks", tr_action: "Darbība", tr_reason: "Pamatojums", tr_curves: "Apmācības līknes",
      tr_box_legend: "Pārtraukta līnija – modeļa priekšlikums; nepārtraukta – apstiprināts rāmis.",
      tr_ist_new: "Jauns", tr_ist_skipped: "Izlaists", tr_ist_accepted: "Apstiprināts", tr_ist_corrected: "Labots", tr_ist_rejected: "Noraidīts",
    },
    ru: {
      tr_title: "Обучение", tr_tab_overview: "Датасет", tr_tab_label: "Разметка", tr_tab_jobs: "Задания обучения",
      tr_tab_models: "Модели", tr_tab_synth: "Синтетические номера",
      tr_frames: "Кадры", tr_plates: "Вырезки номеров", tr_verified: "Проверено", tr_queue: "В очереди на проверку",
      tr_disk: "Использование диска", tr_quota: "квота", tr_collect: "Сбор данных", tr_on: "включён", tr_off: "выключен",
      tr_camera: "Камера", tr_collect_cam: "Собирать", tr_last: "Последний", tr_rejected: "Отклонено", tr_bytes: "Объём",
      tr_classes: "Классы (метки)", tr_by_day: "По дням", tr_split: "Разбиение train / val", tr_reasons: "Причины «трудных» примеров",
      tr_privacy: "Обучающие данные — персональные данные (номера, люди). Доступ только администратору; срок хранения",
      tr_days: "дн.", tr_settings: "Настройки", tr_save: "Сохранить", tr_saved: "Сохранено",
      tr_frame_interval: "Кадр каждые (с)", tr_quota_gb: "Квота (ГБ)", tr_retention: "Хранить непроверенные (дн.)",
      tr_blur: "Размытие людей", tr_blur_faces: "лица", tr_blur_full: "весь силуэт", tr_blur_none: "нет",
      tr_mode_frame: "Транспорт (кадры)", tr_mode_plate: "Номерные знаки", tr_all_cams: "все камеры",
      tr_none_left: "Очередь пуста. Отлично!", tr_accept: "Подтвердить", tr_reject: "Отклонить",
      tr_skip: "Пропустить", tr_prev: "Предыдущий", tr_class: "Класс", tr_add_hint: "Тяните на пустом месте – новая рамка; 1–9 – класс; Del – удалить выбранную рамку; Enter – подтвердить; → пропустить; ← назад.",
      tr_priority: "Неопределённость", tr_reasons_item: "Причины", tr_split_item: "Выборка", tr_pseudo: "псевдометка",
      tr_plate_text: "Текст номера", tr_candidates: "Кандидаты OCR (клик – выбрать)", tr_foreign: "Иностранный номер",
      tr_lv_ok: "Корректный формат LV", tr_lv_bad: "Не соответствует формату LV", tr_vote: "голосование",
      tr_submitted: "Сохранено", tr_rejected_ok: "Отклонено", tr_boxes: "рамки",
      tr_new_job: "Новое задание", tr_start: "Запустить", tr_type: "Тип", tr_status: "Статус", tr_progress: "Прогресс",
      tr_created: "Создано", tr_user: "Пользователь", tr_cancel: "Отменить", tr_log: "Журнал", tr_result: "Результат",
      tr_job_train_ocr: "Обучение LV OCR", tr_job_train_vehicle_detector: "Детектор транспорта",
      tr_job_train_plate_detector: "Детектор номеров (YOLO11n)", tr_job_evaluate: "Оценка",
      tr_job_relabel: "Улучшение псевдометок", tr_job_export_dataset: "Экспорт датасета", tr_job_gpu_check: "Проверка GPU",
      tr_st_queued: "В очереди", tr_st_running: "Выполняется", tr_st_cancelling: "Отменяется", tr_st_done: "Завершено",
      tr_st_failed: "Ошибка", tr_st_cancelled: "Отменено", tr_no_jobs: "Заданий пока нет.", tr_no_models: "Моделей этого типа пока нет.", tr_no_events: "Событий пока нет.",
      tr_kind_vehicle_detector: "Детектор транспорта", tr_kind_plate_detector: "Детектор номеров",
      tr_kind_plate_ocr: "OCR номеров", tr_active: "Активна", tr_candidate: "Кандидат", tr_retired: "Выведена",
      tr_promote: "Активировать", tr_rollback: "Вернуть предыдущую", tr_evaluate: "Оценить", tr_metric: "Основная метрика",
      tr_delta: "Δ к активной", tr_notes: "Примечания", tr_force_reason: "Кандидат не доказанно лучше. Укажите обоснование принудительной активации (будет записано в аудит):",
      tr_promoted: "Модель активирована", tr_rolled: "Возвращена предыдущая модель", tr_eval_started: "Оценка запущена",
      tr_events: "События реестра", tr_synth_more: "Сгенерировать другие", tr_synth_note: "Синтетические номера LV (чистый и аугментированный – как с камеры). Используются для обучения OCR и детектора номеров.",
      tr_param_steps: "Шаги", tr_param_synth_samples: "Синтетических образцов", tr_param_epochs: "Эпохи", tr_param_batch: "Батч",
      tr_param_imgsz: "Размер изображения", tr_param_model: "Модель", tr_confirm_start: "Запустить задание на GPU?",
      tr_err: "Ошибка", tr_loading: "Загрузка…", tr_eval_kind: "Контрольная выборка", tr_pseudo_eval: "псевдо", tr_verified_eval: "проверенная", tr_synth_eval: "синтетическая",
      tr_mode: "Режим", tr_time: "Время", tr_action: "Действие", tr_reason: "Обоснование", tr_curves: "Кривые обучения",
      tr_box_legend: "Пунктир – предложение модели; сплошная линия – подтверждённая рамка.",
      tr_ist_new: "Новый", tr_ist_skipped: "Пропущен", tr_ist_accepted: "Подтверждён", tr_ist_corrected: "Исправлен", tr_ist_rejected: "Отклонён",
    },
    en: {
      tr_title: "Training", tr_tab_overview: "Dataset", tr_tab_label: "Labeling", tr_tab_jobs: "Training jobs",
      tr_tab_models: "Models", tr_tab_synth: "Synthetic plates",
      tr_frames: "Frames", tr_plates: "Plate crops", tr_verified: "Verified", tr_queue: "Awaiting review",
      tr_disk: "Disk usage", tr_quota: "quota", tr_collect: "Data collection", tr_on: "on", tr_off: "off",
      tr_camera: "Camera", tr_collect_cam: "Collect", tr_last: "Latest", tr_rejected: "Rejected", tr_bytes: "Size",
      tr_classes: "Classes (labels)", tr_by_day: "By day", tr_split: "Train / val split", tr_reasons: "Hard-example reasons",
      tr_privacy: "Training data is personal data (plates, people). Admin-only access; retention",
      tr_days: "d", tr_settings: "Settings", tr_save: "Save", tr_saved: "Saved",
      tr_frame_interval: "Frame every (s)", tr_quota_gb: "Quota (GB)", tr_retention: "Keep unverified (days)",
      tr_blur: "Person blurring", tr_blur_faces: "faces", tr_blur_full: "full silhouette", tr_blur_none: "none",
      tr_mode_frame: "Vehicles (frames)", tr_mode_plate: "Number plates", tr_all_cams: "all cameras",
      tr_none_left: "Queue is empty. Great job!", tr_accept: "Accept", tr_reject: "Reject",
      tr_skip: "Skip", tr_prev: "Previous", tr_class: "Class", tr_add_hint: "Drag on empty space – new box; 1–9 – class; Del – delete selected box; Enter – accept; → skip; ← back.",
      tr_priority: "Uncertainty", tr_reasons_item: "Reasons", tr_split_item: "Split", tr_pseudo: "pseudo-label",
      tr_plate_text: "Plate text", tr_candidates: "OCR candidates (click to choose)", tr_foreign: "Foreign plate",
      tr_lv_ok: "Valid LV format", tr_lv_bad: "Not a valid LV format", tr_vote: "vote",
      tr_submitted: "Saved", tr_rejected_ok: "Rejected", tr_boxes: "boxes",
      tr_new_job: "New job", tr_start: "Start", tr_type: "Type", tr_status: "Status", tr_progress: "Progress",
      tr_created: "Created", tr_user: "User", tr_cancel: "Cancel", tr_log: "Log", tr_result: "Result",
      tr_job_train_ocr: "LV OCR training", tr_job_train_vehicle_detector: "Vehicle detector",
      tr_job_train_plate_detector: "Plate detector (YOLO11n)", tr_job_evaluate: "Evaluation",
      tr_job_relabel: "Pseudo-label refinement", tr_job_export_dataset: "Dataset export", tr_job_gpu_check: "GPU check",
      tr_st_queued: "Queued", tr_st_running: "Running", tr_st_cancelling: "Cancelling", tr_st_done: "Done",
      tr_st_failed: "Failed", tr_st_cancelled: "Cancelled", tr_no_jobs: "No jobs yet.", tr_no_models: "No models of this kind yet.", tr_no_events: "No events yet.",
      tr_kind_vehicle_detector: "Vehicle detector", tr_kind_plate_detector: "Plate detector",
      tr_kind_plate_ocr: "Plate OCR", tr_active: "Active", tr_candidate: "Candidate", tr_retired: "Retired",
      tr_promote: "Promote", tr_rollback: "Roll back", tr_evaluate: "Evaluate", tr_metric: "Primary metric",
      tr_delta: "Δ vs active", tr_notes: "Notes", tr_force_reason: "The candidate is not proven better. Enter a reason for forced promotion (audited):",
      tr_promoted: "Model promoted", tr_rolled: "Previous model restored", tr_eval_started: "Evaluation started",
      tr_events: "Registry events", tr_synth_more: "Generate more", tr_synth_note: "Synthetic LV plates (clean and augmented, as seen by a camera). Used to train the OCR and the plate detector.",
      tr_param_steps: "Steps", tr_param_synth_samples: "Synthetic samples", tr_param_epochs: "Epochs", tr_param_batch: "Batch",
      tr_param_imgsz: "Image size", tr_param_model: "Model", tr_confirm_start: "Start the job on the GPU?",
      tr_err: "Error", tr_loading: "Loading…", tr_eval_kind: "Held-out set", tr_pseudo_eval: "pseudo", tr_verified_eval: "verified", tr_synth_eval: "synthetic",
      tr_mode: "Mode", tr_time: "Time", tr_action: "Action", tr_reason: "Reason", tr_curves: "Training curves",
      tr_box_legend: "Dashed – model proposal; solid – confirmed box.",
      tr_ist_new: "New", tr_ist_skipped: "Skipped", tr_ist_accepted: "Accepted", tr_ist_corrected: "Corrected", tr_ist_rejected: "Rejected",
    },
  };
  if (typeof I18N !== "undefined") for (const l of Object.keys(TR)) Object.assign(I18N[l] = I18N[l] || {}, TR[l]);

  const R = () => window.RADAR || {};
  const t = (k) => (R().t ? R().t(k) : (TR.lv[k] || k));
  const esc = (s) => (R().esc ? R().esc(s) : String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])));
  const api = (p, o) => R().api(p, o);
  const toast = (m) => (R().toast ? R().toast(m) : console.log(m));
  const J = (method, body) => ({ method, body: JSON.stringify(body || {}) });
  const NB = " ";
  // skaitļi un laiks pēc saskarnes valodas (lv: komats, U+2212), ja čaula pieejama
  const fmtN = (v, d = 0) => (R().fmtNum ? R().fmtNum(v, d) : (v == null || Number.isNaN(+v) ? "—" : Number(v).toFixed(d)));
  const fmtB = (b) => (b == null ? "—" : b > 1e9 ? `${fmtN(b / 1e9, 2)}${NB}GB` : `${fmtN(b / 1e6, 1)}${NB}MB`);
  const fmtT = (ts) => (!ts ? "—" : R().fmtTime ? R().fmtTime(ts) : new Date(ts * 1000).toLocaleString("lv-LV", { timeZone: "Europe/Riga" }));
  const pct = (v) => (v == null ? "—" : `${fmtN(100 * v, 2)}${NB}%`);
  const num = (v, d = 4) => (v == null ? "—" : typeof v === "number" ? fmtN(v, d) : esc(v));
  const LV_RE = [/^[A-Z]{2}[1-9][0-9]{0,3}$/, /^[A-Z][1-9][0-9]{2,3}$/];
  const lvValid = (s) => LV_RE.some((r) => r.test(s)) || (/^(?=.*[A-Z])[A-Z0-9]{2,8}$/.test(s) && !/(.)\1\1\1/.test(s));
  const clean = (s) => String(s || "").toUpperCase().replace(/[^A-Z0-9]/g, "");
  const shp = (kind, tone, o) => (R().shape ? R().shape(kind, tone, o || {}) : "");
  const ico = (name, cls) => `<svg class="i ${cls || ""}" aria-hidden="true"><use href="/static/icons.svg#i-${name}"/></svg>`;
  const tOr = (k, fb) => { const v = t(k); return v === k ? fb : v; };

  /* statusi: [forma, tonis, pildīta, čipa variants]. Pildīta = vajag cilvēku; kontūra = apstrādāts (brief 1, 3.5) */
  const JOB_ST = { queued: ["circ-dash", "ink2", false, ""], running: ["circ", "info", true, "chip--info"], cancelling: ["circ-slash", "ink2", false, ""],
    done: ["circ-check", "ok", false, "chip--handled"], failed: ["tri", "high", true, "chip--high"], cancelled: ["circ-x", "off", false, "chip--handled"] };
  const MODEL_ST = { active: ["circ", "ok", false, ""], candidate: ["dia", "caut", true, "chip--caut"], retired: ["circ-dash", "off", false, "chip--handled"] };
  const ITEM_ST = { new: ["dia", "caut", true, "chip--caut"], skipped: ["dia", "caut", true, "chip--caut"], accepted: ["circ-check", "ok", false, "chip--handled"],
    corrected: ["circ-check", "ok", false, "chip--handled"], rejected: ["circ-x", "off", false, "chip--handled"] };
  function chip(map, key, label) {
    const d = map[key] || ["circ", "ink2", false, ""];
    return `<span class="chip ${d[3]}">${shp(d[0], d[1], { filled: d[2] })}${esc(label)}</span>`;
  }
  const errHTML = (msg) => `<div class="notice notice--crit" role="alert">${shp("tri", "high")}<span>${esc(t("tr_err"))}: ${esc(msg)}</span></div>`;
  const kpi = (label, value, sh) => `<div class="kpi"><span class="kpi__label">${esc(label)}</span><span class="kpi__value">${sh || ""}${value}</span></div>`;

  const st = { root: null, tab: "overview", seq: 0, timers: [], stats: null, cfg: null, mode: "frame", camera: "",
    item: null, boxes: [], sel: -1, cls: 0, classes: [], edited: false, hist: [], jobSel: null, chart: null, keyH: null };
  const TABS = ["overview", "label", "jobs", "models", "synth"];
  /* asinhronā zīmēšana: show()/unmount() palielina st.seq; pēc katra await turpina tikai, ja cilne nav mainīta
     (citādi novēlota atbilde pārrakstītu jau aktīvās cilnes paneli) */
  const live = (seq, tab) => seq === st.seq && st.tab === tab;

  function h(html) { const d = document.createElement("div"); d.innerHTML = html.trim(); return d.firstChild; }
  function clearTimers() { st.timers.forEach(clearInterval); st.timers = []; }
  function killChart() {
    if (!st.chart) return;
    try { if (window.ChartsTheme) ChartsTheme.unregister(st.chart); st.chart.destroy(); } catch (e) { /* */ }
    st.chart = null;
  }

  /* ================================================================ karkass */
  function mount(el) {
    unmount();
    st.root = el;
    el.classList.add("trn");
    el.innerHTML = `
      <div class="view__head"><h1>${esc(t("tr_title"))}</h1></div>
      <div class="tabs trn-tabs" role="tablist" aria-label="${esc(t("tr_title"))}">
        ${TABS.map((k) => `<button type="button" role="tab" class="tab trn-tab" id="trnTab-${k}" aria-controls="trnPanel" data-tab="${k}" aria-selected="false">${esc(t("tr_tab_" + k))}</button>`).join("")}
      </div>
      <div class="trn-body" id="trnPanel" role="tabpanel" tabindex="-1"></div>`;
    el.querySelectorAll(".trn-tab").forEach((b) => b.addEventListener("click", () => show(b.dataset.tab)));
    /* cilņu josla: bultiņas, Home/End (WAI-ARIA tabs); Enter/atstarpe uz cilnes neaizsniedz iezīmēšanas īsinājumtaustiņus */
    el.querySelector(".trn-tabs").addEventListener("keydown", (e) => {
      const tabs = [...el.querySelectorAll(".trn-tab")], i = tabs.indexOf(e.target);
      if (i < 0) return;
      if (e.key === "Enter" || e.key === " ") { e.stopPropagation(); return; }
      const j = { ArrowRight: (i + 1) % tabs.length, ArrowLeft: (i - 1 + tabs.length) % tabs.length, Home: 0, End: tabs.length - 1 }[e.key];
      if (j == null) return;
      e.preventDefault(); e.stopPropagation();
      tabs[j].focus();
      show(tabs[j].dataset.tab);
    });
    st.keyH = onKey;
    document.addEventListener("keydown", st.keyH);
    show(st.tab);
  }
  function unmount() {
    st.seq++;
    clearTimers();
    if (st.keyH) document.removeEventListener("keydown", st.keyH);
    st.keyH = null;
    killChart();
  }
  function body() { return st.root.querySelector(".trn-body"); }
  /* šaurā ekrānā aktīvo cilni ritina redzamā joslas daļā (tikai horizontāli, lapa nelec) */
  function revealTab(b) {
    const bar = b.parentElement;
    if (!bar || bar.scrollWidth <= bar.clientWidth) return;
    const r = b.getBoundingClientRect(), br = bar.getBoundingClientRect();
    if (r.left < br.left) bar.scrollLeft += r.left - br.left - 8;
    else if (r.right > br.right) bar.scrollLeft += r.right - br.right + 8;
  }
  function show(tab) {
    st.tab = tab;
    const seq = ++st.seq;
    clearTimers();
    killChart();
    st.root.querySelectorAll(".trn-tab").forEach((b) => {
      const on = b.dataset.tab === tab;
      b.setAttribute("aria-selected", on ? "true" : "false");
      b.tabIndex = on ? 0 : -1;
      if (on) revealTab(b);
    });
    body().setAttribute("aria-labelledby", `trnTab-${tab}`);
    body().innerHTML = `<p class="loading-text" aria-busy="true">${esc(t("tr_loading"))}</p>`;
    ({ overview: renderOverview, label: renderLabel, jobs: renderJobs, models: renderModels, synth: renderSynth })[tab]()
      .catch((e) => { if (seq === st.seq) body().innerHTML = errHTML(e.message); });
  }

  /* ================================================================ pārskats */
  async function renderOverview() {
    const seq = st.seq;
    const [s, cfg] = await Promise.all([api("/api/training/stats"), api("/api/training/config").catch(() => null)]);
    if (!live(seq, "overview")) return;
    st.stats = s; st.cfg = cfg;
    const bs = s.by_status || {};
    const sum = (pre, sts) => sts.reduce((a, x) => a + (bs[pre + ":" + x] || 0), 0);
    const frames = sum("frame", ["new", "skipped", "accepted", "corrected", "rejected"]);
    const plates = sum("plate", ["new", "skipped", "accepted", "corrected", "rejected"]);
    const verified = sum("frame", ["accepted", "corrected"]) + sum("plate", ["accepted", "corrected"]);
    const queue = sum("frame", ["new", "skipped"]) + sum("plate", ["new", "skipped"]);
    const q = s.quota_bytes || 1, used = s.bytes || 0;
    const usedPct = Math.min(100, (100 * used) / q), full = usedPct >= 90;
    const cams = new Set([...Object.keys(s.cameras || {}), ...Object.keys(s.camera_flags || {})]);
    const days = (s.by_day || []).slice(0, 30);
    const dmax = Math.max(1, ...days.map((d) => d.n));
    const dsum = (k) => days.filter((d) => d.kind === k).reduce((a, d) => a + d.n, 0);
    const cls = Object.entries(s.classes || {}).sort((a, b) => b[1] - a[1]);
    const cmax = Math.max(1, ...cls.map((c) => c[1]));
    const c = s.collector || {};
    const kv = (o) => { const e = Object.entries(o || {}); return e.length
      ? `<dl class="trn-kv">${e.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${fmtN(v)}</dd>`).join("")}</dl>` : `<p class="muted">—</p>`; };
    body().innerHTML = `
      <section class="kpis trn-kpis" aria-label="${esc(t("tr_tab_overview"))}">
        ${kpi(t("tr_frames"), fmtN(frames))}
        ${kpi(t("tr_plates"), fmtN(plates))}
        ${kpi(t("tr_verified"), fmtN(verified))}
        ${kpi(t("tr_queue"), fmtN(queue), queue ? shp("dia", "caut", { size: 16 }) : "")}
        <div class="kpi trn-disk${full ? " is-full" : ""}"><span class="kpi__label">${esc(t("tr_disk"))}</span>
          <span class="kpi__value">${full ? shp("tri", "high", { size: 16 }) : ""}${fmtB(used)}</span>
          <div class="progress" role="progressbar" aria-label="${esc(t("tr_disk"))}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${usedPct.toFixed(0)}"><div style="width:${usedPct.toFixed(1)}%"></div></div>
          <span class="kpi__ctx">${esc(t("tr_quota"))}: ${fmtB(q)}; ${fmtN(usedPct, 1)}${NB}%</span></div>
      </section>
      <div class="notice trn-privacy">${ico("lock")}
        <span>${esc(t("tr_privacy"))}: ${cfg ? `${esc(cfg.retention_days)} / ${esc(cfg.verified_retention_days)}${NB}${esc(t("tr_days"))}` : "—"}</span>
        <span class="chip${c.enabled ? "" : " chip--handled"}">${c.enabled ? shp("circ", "ok", { filled: false }) : shp("circ-dash", "off")}${esc(t("tr_collect"))}: ${esc(c.enabled ? t("tr_on") : t("tr_off"))}</span></div>
      <div class="trn-grid">
        <section class="panel panel--flush"><div class="panel__head"><h2>${esc(t("tr_camera"))}</h2></div>
          <div class="tbl-wrap"><table class="tbl"><thead><tr><th>${esc(t("tr_camera"))}</th><th class="num">${esc(t("tr_frames"))}</th><th class="num">${esc(t("tr_plates"))}</th>
            <th class="num">${esc(t("tr_verified"))}</th><th class="num">${esc(t("tr_bytes"))}</th><th>${esc(t("tr_last"))}</th><th>${esc(t("tr_collect_cam"))}</th></tr></thead>
          <tbody>${[...cams].map((cid) => { const r = (s.cameras || {})[cid] || {}; const on = (s.camera_flags || {})[cid];
            const nm = (s.camera_names || {})[cid] || cid;
            return `<tr><td>${esc(nm)}</td><td class="num">${fmtN(r.frames || 0)}</td><td class="num">${fmtN(r.plates || 0)}</td><td class="num">${fmtN(r.verified || 0)}</td>
              <td class="num">${fmtB(r.bytes || 0)}</td><td class="num">${fmtT(r.last_ts)}</td>
              <td>${on === undefined ? "—" : `<input type="checkbox" class="trn-camtoggle" data-cid="${esc(cid)}" aria-label="${esc(t("tr_collect_cam"))}: ${esc(nm)}" ${on ? "checked" : ""} ${cfg ? "" : "disabled"}>`}</td></tr>`; }).join("")
            || `<tr><td colspan="7" class="empty">—</td></tr>`}</tbody></table></div>
        </section>
        <section class="panel"><h2>${esc(t("tr_classes"))}</h2>
          ${cls.length ? `<div class="trn-hbars">${cls.map(([k, v]) => `<div class="trn-hbar"><span title="${esc(k)}">${esc(k)}</span><div class="trn-bar" aria-hidden="true"><i style="width:${((100 * v) / cmax).toFixed(1)}%"></i></div><b>${fmtN(v)}</b></div>`).join("")}</div>` : `<p class="muted">—</p>`}
          <h3 class="trn-sub">${esc(t("tr_split"))}</h3>
          ${kv(s.by_split)}
          <h3 class="trn-sub">${esc(t("tr_reasons"))}</h3>
          ${kv(s.queue_reasons)}
        </section>
        <section class="panel"><h2>${esc(t("tr_by_day"))}</h2>
          <div class="trn-legend" aria-hidden="true"><span><i></i>${esc(t("tr_frames"))}</span><span><i class="trn-lg-plate"></i>${esc(t("tr_plates"))}</span></div>
          ${days.length ? `<div class="trn-days" role="img" aria-label="${esc(t("tr_by_day"))}: ${esc(t("tr_frames"))} ${dsum("frame")}; ${esc(t("tr_plates"))} ${dsum("plate")}">${days.map((d) => `<div class="trn-day trn-day-${esc(d.kind)}" title="${esc(d.day)} ${esc(d.kind)}: ${d.n}"><i style="height:${((100 * d.n) / dmax).toFixed(1)}%"></i><span>${esc(d.day.slice(5))}</span></div>`).join("")}</div>` : `<p class="muted">—</p>`}
        </section>
        ${cfg ? `<section class="panel"><h2>${esc(t("tr_settings"))}</h2>
          <form class="trn-form trn-cfgform">
            <label class="check"><input type="checkbox" name="enabled" ${cfg.enabled ? "checked" : ""}><span>${esc(t("tr_collect"))}</span></label>
            <div class="field"><label for="trnCfgFi">${esc(t("tr_frame_interval"))}</label><input id="trnCfgFi" class="input-num" type="number" inputmode="decimal" name="frame_interval_s" min="0.5" max="3600" step="0.5" value="${esc(cfg.frame_interval_s)}"></div>
            <div class="field"><label for="trnCfgQ">${esc(t("tr_quota_gb"))}</label><input id="trnCfgQ" class="input-num" type="number" inputmode="decimal" name="quota_gb" min="0.1" max="10000" step="0.1" value="${esc(cfg.quota_gb)}"></div>
            <div class="field"><label for="trnCfgRet">${esc(t("tr_retention"))}</label><input id="trnCfgRet" class="input-num" type="number" inputmode="numeric" name="retention_days" min="1" max="3650" value="${esc(cfg.retention_days)}"></div>
            <div class="field"><label for="trnCfgBlur">${esc(t("tr_blur"))}</label><select id="trnCfgBlur" name="blur_persons">${["faces", "full", "none"].map((v) => `<option value="${v}" ${cfg.blur_persons === v ? "selected" : ""}>${esc(t("tr_blur_" + v))}</option>`).join("")}</select></div>
            <button class="btn btn--primary" type="submit">${esc(t("tr_save"))}</button>
          </form></section>` : ""}
      </div>`;
    body().querySelectorAll(".trn-camtoggle").forEach((cb) => cb.addEventListener("change", async () => {
      try { await api("/api/training/config", J("PUT", { patch: { cameras: { [cb.dataset.cid]: { enabled: cb.checked } } } })); toast(t("tr_saved")); }
      catch (e) { cb.checked = !cb.checked; toast(e.message); }
    }));
    const f = body().querySelector(".trn-cfgform");
    if (f) f.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const patch = { enabled: f.enabled.checked, frame_interval_s: +f.frame_interval_s.value, quota_gb: +f.quota_gb.value,
        retention_days: +f.retention_days.value, blur_persons: f.blur_persons.value };
      try { await api("/api/training/config", J("PUT", { patch })); toast(t("tr_saved")); renderOverview(); } catch (e) { toast(e.message); }
    });
  }

  /* ================================================================ iezīmēšana */
  async function renderLabel() {
    const seq = st.seq;
    let cams = [];
    try { cams = Object.keys((await api("/api/training/stats")).cameras || {}); } catch (e) { /* */ }
    if (!live(seq, "label")) return;
    body().innerHTML = `
      <div class="toolbar trn-labelbar">
        <div class="field"><label for="trnMode">${esc(t("tr_mode"))}</label>
          <select id="trnMode" class="trn-mode"><option value="frame">${esc(t("tr_mode_frame"))}</option><option value="plate">${esc(t("tr_mode_plate"))}</option></select></div>
        <div class="field"><label for="trnCam">${esc(t("tr_camera"))}</label>
          <select id="trnCam" class="trn-cam"><option value="">${esc(t("tr_all_cams"))}</option>${cams.map((c) => `<option value="${esc(c)}">${esc(c)}</option>`).join("")}</select></div>
        <div class="seg trn-classes" role="group" aria-label="${esc(t("tr_class"))}"></div>
        <span class="trn-spacer"></span>
        <div class="trn-acts">
          <button type="button" class="btn trn-prev" aria-keyshortcuts="ArrowLeft">${ico("frame-prev")}${esc(t("tr_prev"))}<kbd>←</kbd></button>
          <button type="button" class="btn trn-skip" aria-keyshortcuts="ArrowRight">${ico("frame-next")}${esc(t("tr_skip"))}<kbd>→</kbd></button>
          <button type="button" class="btn trn-rej" aria-keyshortcuts="Delete">${ico("x")}${esc(t("tr_reject"))}<kbd>Del</kbd></button>
          <button type="button" class="btn btn--primary trn-acc" aria-keyshortcuts="Enter">${ico("check")}${esc(t("tr_accept"))}<kbd>Enter</kbd></button>
        </div>
      </div>
      <div class="trn-work"></div>
      <p class="hint trn-hint">${esc(t("tr_add_hint"))} ${esc(t("tr_box_legend"))}</p>`;
    const b = body();
    b.querySelector(".trn-mode").value = st.mode;
    b.querySelector(".trn-cam").value = st.camera;
    b.querySelector(".trn-mode").addEventListener("change", (e) => { st.mode = e.target.value; st.hist = []; loadNext(); });
    b.querySelector(".trn-cam").addEventListener("change", (e) => { st.camera = e.target.value; loadNext(); });
    b.querySelector(".trn-prev").addEventListener("click", prevItem);
    b.querySelector(".trn-skip").addEventListener("click", skipItem);
    b.querySelector(".trn-rej").addEventListener("click", () => submitItem("reject"));
    b.querySelector(".trn-acc").addEventListener("click", () => submitItem(null));
    await loadNext();
  }

  async function loadNext(id) {
    const w = body().querySelector(".trn-work");
    if (!w) return;
    const seq = st.seq;
    try {
      let r;
      if (id) r = { item: await api(`/api/training/items/${id}`), classes: st.classes };
      else r = await api(`/api/training/queue/next?kind=${st.mode}${st.camera ? "&camera=" + encodeURIComponent(st.camera) : ""}`);
      if (!live(seq, "label")) return;
      st.classes = r.classes || st.classes || [];
      st.item = r.item; st.sel = -1; st.edited = false;
      renderClasses();
      if (!r.item) { w.innerHTML = `<p class="empty trn-empty">${esc(t("tr_none_left"))}</p>`; return; }
      if (r.item.kind === "frame") renderFrame(w); else renderPlate(w);
    } catch (e) { if (live(seq, "label")) w.innerHTML = errHTML(e.message); }
  }
  function renderClasses() {
    const el = body().querySelector(".trn-classes");
    if (!el) return;
    el.innerHTML = st.mode !== "frame" ? "" : st.classes.slice(0, 9).map((c, i) =>
      `<button type="button" class="trn-cls${i === st.cls ? " is-on on" : ""}" aria-pressed="${i === st.cls}" data-i="${i}" aria-keyshortcuts="${i + 1}"><i class="trn-sw trn-c${i % 9}" aria-hidden="true"></i>${esc(c)}<kbd>${i + 1}</kbd></button>`).join("");
    el.querySelectorAll(".trn-cls").forEach((bt) => bt.addEventListener("click", () => setClass(+bt.dataset.i)));
  }
  function setClass(i) {
    if (i < 0 || i >= st.classes.length) return;
    st.cls = i;
    if (st.sel >= 0 && st.boxes[st.sel]) { st.boxes[st.sel].cls = st.classes[i]; st.boxes[st.sel].prop = false; st.edited = true; drawBoxes(); }
    renderClasses();
  }
  function meta(it) {
    return `<div class="trn-meta">${chip(ITEM_ST, it.status, tOr("tr_ist_" + it.status, it.status))}
      <span class="num">#${esc(it.id)}</span><span>${esc(it.camera)}</span><span class="num">${fmtT(it.ts)}</span>
      <span><span class="trn-k">${esc(t("tr_split_item"))}</span>${esc(it.split)}</span>
      <span><span class="trn-k">${esc(t("tr_priority"))}</span><span class="num">${num(it.priority, 2)}</span></span>
      <span><span class="trn-k">${esc(t("tr_reasons_item"))}</span>${esc((it.reasons || []).join(", ") || "—")}</span></div>`;
  }

  function renderFrame(w) {
    const it = st.item;
    const confirmed = (it.status === "accepted" || it.status === "corrected") && it.labels;
    const src = confirmed ? it.labels.boxes : it.pseudo.boxes;
    // prop = modeļa priekšlikums (pārtraukta līnija), līdz cilvēks to maina
    st.boxes = (src || []).map((x) => ({ cls: x.cls, box: x.box.slice(), conf: x.conf, prop: !confirmed }));
    w.innerHTML = `${meta(it)}<div class="trn-stage"><img class="trn-img" alt="${esc(it.camera)} ${fmtT(it.ts)}" draggable="false" src="/api/training/items/${it.id}/image"><div class="trn-ov"></div></div>`;
    const stage = w.querySelector(".trn-stage");
    stage.addEventListener("mousedown", onStageDown);
    drawBoxes();
  }
  function drawBoxes() {
    const ov = body().querySelector(".trn-ov");
    if (!ov) return;
    ov.innerHTML = st.boxes.map((b, i) => {
      const [x1, y1, x2, y2] = b.box;
      const ci = Math.max(0, st.classes.indexOf(b.cls));
      return `<div class="trn-box trn-c${ci % 9}${b.prop ? " is-prop" : ""}${i === st.sel ? " is-sel" : ""}" data-i="${i}" style="left:${x1 * 100}%;top:${y1 * 100}%;width:${(x2 - x1) * 100}%;height:${(y2 - y1) * 100}%">
        <span class="trn-tag">${esc(b.cls)}${b.conf != null && !st.edited ? ` <span class="num">${fmtN(+b.conf, 2)}</span>` : ""}</span><i class="trn-h" data-h="1"></i></div>`;
    }).join("");
  }
  function onStageDown(ev) {
    if (ev.button !== 0) return;
    ev.preventDefault();
    const stage = ev.currentTarget, rect = stage.getBoundingClientRect();
    const P = (e) => [Math.min(1, Math.max(0, (e.clientX - rect.left) / rect.width)), Math.min(1, Math.max(0, (e.clientY - rect.top) / rect.height))];
    const p0 = P(ev);
    const boxEl = ev.target.closest(".trn-box");
    let mode, i, orig;
    if (boxEl) {
      i = +boxEl.dataset.i; st.sel = i; orig = st.boxes[i].box.slice();
      mode = ev.target.dataset.h ? "resize" : "move";
      const ci = st.classes.indexOf(st.boxes[i].cls); if (ci >= 0) { st.cls = ci; renderClasses(); }
    } else {
      mode = "new"; st.boxes.push({ cls: st.classes[st.cls] || "car", box: [p0[0], p0[1], p0[0], p0[1]], prop: false });
      i = st.boxes.length - 1; st.sel = i; orig = st.boxes[i].box.slice();
    }
    drawBoxes();
    const move = (e) => {
      const p = P(e), dx = p[0] - p0[0], dy = p[1] - p0[1], b = st.boxes[i];
      if (mode === "move") {
        const w = orig[2] - orig[0], hh = orig[3] - orig[1];
        const x = Math.min(1 - w, Math.max(0, orig[0] + dx)), y = Math.min(1 - hh, Math.max(0, orig[1] + dy));
        b.box = [x, y, x + w, y + hh];
      } else if (mode === "resize") {
        b.box = [orig[0], orig[1], Math.max(orig[0] + 0.004, Math.min(1, orig[2] + dx)), Math.max(orig[1] + 0.004, Math.min(1, orig[3] + dy))];
      } else {
        b.box = [Math.min(p0[0], p[0]), Math.min(p0[1], p[1]), Math.max(p0[0], p[0]), Math.max(p0[1], p[1])];
      }
      b.prop = false;
      st.edited = true; drawBoxes();
    };
    const up = () => {
      document.removeEventListener("mousemove", move); document.removeEventListener("mouseup", up);
      const b = st.boxes[i];
      if (mode === "new" && (b.box[2] - b.box[0] < 0.004 || b.box[3] - b.box[1] < 0.004)) { st.boxes.splice(i, 1); st.sel = -1; }
      drawBoxes();
    };
    document.addEventListener("mousemove", move); document.addEventListener("mouseup", up);
  }

  function renderPlate(w) {
    const it = st.item, ps = it.pseudo || {};
    const cands = [];
    const add = (txt, lab) => { const c = clean(txt); if (c && !cands.some((x) => x.t === c)) cands.push({ t: c, lab }); };
    if (it.labels && it.labels.text) add(it.labels.text, t("tr_verified"));
    add(ps.text, t("tr_pseudo"));
    if (ps.voted && ps.voted.text) add(ps.voted.text, t("tr_vote"));
    (ps.reads || []).forEach((r) => add(r.text, `${r.reader || "ocr"} ${fmtN(+r.conf || 0, 2)}`));
    const init = cands[0] ? cands[0].t : "";
    const bx = ps.box;
    w.innerHTML = `${meta(it)}
      <div class="trn-platework">
        <div class="trn-stage trn-stage-sm"><img class="trn-img" alt="${esc(it.camera)} ${fmtT(it.ts)}" draggable="false" src="/api/training/items/${it.id}/image">
          <div class="trn-ov">${bx ? `<div class="trn-box trn-c2 is-prop" style="left:${bx[0] * 100}%;top:${bx[1] * 100}%;width:${(bx[2] - bx[0]) * 100}%;height:${(bx[3] - bx[1]) * 100}%"></div>` : ""}</div></div>
        <div class="trn-platepanel">
          ${it.has_plate_crop ? `<img class="trn-platecrop" alt="${esc(t("tr_plates"))} #${esc(it.id)}" src="/api/training/items/${it.id}/plate">` : ""}
          <h2 class="trn-sub">${esc(t("tr_candidates"))}</h2>
          <div class="trn-cands">${cands.map((c) => `<button type="button" class="trn-cand" data-t="${esc(c.t)}"><b>${esc(c.t)}</b><small>${esc(c.lab)}</small></button>`).join("") || `<p class="muted">—</p>`}</div>
          <div class="field trn-platelabel"><label for="trnPlateIn">${esc(t("tr_plate_text"))}</label>
            <input id="trnPlateIn" class="trn-platein" maxlength="12" autocomplete="off" spellcheck="false" autocapitalize="characters" aria-describedby="trnValid" value="${esc(init)}"></div>
          <div class="trn-valid" id="trnValid" role="status"></div>
          <label class="check"><input type="checkbox" class="trn-foreign" ${it.labels && it.labels.foreign ? "checked" : ""}><span>${esc(t("tr_foreign"))}</span></label>
        </div>
      </div>`;
    const inp = w.querySelector(".trn-platein");
    const val = () => { const c = clean(inp.value); const ok = lvValid(c);
      w.querySelector(".trn-valid").innerHTML = c ? `<span>${ok ? shp("circ-check", "ok", { filled: false }) : shp("dia", "caut")}${esc(ok ? t("tr_lv_ok") : t("tr_lv_bad"))}</span>` : ""; };
    inp.addEventListener("input", () => { st.edited = true; val(); });
    w.querySelectorAll(".trn-cand").forEach((bt) => bt.addEventListener("click", () => { inp.value = bt.dataset.t; st.edited = true; val(); inp.focus(); }));
    val();
    setTimeout(() => inp.focus(), 30);
  }

  async function submitItem(forceAction) {
    const it = st.item;
    if (!it) return;
    const body_ = { action: forceAction || "accept" };
    if (!forceAction) {
      if (it.kind === "frame") {
        if (st.edited || it.status === "corrected") { body_.action = "correct"; body_.boxes = st.boxes.map((b) => ({ cls: b.cls, box: b.box.map((v) => +v.toFixed(5)) })); }
      } else {
        const txt = clean(body().querySelector(".trn-platein").value);
        const pseudo = clean((it.pseudo || {}).text);
        body_.foreign = body().querySelector(".trn-foreign").checked;
        if (txt !== pseudo || body_.foreign) { body_.action = "correct"; body_.plate_text = txt; }
      }
    }
    try {
      await api(`/api/training/items/${it.id}/submit`, J("POST", body_));
      toast(body_.action === "reject" ? t("tr_rejected_ok") : t("tr_submitted"));
      st.hist.push(it.id); if (st.hist.length > 50) st.hist.shift();
      loadNext();
    } catch (e) { toast(e.message); }
  }
  async function skipItem() {
    if (!st.item) return;
    try { await api(`/api/training/items/${st.item.id}/skip`, J("POST")); st.hist.push(st.item.id); loadNext(); } catch (e) { toast(e.message); }
  }
  function prevItem() { const id = st.hist.pop(); if (id) loadNext(id); }

  function onKey(e) {
    if (!st.root || !document.body.contains(st.root) || st.tab !== "label" || !st.item) return;
    const inInput = /^(INPUT|TEXTAREA|SELECT)$/.test((e.target || {}).tagName || "");
    if (e.key === "Enter") { e.preventDefault(); submitItem(null); return; }
    if (inInput && e.target.classList && !e.target.classList.contains("trn-platein")) return;
    if (inInput && !["Delete", "ArrowRight", "ArrowLeft"].includes(e.key)) return;
    if (inInput && (e.key === "ArrowRight" || e.key === "ArrowLeft") && e.target.value) return;
    if (e.key === "Delete" || (e.key === "Backspace" && !inInput)) {
      e.preventDefault();
      if (st.item.kind === "frame" && st.sel >= 0) { st.boxes.splice(st.sel, 1); st.sel = -1; st.edited = true; drawBoxes(); }
      else submitItem("reject");
    } else if (e.key === "ArrowRight") { e.preventDefault(); skipItem(); }
    else if (e.key === "ArrowLeft") { e.preventDefault(); prevItem(); }
    else if (/^[1-9]$/.test(e.key) && st.item.kind === "frame") { setClass(+e.key - 1); }
    else if (e.key === "Escape") { st.sel = -1; drawBoxes(); }
  }

  /* ================================================================ darbi */
  const JOB_FORMS = {
    train_ocr: [["synth_samples", 80000], ["steps", 14000], ["batch", 256]],
    train_vehicle_detector: [["epochs", 5], ["imgsz", 960], ["batch", 4]],
    train_plate_detector: [["epochs", 15], ["imgsz", 384], ["batch", 16]],
    export_dataset: [],
    gpu_check: [],
  };
  async function confirmStart() {
    const D = window.Dialogs;
    if (D && D.confirmDialog) return D.confirmDialog({ title: t("tr_new_job"), body: t("tr_confirm_start"), confirmLabel: t("tr_start"), cancelLabel: t("tr_cancel") });
    return confirm(t("tr_confirm_start"));
  }
  async function renderJobs() {
    const seq = st.seq;
    body().innerHTML = `
      <section class="panel"><h2>${esc(t("tr_new_job"))}</h2>
        <form class="trn-form trn-jobform">
          <div class="field"><label for="trnJobType">${esc(t("tr_type"))}</label><select id="trnJobType" name="type">${Object.keys(JOB_FORMS).map((k) => `<option value="${k}">${esc(t("tr_job_" + k))}</option>`).join("")}</select></div>
          <span class="trn-jobparams"></span>
          <button class="btn btn--primary" type="submit">${esc(t("tr_start"))}</button>
        </form></section>
      <div class="trn-grid trn-grid-jobs">
        <section class="panel panel--flush"><div class="panel__head"><h2>${esc(t("tr_tab_jobs"))}</h2></div>
          <div class="tbl-wrap"><table class="tbl trn-jobs"><thead><tr><th>ID</th><th>${esc(t("tr_type"))}</th><th>${esc(t("tr_status"))}</th>
          <th>${esc(t("tr_progress"))}</th><th>${esc(t("tr_user"))}</th><th></th></tr></thead><tbody></tbody></table></div></section>
        <section class="panel trn-jobdetail"></section>
      </div>`;
    const f = body().querySelector(".trn-jobform");
    const params = () => {
      f.querySelector(".trn-jobparams").innerHTML = JOB_FORMS[f.type.value].map(([k, v]) =>
        `<div class="field"><label for="trnP_${k}">${esc(t("tr_param_" + k))}</label><input id="trnP_${k}" class="input-num" type="number" inputmode="numeric" name="p_${k}" value="${v}"></div>`).join("");
    };
    f.type.addEventListener("change", params); params();
    f.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      if (!(await confirmStart())) return;
      const p = {};
      JOB_FORMS[f.type.value].forEach(([k]) => { p[k] = +f["p_" + k].value; });
      try { const j = await api("/api/training/jobs", J("POST", { type: f.type.value, params: p })); st.jobSel = j.id; refreshJobs(); } catch (e) { toast(e.message); }
    });
    await refreshJobs();
    if (!live(seq, "jobs")) return; // citādi taimeris paliktu pēc clearTimers()
    st.timers.push(setInterval(() => refreshJobs(), 2500));
  }
  async function refreshJobs() {
    const seq = st.seq;
    const tb = body().querySelector(".trn-jobs tbody");
    if (!tb) return;
    const list = await api("/api/training/jobs?limit=30").catch(() => []);
    if (!live(seq, "jobs") || !tb.isConnected) return;
    const html = list.length ? list.map((j) => { const p = j.progress || {}; const sel = j.id === st.jobSel;
      const pc = Math.max(0, Math.min(100, +p.pct || (j.status === "done" ? 100 : 0)));
      return `<tr class="${sel ? "is-sel" : ""}" data-id="${esc(j.id)}" tabindex="0" aria-selected="${sel}"><td class="trn-id">${esc(j.id)}</td><td>${esc(t("tr_job_" + j.type))}</td>
        <td>${chip(JOB_ST, j.status, tOr("tr_st_" + j.status, j.status))}</td>
        <td><div class="trn-prog"><div class="progress" role="progressbar" aria-label="${esc(t("tr_progress"))}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pc.toFixed(0)}"><div style="width:${pc.toFixed(0)}%"></div></div><small>${esc(p.phase || "")} ${p.epoch ? esc(p.epoch + "/" + p.epochs) : p.step ? esc(p.step + "/" + p.steps) : ""}</small></div></td>
        <td>${esc(j.user)}</td><td class="td-actions">${["queued", "running"].includes(j.status) ? `<button type="button" class="btn btn--sm trn-cancel" data-id="${esc(j.id)}">${esc(t("tr_cancel"))}</button>` : ""}</td></tr>`; }).join("")
      : `<tr><td colspan="6" class="empty">${esc(t("tr_no_jobs"))}</td></tr>`;
    // nemainītu sarakstu nepārzīmē: fokuss paliek vietā, ekrānlasītājs rindu ik 2,5 s neatkārto
    if (tb._html !== html) {
      // fokusu (rindu vai tās «Atcelt» pogu) saglabā pāri periodiskai pārzīmēšanai
      const ae = document.activeElement;
      const fid = ae && tb.contains(ae) ? (ae.closest("tr") || {}).dataset?.id : null;
      const onCancel = !!(fid && ae.classList.contains("trn-cancel"));
      tb._html = html;
      tb.innerHTML = html;
      const pick = (tr) => { st.jobSel = tr.dataset.id; refreshJobs(); };
      tb.querySelectorAll("tr[data-id]").forEach((tr) => {
        tr.addEventListener("click", (e) => { if (e.target.closest(".trn-cancel")) return; pick(tr); });
        tr.addEventListener("keydown", (e) => { if (e.target === tr && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); pick(tr); } });
      });
      tb.querySelectorAll(".trn-cancel").forEach((b) => b.addEventListener("click", async () => {
        try { await api(`/api/training/jobs/${b.dataset.id}/cancel`, J("POST")); refreshJobs(); } catch (e) { toast(e.message); } }));
      if (fid) {
        const tr = [...tb.querySelectorAll("tr[data-id]")].find((x) => x.dataset.id === fid);
        // «Atcelt» pazūd, kad darbs vairs nav aktīvs – tad fokuss uz rindu
        const to = tr && ((onCancel && tr.querySelector(".trn-cancel")) || tr);
        if (to) to.focus({ preventScroll: true });
      }
    }
    if (!st.jobSel && list[0]) st.jobSel = list[0].id;
    if (st.jobSel) await renderJobDetail(st.jobSel);
  }
  async function renderJobDetail(id) {
    const el = body().querySelector(".trn-jobdetail");
    if (!el) return;
    const seq = st.seq;
    let j, logTxt = "";
    try { j = await api(`/api/training/jobs/${id}`); } catch (e) { el.dataset.id = ""; el.innerHTML = errHTML(e.message); return; }
    try { logTxt = await (await api(`/api/training/jobs/${id}/log?max_bytes=12000`)).text(); } catch (e) { /* tikai administratoram */ }
    // novēlota atbilde nedrīkst izveidot grafiku atvienotā panelī (st.chart noplūstu ChartsTheme)
    if (!live(seq, "jobs") || !el.isConnected) return;
    if (el.dataset.id !== id) {
      el.dataset.id = id;
      el.innerHTML = `<h2><span class="trn-id">${esc(id)}</span><span class="trn-jst"></span></h2>
        <div class="trn-chartbox"><canvas class="trn-chart" role="img" aria-label="${esc(t("tr_curves"))}"></canvas></div>
        <div class="trn-result"></div><h3 class="trn-sub">${esc(t("tr_log"))}</h3><pre class="trn-log" tabindex="0" aria-label="${esc(t("tr_log"))}"></pre>`;
      killChart();
    }
    el.querySelector(".trn-jst").innerHTML = chip(JOB_ST, j.status, tOr("tr_st_" + j.status, j.status));
    const hist = (j.progress || {}).history || [];
    drawChart(el.querySelector(".trn-chart"), hist);
    const res = j.result || (j.error ? { error: j.error } : null);
    el.querySelector(".trn-result").innerHTML = res ? `<details ${j.status !== "done" ? "open" : ""}><summary>${esc(t("tr_result"))}</summary><pre>${esc(JSON.stringify(res, null, 1).slice(0, 6000))}</pre></details>` : "";
    const pre = el.querySelector(".trn-log");
    const atEnd = pre.scrollTop + pre.clientHeight >= pre.scrollHeight - 8;
    pre.textContent = logTxt.split("\n").filter((l) => !/'half' is deprecated/.test(l)).slice(-200).join("\n");
    if (atEnd) pre.scrollTop = pre.scrollHeight;
  }
  /* līknes: zudumi kreisajā asī (--viz-1, nepārtraukta/pārtraukta), metrikas labajā (--viz-2/--viz-3, atšķirīgas punktu formas) */
  const PT = ["triangle", "rectRot", "circle", "rect"];
  function paint(datasets, c) {
    let li = 0, mi = 0;
    datasets.forEach((ds) => {
      const col = ds.yAxisID === "y" ? c.v1 : (mi++ === 0 ? c.v2 : c.v3);
      if (ds.yAxisID === "y") li++;
      ds.borderColor = col; ds.backgroundColor = col; ds.pointBorderColor = col; ds.pointBackgroundColor = col;
    });
    return li;
  }
  /* leģendā saglabā līnijas raksturu (pārtraukta/nepārtraukta), lai līknes atšķirtu ne tikai pēc krāsas */
  function legendItems(ch) {
    const base = Chart.defaults.plugins.legend.labels.generateLabels;
    return base(ch).map((it) => ({ ...it, lineDash: (ch.data.datasets[it.datasetIndex] || {}).borderDash || [] }));
  }
  function drawChart(cv, hist) {
    if (typeof Chart === "undefined" || !cv || !hist.length) return;
    const xk = hist[0].epoch != null ? "epoch" : "step";
    const keys = [...new Set(hist.flatMap((r) => Object.keys(r)))].filter((k) => k !== xk && typeof hist[hist.length - 1][k] === "number" && !["lr", "batch"].includes(k));
    const lossKeys = keys.filter((k) => /loss/.test(k)), metKeys = keys.filter((k) => !/loss/.test(k));
    const data = { labels: hist.map((r) => r[xk]), datasets: [
      ...lossKeys.map((k, i) => ({ label: k, data: hist.map((r) => r[k] ?? null), yAxisID: "y", borderWidth: 1.5, pointRadius: 0, pointStyle: "line", borderDash: i ? [4, 3] : [] })),
      ...metKeys.map((k, i) => ({ label: k, data: hist.map((r) => r[k] ?? null), yAxisID: "y1", borderWidth: 2, pointRadius: 2, pointStyle: PT[i % PT.length], borderDash: i >= 2 ? [2, 2] : [] })),
    ] };
    const th = window.ChartsTheme;
    if (th) { th.apply(); paint(data.datasets, th.colors()); }
    cv.setAttribute("aria-label", `${t("tr_curves")}: ${keys.join(", ")}`);
    if (st.chart && st.chart.canvas === cv) { st.chart.data = data; st.chart.update("none"); return; }
    st.chart = new Chart(cv, { type: "line", data, options: { animation: false, maintainAspectRatio: false, spanGaps: true,
      scales: { x: { title: { display: true, text: xk } }, y: { position: "left", title: { display: true, text: "loss" } },
        y1: { position: "right", min: 0, max: 1, grid: { drawOnChartArea: false } } }, plugins: { legend: { labels: { boxWidth: 10, generateLabels: legendItems } } } } });
    if (th) th.register(st.chart, (ch, c) => paint(ch.data.datasets, c));
  }

  /* ================================================================ modeļi */
  async function promote(id) {
    try { await api(`/api/training/models/${id}/promote`, J("POST", {})); toast(t("tr_promoted")); renderModels(); }
    catch (e) {
      const reason = await askReason(e.message);
      if (!reason) return;
      try { await api(`/api/training/models/${id}/promote`, J("POST", { force: true, reason })); toast(t("tr_promoted")); renderModels(); } catch (e2) { toast(e2.message); }
    }
  }
  async function askReason(msg) {
    const D = window.Dialogs;
    if (D && D.formDialog) {
      const v = await D.formDialog({ title: t("tr_promote"),
        introHTML: `<div class="notice notice--caut">${shp("dia", "caut")}<span>${esc(msg)}</span></div><p>${esc(t("tr_force_reason"))}</p>`,
        fields: [{ name: "reason", label: t("tr_reason"), type: "textarea", required: true }], submitLabel: t("tr_promote"), cancelLabel: t("tr_cancel") });
      return v ? v.reason : null;
    }
    return prompt(`${msg}\n\n${t("tr_force_reason")}`);
  }
  async function renderModels() {
    const seq = st.seq;
    const d = await api("/api/training/models");
    if (!live(seq, "models")) return;
    const kinds = d.kinds || ["vehicle_detector", "plate_detector", "plate_ocr"];
    const cols = { plate_ocr: ["seq_acc", "char_acc", "real_pseudo_free_seq_acc", "latency_ms_p50"],
      vehicle_detector: ["map50_95", "map50", "latency_ms"], plate_detector: ["map50_95", "ap50", "recall50", "latency_ms_p50"] };
    body().innerHTML = kinds.map((k) => {
      const ms = (d.models || []).filter((m) => m.kind === k).sort((a, b) => (b.status === "active") - (a.status === "active") || b.created - a.created);
      const act = ms.find((m) => m.status === "active");
      const key = (d.primary_metric || {})[k];
      const cc = cols[k] || [];
      return `<section class="panel panel--flush trn-models"><div class="panel__head"><h2>${esc(t("tr_kind_" + k))}</h2>
        <button type="button" class="btn btn--sm trn-rb" data-kind="${k}">${ico("undo", "i--16")}${esc(t("tr_rollback"))}</button></div>
        <div class="tbl-wrap"><table class="tbl"><thead><tr><th>ID</th><th>${esc(t("tr_status"))}</th><th>${esc(t("tr_created"))}</th>
          ${cc.map((c) => (c === key
            ? `<th class="num trn-pk" title="${esc(t("tr_metric"))}">${esc(c)}<span class="sr-only"> (${esc(t("tr_metric"))})</span></th>`
            : `<th class="num">${esc(c)}</th>`)).join("")}<th class="num">${esc(t("tr_delta"))}</th><th>${esc(t("tr_eval_kind"))}</th><th>${esc(t("tr_notes"))}</th><th></th></tr></thead>
        <tbody>${ms.map((m) => { const mm = m.metrics || {}; const am = act && act.evals ? act.evals[m.eval_hash] : null;
          const dl = am && mm[key] != null && am[key] != null && m.id !== act.id ? mm[key] - am[key] : null;
          return `<tr class="trn-m-${esc(m.status)}"><td class="trn-id">${esc(m.id)}</td><td>${chip(MODEL_ST, m.status, tOr("tr_" + m.status, m.status))}</td>
            <td class="num">${fmtT(m.created)}</td>${cc.map((c) => `<td class="num${c === key ? " trn-pk" : ""}">${/latency/.test(c) ? num(mm[c], 2) : mm[c] == null ? "—" : pct(mm[c])}</td>`).join("")}
            <td class="num ${dl > 0 ? "trn-delta-up" : dl < 0 ? "trn-delta-down" : ""}">${dl == null ? "—" : (dl > 0 ? "+" : dl < 0 ? "−" : "") + fmtN(Math.abs(100 * dl), 2) + NB + "pp"}</td>
            <td>${mm.eval_kind ? esc(t({ verified: "tr_verified_eval", synth: "tr_synth_eval" }[mm.eval_kind] || "tr_pseudo_eval")) : "—"}</td>
            <td class="trn-notes" title="${esc(m.notes)}">${esc((m.notes || "").slice(0, 90))}</td>
            <td class="td-actions">${m.status !== "active" ? `<button type="button" class="btn btn--sm trn-pr" data-id="${esc(m.id)}">${esc(t("tr_promote"))}</button>` : ""}
              <button type="button" class="btn btn--sm btn--ghost trn-ev" data-id="${esc(m.id)}">${esc(t("tr_evaluate"))}</button></td></tr>`; }).join("")
          || `<tr><td colspan="${cc.length + 7}" class="empty">${esc(t("tr_no_models"))}</td></tr>`}</tbody></table></div></section>`;
    }).join("") + `<section class="panel panel--flush"><div class="panel__head"><h2>${esc(t("tr_events"))}</h2></div>
      <div class="tbl-wrap"><table class="tbl trn-events"><thead><tr><th>${esc(t("tr_time"))}</th><th>${esc(t("tr_action"))}</th><th>${esc(t("tr_param_model"))}</th><th>${esc(t("tr_user"))}</th></tr></thead>
      <tbody>${(d.events || []).slice(0, 15).map((e) =>
        `<tr><td class="num">${fmtT(e.ts)}</td><td><b>${esc(e.action)}</b></td><td class="trn-id">${esc(e.model)}</td><td>${esc(e.user)}</td></tr>`).join("")
        || `<tr><td colspan="4" class="empty">${esc(t("tr_no_events"))}</td></tr>`}</tbody></table></div></section>`;
    body().querySelectorAll(".trn-pr").forEach((b) => b.addEventListener("click", () => promote(b.dataset.id)));
    body().querySelectorAll(".trn-ev").forEach((b) => b.addEventListener("click", async () => {
      try { await api(`/api/training/models/${b.dataset.id}/evaluate`, J("POST")); toast(t("tr_eval_started")); } catch (e) { toast(e.message); } }));
    body().querySelectorAll(".trn-rb").forEach((b) => b.addEventListener("click", async () => {
      try { await api(`/api/training/models/rollback/${b.dataset.kind}`, J("POST")); toast(t("tr_rolled")); renderModels(); } catch (e) { toast(e.message); } }));
  }

  /* ================================================================ sintētika */
  async function renderSynth() {
    const seq = st.seq;
    const list = await api(`/api/training/synth/preview?n=12&seed=${Math.floor(Math.random() * 1e6)}`);
    if (!live(seq, "synth")) return;
    body().innerHTML = `<div class="trn-synthhead"><p class="hint">${esc(t("tr_synth_note"))}</p>
        <button type="button" class="btn trn-more">${ico("refresh")}${esc(t("tr_synth_more"))}</button></div>
      <div class="trn-synth">${list.map((s) => `<figure class="trn-sp"><img alt="${esc(s.display)}" src="${s.clean}"><img alt="" class="trn-aug" src="${s.augmented}">
        <figcaption><b>${esc(s.display)}</b> <small>${esc(s.kind)}</small></figcaption></figure>`).join("")}</div>`;
    body().querySelector(".trn-more").addEventListener("click", () => show("synth"));
  }

  window.TrainingUI = { mount, unmount };
})();
