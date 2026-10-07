/* AI RADAR Latvija — transportlīdzekļa atribūti (izmēri, kategorija, virsbūve, krāsa)
   un ReID norādes vidējā ātruma posmiem. Vienīgā globālā vārdtelpa: window.RADAR_ATTR.
   Noformējums «Nakts maiņa» (attributes.css + app.css komponenti): statuss vienmēr ar formu (RADAR.shape) un tekstu,
   skaitļi ar RADAR.fmtNum (lokāles decimālzīme), izkārtojums pēc konteinera platuma. */
(function () {
  "use strict";

  const STR = {
    lv: {
      va_title: "Transportlīdzekļa atribūti (datorredze)", va_category: "Kategorija (ES)", va_heavy: "Smagais (> 3,5 t)",
      va_over75: "Virs 7,5 t", va_body: "Virsbūve", va_colour: "Krāsa", va_dims: "Izmēri (G × P × A)",
      va_length: "Garums", va_width: "Platums", va_height: "Augstums", va_estimated: "novērtējums (nav izmērīts)",
      va_measured: "izmērīts", va_enforcement: "Ātruma ierobežojuma klase", va_basis_attributes: "pēc izmēriem un kategorijas",
      va_basis_coco: "pēc detektora klases", va_basis_doubt_lenient: "šaubas – piemērota vieglākā (in dubio pro reo)",
      va_make: "Marka (klasifikators)", va_method: "Metode", va_frames: "kadri", va_camera_model: "Kameras modelis",
      va_latency: "Aprēķina laiks", va_info_only: "Atribūti ir informatīvi; smagā TL klase tiek izmantota tikai ar augstu ticamību.",
      va_none: "Atribūti nav pieejami.", va_m_multiview_fit: "vairāku kadru modeļa pielāgošana",
      va_m_single_view_fit: "viena kadra modelis", va_m_footprint: "pēdas platums (bez kameras modeļa)", va_m_none: "—",
      va_heading_assumed: "kustības virziens pieņemts",
      va_hints_btn: "Meklēt šo TL posma otrā galā", va_hints_title: "Iespējamie kandidāti (ReID)",
      va_hints_none: "Kandidātu nav (vai dati jau dzēsti pēc glabāšanas termiņa).", va_hints_loading: "Meklē…",
      va_hints_err: "Neizdevās ielādēt kandidātus.",
      va_similarity: "Izskata līdzība", va_implied: "Vidējais ātrums", va_score: "Rangs", va_same_plate: "tas pats numurs",
      va_plate_read: "numurs nolasīts", va_plate_unread: "numurs nav nolasīts", va_entry: "ieeja", va_exit: "izeja",
      va_fleet_title: "Autoparka sastāvs un kalibrācijas pārbaude", va_calib_ok: "Kalibrācija atbilst (vieglo auto izmēri)",
      va_calib_suspect: "Kalibrācija, iespējams, neprecīza – vieglo auto mediānie izmēri atšķiras no atsauces",
      va_calib_insufficient: "Par maz datu kalibrācijas pārbaudei", va_median: "mediāna", va_reference: "atsauce",
      va_n: "skaits", va_categories: "Kategorijas", va_bodies: "Virsbūves", va_colours: "Krāsas",
      va_low_conf: "zema ticamība", va_uncertain: "nav droši noteikta", va_loading: "Ielādē…",
      va_fleet_empty: "Šajā periodā nav novērojumu.", va_fleet_err: "Neizdevās ielādēt autoparka datus.",
      va_dim: "Izmērs", va_ratio: "Attiecība", va_status: "Statuss",
      va_calib_caption: "Vieglo auto (M1) mediānie izmēri pret atsauci",
      va_st_ok: "atbilst", va_st_suspect: "aizdomīgs", va_st_insufficient: "par maz datu",
      va_cr_no_image: "nav attēla", va_cr_too_small: "par mazu attēlā", va_cr_ir_monochrome: "IR (melnbalts) kadrs", va_cr_night: "nakts (vāja gaisma)", va_cr_error: "kļūda",
      va_cs_params: "no parametriem", va_cs_homography_focal: "homogrāfija + fokuss", va_cs_homography_selfcal: "homogrāfija, fokuss novērtēts",
    },
    ru: {
      va_title: "Атрибуты ТС (компьютерное зрение)", va_category: "Категория (ЕС)", va_heavy: "Тяжёлое (> 3,5 т)",
      va_over75: "Свыше 7,5 т", va_body: "Тип кузова", va_colour: "Цвет", va_dims: "Размеры (Д × Ш × В)",
      va_length: "Длина", va_width: "Ширина", va_height: "Высота", va_estimated: "оценка (не измерено)",
      va_measured: "измерено", va_enforcement: "Класс ограничения скорости", va_basis_attributes: "по размерам и категории",
      va_basis_coco: "по классу детектора", va_basis_doubt_lenient: "сомнение – применён мягкий класс (in dubio pro reo)",
      va_make: "Марка (классификатор)", va_method: "Метод", va_frames: "кадров", va_camera_model: "Модель камеры",
      va_latency: "Время расчёта", va_info_only: "Атрибуты информативны; класс тяжёлого ТС применяется только при высокой уверенности.",
      va_none: "Атрибуты недоступны.", va_m_multiview_fit: "подгонка модели по нескольким кадрам",
      va_m_single_view_fit: "модель по одному кадру", va_m_footprint: "ширина по следу (без модели камеры)", va_m_none: "—",
      va_heading_assumed: "направление движения принято",
      va_hints_btn: "Искать это ТС на другом конце участка", va_hints_title: "Возможные кандидаты (ReID)",
      va_hints_none: "Кандидатов нет (или данные уже удалены по сроку хранения).", va_hints_loading: "Поиск…",
      va_hints_err: "Не удалось загрузить кандидатов.",
      va_similarity: "Сходство внешнего вида", va_implied: "Средняя скорость", va_score: "Ранг", va_same_plate: "тот же номер",
      va_plate_read: "номер распознан", va_plate_unread: "номер не распознан", va_entry: "въезд", va_exit: "выезд",
      va_fleet_title: "Состав потока и проверка калибровки", va_calib_ok: "Калибровка соответствует (размеры легковых)",
      va_calib_suspect: "Калибровка, возможно, неточна – медианные размеры легковых отличаются от эталона",
      va_calib_insufficient: "Недостаточно данных для проверки калибровки", va_median: "медиана", va_reference: "эталон",
      va_n: "кол-во", va_categories: "Категории", va_bodies: "Кузова", va_colours: "Цвета",
      va_low_conf: "низкая уверенность", va_uncertain: "не определено надёжно", va_loading: "Загрузка…",
      va_fleet_empty: "За этот период наблюдений нет.", va_fleet_err: "Не удалось загрузить данные о составе потока.",
      va_dim: "Размер", va_ratio: "Отношение", va_status: "Статус",
      va_calib_caption: "Медианные размеры легковых (M1) против эталона",
      va_st_ok: "соответствует", va_st_suspect: "подозрительно", va_st_insufficient: "мало данных",
      va_cr_no_image: "нет изображения", va_cr_too_small: "слишком мал в кадре", va_cr_ir_monochrome: "ИК (чёрно-белый) кадр", va_cr_night: "ночь (слабое освещение)", va_cr_error: "ошибка",
      va_cs_params: "по параметрам", va_cs_homography_focal: "гомография + фокус", va_cs_homography_selfcal: "гомография, фокус оценён",
    },
    en: {
      va_title: "Vehicle attributes (computer vision)", va_category: "Category (EU)", va_heavy: "Heavy (> 3.5 t)",
      va_over75: "Over 7.5 t", va_body: "Body type", va_colour: "Colour", va_dims: "Dimensions (L × W × H)",
      va_length: "Length", va_width: "Width", va_height: "Height", va_estimated: "estimate (not measured)",
      va_measured: "measured", va_enforcement: "Speed-limit class", va_basis_attributes: "from dimensions and category",
      va_basis_coco: "from detector class", va_basis_doubt_lenient: "doubt – lenient class applied (in dubio pro reo)",
      va_make: "Make (classifier)", va_method: "Method", va_frames: "frames", va_camera_model: "Camera model",
      va_latency: "Compute time", va_info_only: "Attributes are informative; the heavy-vehicle class is used only with high confidence.",
      va_none: "No attributes available.", va_m_multiview_fit: "multi-frame model fit",
      va_m_single_view_fit: "single-frame model", va_m_footprint: "footprint width (no camera model)", va_m_none: "—",
      va_heading_assumed: "heading assumed",
      va_hints_btn: "Find this vehicle at the other end of the section", va_hints_title: "Possible candidates (ReID)",
      va_hints_none: "No candidates (or the data has already expired).", va_hints_loading: "Searching…",
      va_hints_err: "Could not load candidates.",
      va_similarity: "Appearance similarity", va_implied: "Average speed", va_score: "Rank", va_same_plate: "same plate",
      va_plate_read: "plate read", va_plate_unread: "plate not read", va_entry: "entry", va_exit: "exit",
      va_fleet_title: "Fleet composition and calibration check", va_calib_ok: "Calibration consistent (passenger-car dimensions)",
      va_calib_suspect: "Calibration may be off – median passenger-car dimensions differ from the reference",
      va_calib_insufficient: "Not enough data for a calibration check", va_median: "median", va_reference: "reference",
      va_n: "count", va_categories: "Categories", va_bodies: "Body types", va_colours: "Colours",
      va_low_conf: "low confidence", va_uncertain: "not reliably determined", va_loading: "Loading…",
      va_fleet_empty: "No observations in this period.", va_fleet_err: "Could not load fleet data.",
      va_dim: "Dimension", va_ratio: "Ratio", va_status: "Status",
      va_calib_caption: "Median passenger-car (M1) dimensions against the reference",
      va_st_ok: "consistent", va_st_suspect: "suspect", va_st_insufficient: "too little data",
      va_cr_no_image: "no image", va_cr_too_small: "too small in frame", va_cr_ir_monochrome: "IR (monochrome) frame", va_cr_night: "night (low light)", va_cr_error: "error",
      va_cs_params: "from parameters", va_cs_homography_focal: "homography + focal", va_cs_homography_selfcal: "homography, focal estimated",
    },
  };
  const CATS = {
    lv: { L: "L – motocikls", M1: "M1 – vieglais automobilis", N1: "N1 – kravas ≤ 3,5 t", "M2/M3": "M2/M3 – autobuss",
          N2: "N2 – kravas 3,5–12 t", N3: "N3 – kravas > 12 t", "N+O": "Vilcējs ar puspiekabi" },
    ru: { L: "L – мотоцикл", M1: "M1 – легковой", N1: "N1 – грузовой ≤ 3,5 т", "M2/M3": "M2/M3 – автобус",
          N2: "N2 – грузовой 3,5–12 т", N3: "N3 – грузовой > 12 т", "N+O": "Тягач с полуприцепом" },
    en: { L: "L – motorcycle", M1: "M1 – passenger car", N1: "N1 – goods ≤ 3.5 t", "M2/M3": "M2/M3 – bus",
          N2: "N2 – goods 3.5–12 t", N3: "N3 – goods > 12 t", "N+O": "Tractor + semi-trailer" },
  };
  const BODIES = {
    lv: { motorcycle: "motocikls", hatchback: "hečbeks", sedan: "sedans", estate: "universālis", suv: "apvidus (SUV)",
          pickup: "pikaps", van: "furgons", minibus: "mikroautobuss", bus: "autobuss", rigid_truck: "kravas auto",
          semi_trailer: "vilcējs ar puspiekabi", tractor: "vilcējs" },
    ru: { motorcycle: "мотоцикл", hatchback: "хэтчбек", sedan: "седан", estate: "универсал", suv: "внедорожник (SUV)",
          pickup: "пикап", van: "фургон", minibus: "микроавтобус", bus: "автобус", rigid_truck: "грузовик",
          semi_trailer: "тягач с полуприцепом", tractor: "тягач" },
    en: { motorcycle: "motorcycle", hatchback: "hatchback", sedan: "saloon", estate: "estate", suv: "SUV",
          pickup: "pickup", van: "van", minibus: "minibus", bus: "bus", rigid_truck: "rigid truck",
          semi_trailer: "articulated (semi-trailer)", tractor: "tractor unit" },
  };
  const COLOURS = {
    lv: { balta: "balta", melna: "melna", "pelēka": "pelēka", sudraba: "sudraba", sarkana: "sarkana", zila: "zila",
          "zaļa": "zaļa", dzeltena: "dzeltena", "oranža": "oranža", "brūna": "brūna", "bēša": "bēša", violeta: "violeta",
          "nenosakāma": "nenosakāma" },
    ru: { balta: "белый", melna: "чёрный", "pelēka": "серый", sudraba: "серебристый", sarkana: "красный", zila: "синий",
          "zaļa": "зелёный", dzeltena: "жёлтый", "oranža": "оранжевый", "brūna": "коричневый", "bēša": "бежевый",
          violeta: "фиолетовый", "nenosakāma": "не определяется" },
    en: { balta: "white", melna: "black", "pelēka": "grey", sudraba: "silver", sarkana: "red", zila: "blue",
          "zaļa": "green", dzeltena: "yellow", "oranža": "orange", "brūna": "brown", "bēša": "beige", violeta: "violet",
          "nenosakāma": "undeterminable" },
  };
  const SWATCH = { balta: "white", melna: "black", "pelēka": "grey", sudraba: "silver", sarkana: "red", zila: "blue",
                   "zaļa": "green", dzeltena: "yellow", "oranža": "orange", "brūna": "brown", "bēša": "beige",
                   violeta: "violet" };
  const VT = {
    lv: { plate_clone_suspect: "Iespējami klonēti numuri" },
    ru: { plate_clone_suspect: "Возможно клонированные номера" },
    en: { plate_clone_suspect: "Possible cloned plate" },
  };
  const FL = {
    lv: { registry_category_mismatch: "Kategorija neatbilst reģistram", registry_colour_mismatch: "Krāsa neatbilst reģistram",
          vehicle_class_from_attributes: "TL klase pēc izmēriem" },
    ru: { registry_category_mismatch: "Категория не совпадает с регистром", registry_colour_mismatch: "Цвет не совпадает с регистром",
          vehicle_class_from_attributes: "Класс ТС по размерам" },
    en: { registry_category_mismatch: "Category differs from registry", registry_colour_mismatch: "Colour differs from registry",
          vehicle_class_from_attributes: "Vehicle class from dimensions" },
  };

  // Savas atslēgas pievienojam kopējām vārdnīcām (i18n.js netiek mainīts)
  ["lv", "ru", "en"].forEach((lg) => {
    if (window.I18N) window.I18N[lg] = Object.assign(window.I18N[lg] || {}, STR[lg]);
    if (window.VTYPES) window.VTYPES[lg] = Object.assign(window.VTYPES[lg] || {}, VT[lg]);
    if (window.FLAGS) window.FLAGS[lg] = Object.assign(window.FLAGS[lg] || {}, FL[lg]);
  });

  const R = () => window.RADAR || {};
  const NB = " ";
  const lang = () => {
    const l = document.documentElement.lang;
    return STR[l] ? l : "lv";
  };
  const t = (k) => (R().t ? R().t(k) : (STR[lang()][k] || STR.lv[k] || k));
  // kods → teksts; ja vārdnīcā nav, paliek pats kods
  const tc = (prefix, code) => { const k = prefix + String(code || "").replace(/[^a-z0-9]+/gi, "_"); const s = t(k); return s === k ? String(code || "") : s; };
  const esc = (s) => (R().esc ? R().esc(s)
    : String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])));
  const shp = (kind, tone, o) => (R().shape ? R().shape(kind, tone, o || {}) : "");
  const ico = (name) => `<svg class="i i--16" aria-hidden="true"><use href="/static/icons.svg#i-${name}"/></svg>`;
  const pick = (tbl, k) => (k == null ? "—" : ((tbl[lang()] || {})[k] || tbl.lv[k] || k));
  const catName = (k) => (k === "?" ? t("va_uncertain") : pick(CATS, k));
  const bodyName = (k) => (k === "?" ? t("va_uncertain") : pick(BODIES, k));
  const colourName = (k) => pick(COLOURS, k);
  const num = (x, d = 2) => (x == null || !isFinite(x) ? "—"
    : R().fmtNum ? R().fmtNum(Number(x), d) : Number(x).toFixed(d));
  const pct = (x) => (x == null || !isFinite(x) ? "—" : `${num(x * 100, 0)}${NB}%`);
  const clamp01 = (p) => Math.max(0, Math.min(1, Number(p) || 0));
  const vclass = (k) => { const s = t("vc_" + k); return s === "vc_" + k ? String(k || "—") : s; };

  // Josla ir tikai vizuāla (aria-hidden); vērtību vienmēr nes blakus esošais teksts
  function bar(p, low) {
    return `<span class="va-bar${low ? " va-bar--low" : ""}" aria-hidden="true"><span class="va-bar__fill va-w${Math.round(clamp01(p) * 20) * 5}"></span></span>`;
  }
  /** Ticamība: zemai (< 60 %) pievieno brīdinājuma formu ar nosaukumu – ne tikai krāsu. withBar=false → tikai teksts. */
  function confHTML(p, withBar) {
    if (p == null || !isFinite(p)) return `<span class="va-conf muted">—</span>`;
    const low = clamp01(p) < 0.6;
    return `<span class="va-conf">${low ? shp("dia-cut", "caut", { label: t("va_low_conf") }) : ""}${withBar === false ? "" : bar(p, low)}<span class="va-conf__n">${pct(p)}</span></span>`;
  }

  function dimCell(key, d) {
    const v = d[key + "_m"], s = (d.sigma_m || {})[key], m = (d.measured || {})[key];
    return `<div class="va-dim ${m ? "va-dim--measured" : "va-dim--est"}">
      <span class="va-dim__l">${esc(t("va_" + key))}</span>
      <span class="va-dim__v">${num(v)}${v == null ? "" : `<span class="va-dim__u">${NB}m</span>`}</span>
      <span class="va-dim__s">${s != null && isFinite(s) ? `±${NB}${num(s)}${NB}m · ` : ""}${esc(m ? t("va_measured") : t("va_estimated"))}</span></div>`;
  }

  function swatch(name) {
    return `<span class="va-swatch ${SWATCH[name] ? `va-sw-${SWATCH[name]}` : "va-sw-unknown"}" aria-hidden="true"></span>`;
  }

  /** Pārkāpuma detalizētā skata bloks no measured.vehicle. opts.vid – pārkāpuma ID (ReID norādēm). */
  function vehicleHTML(veh, opts) {
    opts = opts || {};
    if (!veh) return `<section class="va va--empty" aria-label="${esc(t("va_title"))}"><p class="hint">${esc(t("va_none"))}</p></section>`;
    const d = veh.dims || {};
    const c = veh.colour || {};
    const enf = veh.enforcement || null;
    const top = (veh.category_top || []).map(([k, p]) => `<li>${esc(catName(k))} ${pct(p)}</li>`).join("");
    const cam = d.camera || null;
    const meta = [`${esc(t("va_method"))}: ${esc(t("va_m_" + (d.method || "none")))}`];
    if (d.frames) meta.push(`${num(d.frames, 0)} ${esc(t("va_frames"))}`);
    if (d.rms_px != null) meta.push(`RMS ${num(d.rms_px, 1)}${NB}px`);
    if (d.heading_assumed) meta.push(esc(t("va_heading_assumed")));
    return `<section class="va" aria-label="${esc(t("va_title"))}">
      <header class="va__head"><h3>${esc(t("va_title"))}</h3>${veh.version ? `<span class="va__ver">${esc(veh.version)}</span>` : ""}</header>
      <div class="va__grid">
        <dl class="dl va__kv">
          <dt>${esc(t("va_category"))}</dt>
          <dd><span class="va__v">${esc(catName(veh.category))}</span> ${confHTML(veh.category_conf)}
            ${top ? `<ul class="va__alt">${top}</ul>` : ""}</dd>
          <dt>${esc(t("va_heavy"))}</dt>
          <dd><span class="va-conf">${bar(veh.heavy_prob)}<span class="va-conf__n">${pct(veh.heavy_prob)}</span></span>
            <span class="va__sub">${esc(t("va_over75"))}: ${pct(veh.over_7_5t_prob)}</span></dd>
          <dt>${esc(t("va_body"))}</dt><dd><span class="va__v">${esc(bodyName(veh.body))}</span> ${confHTML(veh.body_conf, false)}</dd>
          <dt>${esc(t("va_colour"))}</dt><dd>${swatch(c.name)}<span class="va__v">${esc(colourName(c.name))}</span>
            ${c.conf != null && c.conf > 0 ? confHTML(c.conf, false) : ""}${c.reason ? `<span class="va__sub">${esc(tc("va_cr_", c.reason))}</span>` : ""}</dd>
          ${enf ? `<dt>${esc(t("va_enforcement"))}</dt><dd><span class="va__v">${esc(vclass(enf.limit_class))}</span>
            <span class="va__sub">${esc(t("va_basis_" + enf.basis))}</span></dd>` : ""}
          ${veh.make ? `<dt>${esc(t("va_make"))}</dt><dd><span class="va__v">${esc(veh.make.name)}</span> ${confHTML(veh.make.conf, false)}</dd>` : ""}
        </dl>
        <div class="va-dims" role="group" aria-label="${esc(t("va_dims"))}">
          ${dimCell("length", d)}${dimCell("width", d)}${dimCell("height", d)}
          <p class="hint va__meta"><span>${meta.join(" · ")}</span>
            ${cam ? `<span>${esc(t("va_camera_model"))}: f${NB}${num(cam.focal_px, 0)}${NB}px, h${NB}${num(cam.height_m, 1)}${NB}m, ${num(cam.tilt_deg, 1)}° (${esc(tc("va_cs_", cam.source))})</span>` : ""}
            ${veh.latency_ms != null ? `<span>${esc(t("va_latency"))}: ${num(veh.latency_ms, 1)}${NB}ms</span>` : ""}</p>
        </div>
      </div>
      <p class="hint va__note">${shp("circle", "info", { filled: false })}<span>${esc(t("va_info_only"))}</span></p>
      ${veh.obs && opts.vid ? `<div class="va-hints"><button type="button" class="btn va-hints-btn" data-va-hints="${esc(opts.vid)}">${ico("search")}<span>${esc(t("va_hints_btn"))}</span></button>
        <div class="va-hints-out" aria-live="polite"></div></div>` : ""}
    </section>`;
  }

  function fmtTs(ts) {
    if (R().fmtTime) return R().fmtTime(ts);
    try {
      return new Date(ts * 1000).toLocaleString(lang() === "en" ? "en-GB" : lang() === "ru" ? "ru-RU" : "lv-LV", { timeZone: "Europe/Riga" });
    } catch { return String(ts); }
  }

  function candHTML(c) {
    const img = c.has_image ? `<img class="va-cand__img" src="/api/reid/observations/${encodeURIComponent(c.uid)}/image" alt="" loading="lazy">`
      : `<span class="va-cand__img va-cand__img--none">${ico("camera")}</span>`;
    return `<li class="va-cand">${img}<div class="va-cand__body">
      <div class="va-cand__top"><strong>${esc(c.camera_id)}</strong><span class="num">${esc(fmtTs(c.ts))}</span>
        ${c.same_plate ? `<span class="chip chip--ok">${shp("circ-check", "ok", { filled: false })}${esc(t("va_same_plate"))}</span>` : ""}</div>
      <div class="va-cand__meta">${esc(catName(c.category))} · ${esc(bodyName(c.body))} · ${swatch(c.colour)}${esc(colourName(c.colour))} · ${esc(c.plate_read ? t("va_plate_read") : t("va_plate_unread"))}</div>
      <div class="va-cand__meta">${esc(t("va_similarity"))}: <span class="num">${c.similarity == null ? "—" : num(c.similarity, 2)}</span> · ${esc(t("va_implied"))}: <span class="num">${num(c.implied_kmh, 0)}${NB}km/h</span> · ${esc(t("va_score"))}: <span class="num">${num(c.score, 2)}</span></div>
    </div></li>`;
  }

  /** Ielādē ReID norādes pārkāpumam un attēlo konteinerā. */
  async function mountHints(container, vid) {
    if (!container || !R().api) return;
    container.setAttribute("aria-busy", "true");
    container.innerHTML = `<p class="loading-text">${esc(t("va_hints_loading"))}</p>`;
    try {
      const r = await R().api(`/api/reid/section_hints?violation_id=${encodeURIComponent(vid)}`);
      const notice = (r.notice || {})[lang()] || (r.notice || {}).lv || "";
      const secs = (r.sections || []).filter((s) => (s.candidates || []).length);
      container.innerHTML = `<h4>${esc(t("va_hints_title"))}</h4>
        ${notice ? `<p class="hint va__note">${shp("circle", "info", { filled: false })}<span>${esc(notice)}</span></p>` : ""}` +
        (secs.length ? secs.map((s) => `<div class="va-sec"><p class="va-sec__head">${esc(s.name || s.id)} · ${esc(t("va_" + s.role))}</p>
          <ol class="va-cands">${s.candidates.map(candHTML).join("")}</ol></div>`).join("")
          : `<p class="empty">${esc(t("va_hints_none"))}</p>`);
    } catch (e) {
      // 404 = novērojuma/indeksa nav (dati dzēsti vai nav ReID) → "nav kandidātu"; citas kļūdas nedrīkst izskatīties pēc tukša rezultāta
      container.innerHTML = e && e.status === 404 ? `<p class="empty">${esc(t("va_hints_none"))}</p>`
        : `<p class="notice notice--caut" role="alert">${shp("dia", "caut")}<span>${esc(t("va_hints_err"))}${e && e.message ? ` <span class="muted">(${esc(e.message)})</span>` : ""}</span></p>`;
    } finally {
      container.removeAttribute("aria-busy");
    }
  }

  // Daļas pa kategorijām: neitrāla josla (tā ir daļa, nevis statuss) + skaits tekstā
  function bars(obj, nameFn) {
    const ent = Object.entries(obj || {}).sort((a, b) => b[1] - a[1]);
    if (!ent.length) return `<p class="empty">—</p>`;
    const tot = ent.reduce((a, [, n]) => a + n, 0) || 1;
    return `<ul class="va-bars">${ent.map(([k, n]) =>
      `<li><span class="va-bars__l">${esc(nameFn(k))}</span>${bar(n / tot)}<span class="va-bars__n">${num(n, 0)}</span></li>`).join("")}</ul>`;
  }

  // Kalibrācijas pārbaudes statuss: forma + tonis + teksts
  const CAL = {
    ok: { shape: "circ-check", tone: "ok", filled: false, chip: "chip--ok", notice: "notice--ok" },
    suspect: { shape: "tri", tone: "high", filled: true, chip: "chip--high", notice: "va-calib--suspect" },
    insufficient: { shape: "circ-dash", tone: "off", filled: false, chip: "chip--off", notice: "" },
  };
  const calSt = (s) => CAL[s] || CAL.insufficient;
  const calShape = (s) => { const c = calSt(s); return shp(c.shape, c.tone, { filled: c.filled }); };

  /** Autoparka sastāvs un kalibrācijas pārbaude (supervisor+). container – #vaFleet (.panel). */
  async function mountFleet(container, cameraId, hours) {
    if (!container || !R().api) return;
    const q = new URLSearchParams({ hours: String(hours || 24) });
    if (cameraId) q.set("camera_id", cameraId);
    const head = (extra) => `<div class="panel__head va__head"><h2 id="vaFleetH">${esc(t("va_fleet_title"))}</h2>${extra || ""}</div>`;
    container.setAttribute("aria-busy", "true");
    container.innerHTML = `<section class="va va-fleet" aria-labelledby="vaFleetH">${head()}<p class="loading-text">${esc(t("va_loading"))}</p></section>`;
    try {
      const f = await R().api(`/api/attributes/fleet?${q}`);
      const cc = f.calibration_check || {};
      const st = CAL[cc.status] ? cc.status : "insufficient";
      const rows = Object.entries(cc.by_dim || {}).map(([k, c]) => {
        const s = CAL[c.status] ? c.status : "insufficient";
        // statuss uzreiz aiz nosaukuma, lai šaurā ekrānā tas redzams bez ritināšanas
        return `<tr><th scope="row">${esc(t("va_" + k.replace(/_m$/, "")))}</th>
          <td><span class="chip ${calSt(s).chip}">${calShape(s)}${esc(t("va_st_" + s))}</span></td>
          <td class="num">${num(c.median)}</td><td class="num">${num(c.reference)}</td><td class="num">${c.ratio == null ? "—" : num(c.ratio, 3)}</td><td class="num">${num(c.n, 0)}</td></tr>`;
      }).join("");
      container.innerHTML = `<section class="va va-fleet" aria-labelledby="vaFleetH">
        ${head(`<span class="hint">${esc(t("va_n"))}: <span class="num">${num(f.n || 0, 0)}</span></span>`)}
        <p class="notice va-calib ${calSt(st).notice}">${calShape(st)}<span>${esc(t("va_calib_" + st))}</span></p>
        ${rows ? `<div class="tbl-wrap"><table class="tbl va-tbl"><caption class="sr-only">${esc(t("va_calib_caption"))}</caption>
          <thead><tr><th scope="col">${esc(t("va_dim"))}</th><th scope="col">${esc(t("va_status"))}</th><th scope="col" class="num">${esc(t("va_median"))}, m</th><th scope="col" class="num">${esc(t("va_reference"))}, m</th>
            <th scope="col" class="num">${esc(t("va_ratio"))}</th><th scope="col" class="num">${esc(t("va_n"))}</th></tr></thead>
          <tbody>${rows}</tbody></table></div>` : ""}
        ${f.n ? `<div class="va-grid3">
          <div><h3>${esc(t("va_categories"))}</h3>${bars(f.categories, catName)}</div>
          <div><h3>${esc(t("va_bodies"))}</h3>${bars(f.bodies, bodyName)}</div>
          <div><h3>${esc(t("va_colours"))}</h3>${bars(f.colours, colourName)}</div></div>` : `<p class="empty">${esc(t("va_fleet_empty"))}</p>`}
      </section>`;
    } catch (e) {
      container.innerHTML = `<section class="va va-fleet" aria-labelledby="vaFleetH">${head()}
        <p class="notice notice--caut" role="alert">${shp("dia", "caut")}<span>${esc(t("va_fleet_err"))}${e && e.message ? ` <span class="muted">(${esc(e.message)})</span>` : ""}</span></p></section>`;
    } finally {
      container.removeAttribute("aria-busy");
    }
  }

  // Deleģēta poga "Meklēt posma otrā galā" (strādā jebkurā skatā, kur ievietots vehicleHTML)
  document.addEventListener("click", (ev) => {
    const b = ev.target.closest && ev.target.closest("[data-va-hints]");
    if (!b) return;
    ev.preventDefault();
    const box = b.closest(".va-hints");
    const out = box && box.querySelector(".va-hints-out");
    if (!out) return;
    b.disabled = true;
    mountHints(out, b.dataset.vaHints).finally(() => { b.disabled = false; });
  });

  window.RADAR_ATTR = { vehicleHTML, mountHints, mountFleet, catName, bodyName, colourName };
})();
