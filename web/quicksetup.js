/* AI RADAR — ātrā iestatīšana ("kamera darbā dažās minūtēs"): 1) vieta kartē + ceļš un ātruma zona no
   OpenStreetMap, 2) automātiskā kalibrācija no satiksmes (tiešraide ar pārklājumu, kvalitātes gaisma),
   3) režīms: monitorings vai sodi (tikai pēc izturētas kontrolattāluma pārbaudes vai kontrolbrauciena).
   Globāli: QuickSetupUI = { open(cid?), decorate(root), modeChip(item) }.
   Izmanto window.RADAR = { api, toast, t, S (me, cams, sys, clockSkew), loadCameras, shape, fmtNum, fmtTime, openCalib },
   neobligāti window.L (Leaflet; bez tā — tikai koordinātu lauki), window.Dialogs, window.CalibStudio. Stili: quicksetup.css (qs-). */
(function () {
  "use strict";

  const TR = {
    lv: {
      qs_title: "Ātrā iestatīšana", qs_action: "Ātrā iestatīšana", qs_close: "Aizvērt", qs_steps: "Iestatīšanas soļi",
      qs_step1: "Vieta", qs_step2: "Automātiskā kalibrācija", qs_step3: "Režīms", qs_step_done: "pabeigts",
      qs_loading: "Ielādē…", qs_warn: "Uzmanību", qs_ok: "Kārtībā", qs_next: "Turpināt", qs_back: "Atpakaļ", qs_done: "Gatavs", qs_cancel: "Atcelt",
      qs_readonly: "Skatīšanās režīms — izmaiņas var veikt tikai administrators.",
      qs_pick: "Izvēlieties kameru", qs_pick_cam: "Kamera", qs_pick_none: "Nav nevienas kameras. Vispirms pievienojiet kameru.",
      qs_map_hint: "Noklikšķiniet kartē, kur atrodas kamera. Pēc tam velciet bultu virzienā, kurp kamera skatās.",
      qs_map_label: "Karte kameras vietas norādīšanai", qs_map_none: "Karte nav pieejama — ievadiet koordinātas laukos zemāk.",
      qs_pin: "Kameras vieta (velciet, lai pārvietotu)", qs_hdl: "Skata virziens (velciet)",
      qs_lat: "Platums", qs_lon: "Garums", qs_hdg: "Skata virziens, °", qs_hdg_h: "0° — ziemeļi, 90° — austrumi, 180° — dienvidi, 270° — rietumi.",
      qs_road_idle: "Norādiet vietu kartē — sistēma atradīs ceļu un ieteiks ātruma ierobežojumu.",
      qs_road_loading: "Meklē ceļu…", qs_road_offline: "Ceļu datubāze nav pieejama",
      qs_road_offline_d: "Bezsaistes režīms: izvēlieties zonu un ātrumu pats pēc ceļa zīmēm.",
      qs_road_unnamed: "Ceļš bez nosaukuma", qs_road_none: "Tuvumā ceļš netika atrasts — izvēlieties zonu pats.",
      qs_road_zone: "Ieteiktā zona", qs_road_limit: "Atļautais ātrums", qs_road_sign: "pēc zīmes", qs_road_season: "Sezonāls",
      qs_road_place: "Apdzīvota vieta", qs_road_lanes: "Joslas (OSM)", qs_road_dist: "{d} m no punkta",
      qs_road_verify: "Ieteikums no OpenStreetMap — pārbaudiet pēc ceļa zīmēm uz vietas.",
      qs_apply_proposal: "Izmantot ieteikumu", qs_proposal_applied: "Ieteikums ievietots formā.",
      qs_conf_high: "Ticamība augsta", qs_conf_medium: "Ticamība vidēja", qs_conf_low: "Ticamība zema — noteikti pārbaudiet",
      qs_b_osm_living_street: "OSM: dzīvojamā zona", qs_b_osm_motorway: "OSM: automaģistrāle — pārbaudiet, vai ir zīme 552",
      qs_b_osm_maxspeed_urban: "OSM: apdzīvotas vietas ātruma ierobežojums", qs_b_osm_maxspeed_rural: "OSM: ārpus apdzīvotas vietas ierobežojums",
      qs_b_osm_inside_place: "Vieta atrodas apdzīvotas vietas robežās", qs_b_osm_landuse: "Apkārtnē ir apbūve",
      qs_b_osm_residential_road: "Dzīvojamā rajona iela", qs_b_osm_outside_place: "Ārpus apdzīvotas vietas",
      qs_b_no_road_data: "Nav ceļa datu", qs_b_osm_surface_gravel: "Segums: grants",
      qs_b_osm_maxspeed_default: "Norādītais ātrums sakrīt ar vispārējo ierobežojumu", qs_b_osm_maxspeed_sign: "Ceļa zīme nosaka citu ātrumu",
      qs_b_osm_maxspeed_multiple: "Ceļam ir vairāki ierobežojumi — pārbaudiet uz vietas",
      qs_season_suggest: "Iespējams sezonāls ierobežojums {s} — atzīmējiet to, ja ir ceļa zīme.",
      qs_zone: "Zona", qs_zone_h: "Nosaka likumā noteikto ātrumu, ja nav citas zīmes.",
      qs_z_urban: "Apdzīvota vieta", qs_z_residential_zone: "Dzīvojamā zona", qs_z_rural_paved: "Ārpus apdzīvotas vietas (asfalts)",
      qs_z_rural_gravel: "Ārpus apdzīvotas vietas (grants)", qs_z_motorway: "Automaģistrāle",
      qs_posted: "Ātrums pēc ceļa zīmes, km/h", qs_posted_h: "Aizpildiet tikai, ja zīme nosaka citu ātrumu nekā zonā ({d} km/h).",
      qs_limit: "Atļautais ātrums vieglajiem: {v} km/h", qs_limit_season: "Sezonā: {s}",
      qs_season: "Sezonāls ierobežojums", qs_season_on: "Ir ceļa zīme ar sezonālu ātrumu", qs_season_v: "Ātrums, km/h",
      qs_season_from: "No (MM-DD)", qs_season_to: "Līdz (MM-DD)", qs_season_fmt: "{v} km/h no {f} līdz {t}",
      qs_road_t: "Ceļš", qs_road_t_h: "Piem., A2 vai Brīvības iela.", qs_place_t: "Vieta", qs_place_t_h: "Apdzīvota vieta vai orientieris.",
      qs_height: "Kameras augstums virs ceļa, m", qs_height_h: "Ja zināms — uzlabo attālumu un ātruma precizitāti.",
      qs_more: "Papildu parametri", qs_lane: "Joslas platums, m", qs_lane_h: "Ja zināms (parasti 3,0–3,75 m).",
      qs_start: "Sākt mācīšanos", qs_start_again: "Sākt mācīšanos no jauna", qs_starting: "Sāk mācīšanos…",
      qs_v_title: "Pārbaudiet laukus", qs_v_coords: "Ievadiet gan platumu, gan garumu (vai atstājiet abus tukšus).",
      qs_v_heading: "Virzienam jābūt no 0 līdz 360°.", qs_v_posted: "Ātrumam jābūt veselam skaitlim no 5 līdz 250 km/h.",
      qs_v_season_v: "Sezonālajam ātrumam jābūt no 5 līdz 250 km/h.", qs_v_mmdd: "Datums formātā MM-DD, piem., 03-01.",
      qs_v_height: "Augstumam jābūt no 1 līdz 40 m.", qs_v_lane: "Joslas platumam jābūt no 2,2 līdz 5,5 m.",
      qs_learn_intro: "Sistēma vēro satiksmi un pati nosaka mērogu, joslas un mērīšanas zonu. Parasti tas aizņem 1–5 minūtes.",
      qs_bg_hint: "Logu var aizvērt — mācīšanās turpināsies fonā.",
      qs_live_alt: "Kameras tiešraide ar kalibrācijas pārklājumu", qs_live_none: "Tiešraide nav pieejama (kamera nav palaista). Mācīšanās notiek fonā.",
      qs_layers: "Pārklājuma slāņi", qs_layer_traj: "Trajektorijas", qs_layer_lanes: "Joslas", qs_layer_zone: "Mērīšanas zona", qs_layer_grid: "Režģis 5 m un horizonts",
      qs_s_collecting: "Mācās no satiksmes…", qs_s_analysing: "Analizē…", qs_s_ready: "Rezultāts gatavs", qs_s_low_traffic: "Par maz satiksmes",
      qs_s_failed: "Neizdevās", qs_s_stopped: "Apturēts",
      qs_sd_collecting: "Gaida pietiekami daudz garu, taisnu braucienu.", qs_sd_analysing: "Aprēķina kalibrāciju no savāktajām trajektorijām.",
      qs_sd_ready: "Pārbaudiet kvalitāti un piemērojiet kalibrāciju.",
      qs_sd_low_traffic: "Neizdevās savākt pietiekami daudz braucienu. Mēģiniet vēlāk, kad satiksme ir lielāka.",
      qs_sd_failed: "Automātiskā kalibrācija neizdevās. Mēģiniet vēlreiz vai izmantojiet profesionālo kalibrāciju.",
      qs_sd_stopped: "Mācīšanās apturēta.",
      qs_tracks: "Derīgas trajektorijas: {n} (vajag vismaz {of})", qs_k_plates: "Redzētas numura zīmes", qs_k_time: "Laiks", qs_k_source: "Avots", qs_k_analyses: "Aprēķini",
      qs_src_worker: "kameras darba plūsma", qs_src_own: "atsevišķa video analīze",
      qs_ae_auto_few_tracks: "Pagaidām par maz derīgu trajektoriju.", qs_ae_auto_no_vp: "Vēl neizdodas noteikt ceļa virzienu (perspektīvu).",
      qs_ae_auto_no_scale: "Vēl neizdodas noteikt mērogu.", qs_ae_solve_failed: "Aprēķins neizdevās.", qs_ae_other: "Pagaidām nav rezultāta ({code}).",
      qs_feed_error: "Video avota kļūda: {e}", qs_no_session: "Nav aktīvas mācīšanās. Atgriezieties pie 1. soļa un sāciet.",
      qs_q_green: "Labs", qs_q_amber: "Pieņemams", qs_q_red: "Nepietiekams", qs_quality: "Kvalitāte",
      qs_qd_green: "Kalibrācija der monitoringam. Sodiem vēl jāveic pārbaude 3. solī.",
      qs_qd_amber: "Der monitoringam ar piesardzību. Ieteicams pagaidīt vēl vai norādīt kameras augstumu.",
      qs_qd_red: "Rezultāts nav uzticams. Turpiniet mācīšanos vai izmantojiet profesionālo kalibrāciju.",
      qs_r_no_result: "Automātiskā kalibrācija vēl nav izdevusies.", qs_r_uncertain: "Rezultāts ir ļoti nedrošs — vajag vairāk satiksmes.",
      qs_r_somewhat_uncertain: "Rezultāts ir daļēji nedrošs — ieteicams pagaidīt vēl.",
      qs_r_speeds_implausible: "Izmērītie ātrumi izskatās neticami — mērogs, iespējams, kļūdains.",
      qs_r_scale_uncertain: "Attālumu mēroga nenoteiktība ir liela.", qs_r_speed_noise: "Ātruma mērījumi ir trokšņaini.",
      qs_r_no_zone: "Neizdevās atrast piemērotu mērīšanas zonu.",
      qs_r_scale_from_car_size: "Mērogs noteikts tikai pēc automašīnu izmēra — norādiet kameras augstumu, lai uzlabotu.",
      qs_r_height_mismatch: "Norādītais augstums ({given} m) atšķiras no aprēķinātā ({estimated} m).",
      qs_r_no_lanes: "Joslas neizdevās noteikt.", qs_r_mixed_lane: "Vienā joslā redzama kustība abos virzienos — pārbaudiet joslas.",
      qs_r_lane_width_mismatch: "Aprēķinātais joslas platums ({estimated} m) atšķiras no norādītā ({given} m).",
      qs_r_zone_short: "Mērīšanas zona ir par īsu ({length_m} m).", qs_r_far_too_small: "Zonas tālākā daļa kadrā ir par sīku.",
      qs_est_h: "Aprēķinātais augstums", qs_est_tilt: "Slīpums", qs_est_fov: "Redzes leņķis", qs_est_lanes: "Joslas",
      qs_est_zone: "Mērīšanas zonas garums", qs_est_speed: "Mediānais ātrums", qs_est_u95: "Ātruma nenoteiktība (95 %)", qs_est_scale: "Mērogs pēc",
      qs_scale_plates: "numura zīmēm", qs_scale_car_width: "automašīnu platuma", qs_scale_mounting_height: "kameras augstuma",
      qs_ack: "Saprotu, ka kvalitāte ir nepietiekama. Piemērot tikai monitoringam (sodi paliek bloķēti līdz izturētai pārbaudei).",
      qs_stop: "Apturēt", qs_restart: "Sākt no jauna", qs_apply: "Piemērot kalibrāciju", qs_to_mode: "Uz režīmu",
      qs_applied: "Kalibrācija v{v} piemērota. Režīms: monitorings.", qs_applied_v: "Piemērota kā kalibrācijas versija v{v}.",
      qs_apply_early: "Mācīšanās vēl turpinās — rezultāts var uzlaboties.",
      qs_mode_mon: "Monitorings", qs_mode_mon_d: "Mēra ātrumu un vāc statistiku. Sodu lietas netiek veidotas.",
      qs_mode_enf: "Sodi", qs_mode_enf_d: "Ātruma pārkāpumi kļūst par lietām pārskatīšanai.",
      qs_on: "Ieslēgts", qs_on_locked: "Ieslēgts, bet bloķēts — lietas netiek veidotas",
      qs_to_mon: "Pārslēgt uz monitoringu", qs_to_enf: "Ieslēgt sodus",
      qs_lock_not_calibrated: "Kamera nav kalibrēta.", qs_lock_not_verified: "Kalibrācija vēl nav pārbaudīta. Veiciet vienu no pārbaudēm zemāk.",
      qs_lock_verification_failed: "Pēdējā pārbaude nav izturēta. Atkārtojiet pārbaudi.",
      qs_lock_calibration_changed: "Kalibrācija mainīta pēc pārbaudes — pārbaude jāatkārto.",
      qs_lock_verification_expired: "Pārbaude ir novecojusi. Atkārtojiet pārbaudi.",
      qs_legacy: "Šī kamera iestatīta bez ātrās iestatīšanas, tāpēc sodu režīms netiek bloķēts automātiski. Izvēloties režīmu šeit, ieslēgsies aizsardzība: sodi tikai pēc izturētas pārbaudes.",
      qs_verify_h: "Pārbaude sodiem",
      qs_verify_intro: "Pirms sodu ieslēgšanas pierādiet, ka kalibrācija mēra pareizi. Pietiek ar vienu izturētu pārbaudi; tā derīga {d} dienas un tikai šai kalibrācijai.",
      qs_v_none: "Pārbaude vēl nav veikta.", qs_v_last: "Pēdējā pārbaude: {m}, {at}, {by}",
      qs_v_err_pct: "kļūda {e} %, pieļaujams ±{tol} %", qs_v_err_kmh: "kļūda {e} km/h, pieļaujams ±{tol} km/h",
      qs_v_expires: "derīga līdz {at}", qs_v_expired_at: "novecoja {at}", qs_passed: "izturēta", qs_failed: "nav izturēta",
      qs_va_h: "Kontrolattālums",
      qs_va_d: "Ar mērlenti izmēriet attālumu starp diviem punktiem uz ceļa (piem., līnijas sākums un beigas, vismaz 5 m). Atzīmējiet abus punktus kadrā (vispirms A, tad B) un ievadiet izmērītos metrus. Pieļaujamā kļūda ±2 %.",
      qs_snap_alt: "Kameras kadrs punktu atzīmēšanai — noklikšķiniet punktus A un B", qs_snap_none: "Kadrs nav pieejams — kamerai jādarbojas.",
      qs_snap_new: "Jauns kadrs", qs_pts_clear: "Notīrīt punktus", qs_pts_legend: "Punktu koordinātas (% no kadra platuma un augstuma)",
      qs_ax: "A x, %", qs_ay: "A y, %", qs_bx: "B x, %", qs_by: "B y, %",
      qs_va_dist: "Izmērītais attālums, m", qs_va_dist_h: "Vismaz 5 m. Jo garāks attālums, jo precīzāka pārbaude.",
      qs_check: "Pārbaudīt", qs_va_need_pts: "Atzīmējiet kadrā abus punktus — A un B.", qs_va_need_dist: "Ievadiet attālumu no 5 līdz 1000 m.",
      qs_va_res: "Sistēma: {m} m, mērlente: {d} m — kļūda {e} % (pieļaujams ±{tol} %).",
      qs_vb_h: "Kontrolbrauciens", qs_vb_s1: "Izbrauciet cauri mērīšanas zonai ar nemainīgu ātrumu (vismaz 20 km/h).",
      qs_vb_s2: "Uzreiz pēc tam nospiediet “Tikko izbraucu”.", qs_vb_s3: "Ievadiet GPS ātrumu un nospiediet “Pārbaudīt”.",
      qs_vb_now: "Tikko izbraucu", qs_vb_ts_none: "Laiks nav atzīmēts — tiks izmantots pašreizējais.", qs_vb_ts: "Atzīmētais laiks: {at}",
      qs_vb_gps: "GPS ātrums, km/h", qs_vb_gps_h: "Ātrums, ko rādīja GPS, šķērsojot zonu.",
      qs_vb_pick: "Izvēlēties caurbraukšanu sarakstā (neobligāti)", qs_vb_auto: "Automātiski — tuvākā laikā", qs_vb_refresh: "Atjaunot sarakstu",
      qs_vb_empty: "Pēdējo caurbraukšanu nav (saraksts pildās, kamēr kamera darbojas).", qs_vb_list: "Pēdējās caurbraukšanas",
      qs_vb_time: "Laiks", qs_vb_cls: "Klase", qs_vb_valid: "Derīgs", qs_vb_pick_col: "Izvēle", qs_yes: "jā", qs_no: "nē",
      qs_vb_note: "Piezīme (neobligāti)", qs_vb_need_gps: "Ievadiet GPS ātrumu no 20 līdz 300 km/h.",
      qs_vb_res: "Sistēma: {m} km/h, GPS: {g} km/h — kļūda {e} km/h (pieļaujams ±{tol} km/h).", qs_vb_when: "Caurbraukšana {at} (starpība {dt} s).",
      qs_check_ok: "Pārbaude izturēta", qs_check_bad: "Pārbaude nav izturēta", qs_check_ok_next: "Tagad var ieslēgt sodus.",
      qs_check_bad_next: "Sodi paliek bloķēti. Pārbaudiet mērījumu un atkārtojiet vai uzlabojiet kalibrāciju.",
      qs_cr_too_short: "Attālums par īsu (vismaz {min_m} m).",
      qs_cr_beyond_horizon: "Punkts ir aiz horizonta — izvēlieties punktus uz ceļa tuvāk kamerai.",
      qs_cr_error_too_large: "Kļūda pārsniedz pieļaujamo.", qs_cr_too_slow: "Braucienam jābūt vismaz {min_kmh} km/h.",
      qs_cr_no_passage: "Šajā laikā (±3 min) netika atrasta caurbraukšana ar izmērītu ātrumu.",
      qs_cr_passage_not_valid: "Sistēma šo mērījumu atzīmēja kā nederīgu.",
      qs_enf_confirm_t: "Ieslēgt sodus?", qs_enf_confirm: "Kamerai “{n}” ātruma pārkāpumi tiks reģistrēti kā lietas pārskatīšanai.",
      qs_enf_on: "Sodi ieslēgti.", qs_mon_on: "Režīms: monitorings.",
      qs_pro: "Profesionālā kalibrācija", qs_pro_d: "Precīzai kalibrācijai ar kontrolpunktiem un mērījumiem.",
      qs_chip_mon: "Monitorings", qs_chip_enf: "Sodi", qs_chip_locked: "Sodi bloķēti", qs_chip_learning: "Mācās",
      qs_e_already_running: "Mācīšanās jau notiek.", qs_e_busy: "Sistēma aizņemta: vienlaikus var notikt ne vairāk kā {max} mācīšanās. Mēģiniet vēlāk.",
      qs_e_no_session: "Nav mācīšanās sesijas.", qs_e_no_result: "Vēl nav rezultāta, ko piemērot.",
      qs_e_rating_red_ack_required: "Kvalitāte nepietiekama — apstipriniet, ka saprotat.", qs_e_not_calibrated: "Kamera nav kalibrēta.",
      qs_e_enforcement_locked: "Sodus nevar ieslēgt: {r}", qs_e_bad_input: "Nederīga vērtība ({field}).", qs_e_bad_coordinates: "Nederīgas koordinātas.",
      qs_e_invalid: "Nederīgi dati.", qs_e_forbidden: "Nepietiekamas tiesības.", qs_e_code: "Kļūda: {code}", qs_e_generic: "Neizdevās.",
      qs_e_busy_generic: "Pārāk daudz pieprasījumu — mēģiniet pēc brīža.",
      qs_e_version_conflict: "Kalibrāciju tikko mainīja kāds cits. Atjaunojiet skatu un mēģiniet vēlreiz.",
      qs_e_bad_camera_id: "Nederīgs kameras identifikators.", qs_e_not_found: "Kamera vai dati vairs nav atrodami.",
      qs_e_too_large: "Pieprasījums ir par lielu.", qs_e_starting: "Sistēma vēl startē — mēģiniet pēc brīža.",
      qs_e_network: "Nav savienojuma ar serveri. Pārbaudiet tīklu un mēģiniet vēlreiz.",
      qs_s_applied: "Kalibrācija piemērota", qs_sd_applied: "Rezultāts saglabāts kā kameras kalibrācija. Turpiniet ar režīma izvēli.",
      qs_lead: "Kamera darbā dažās minūtēs: norādiet vietu, ļaujiet sistēmai mācīties no satiksmes un izvēlieties režīmu.",
    },
    ru: {
      qs_title: "Быстрая настройка", qs_action: "Быстрая настройка", qs_close: "Закрыть", qs_steps: "Шаги настройки",
      qs_step1: "Место", qs_step2: "Автоматическая калибровка", qs_step3: "Режим", qs_step_done: "завершён",
      qs_loading: "Загрузка…", qs_warn: "Внимание", qs_ok: "Готово", qs_next: "Далее", qs_back: "Назад", qs_done: "Готово", qs_cancel: "Отмена",
      qs_readonly: "Режим просмотра — изменения может вносить только администратор.",
      qs_pick: "Выберите камеру", qs_pick_cam: "Камера", qs_pick_none: "Камер нет. Сначала добавьте камеру.",
      qs_map_hint: "Щёлкните на карте место установки камеры. Затем перетащите стрелку в сторону, куда смотрит камера.",
      qs_map_label: "Карта для указания места камеры", qs_map_none: "Карта недоступна — введите координаты в поля ниже.",
      qs_pin: "Место камеры (перетащите)", qs_hdl: "Направление обзора (перетащите)",
      qs_lat: "Широта", qs_lon: "Долгота", qs_hdg: "Направление обзора, °", qs_hdg_h: "0° — север, 90° — восток, 180° — юг, 270° — запад.",
      qs_road_idle: "Укажите место на карте — система найдёт дорогу и предложит ограничение скорости.",
      qs_road_loading: "Поиск дороги…", qs_road_offline: "База дорог недоступна",
      qs_road_offline_d: "Автономный режим: выберите зону и скорость сами по дорожным знакам.",
      qs_road_unnamed: "Дорога без названия", qs_road_none: "Поблизости дорога не найдена — выберите зону сами.",
      qs_road_zone: "Предлагаемая зона", qs_road_limit: "Разрешённая скорость", qs_road_sign: "по знаку", qs_road_season: "Сезонное",
      qs_road_place: "Населённый пункт", qs_road_lanes: "Полосы (OSM)", qs_road_dist: "{d} м от точки",
      qs_road_verify: "Предложение из OpenStreetMap — проверьте по дорожным знакам на месте.",
      qs_apply_proposal: "Использовать предложение", qs_proposal_applied: "Предложение подставлено в форму.",
      qs_conf_high: "Достоверность высокая", qs_conf_medium: "Достоверность средняя", qs_conf_low: "Достоверность низкая — обязательно проверьте",
      qs_b_osm_living_street: "OSM: жилая зона", qs_b_osm_motorway: "OSM: автомагистраль — проверьте наличие знака 552",
      qs_b_osm_maxspeed_urban: "OSM: ограничение населённого пункта", qs_b_osm_maxspeed_rural: "OSM: ограничение вне населённого пункта",
      qs_b_osm_inside_place: "Место в границах населённого пункта", qs_b_osm_landuse: "Рядом застройка",
      qs_b_osm_residential_road: "Улица жилого района", qs_b_osm_outside_place: "Вне населённого пункта",
      qs_b_no_road_data: "Нет данных о дороге", qs_b_osm_surface_gravel: "Покрытие: гравий",
      qs_b_osm_maxspeed_default: "Указанная скорость совпадает с общим ограничением", qs_b_osm_maxspeed_sign: "Знак устанавливает другую скорость",
      qs_b_osm_maxspeed_multiple: "На дороге несколько ограничений — проверьте на месте",
      qs_season_suggest: "Возможно сезонное ограничение {s} — отметьте, если есть знак.",
      qs_zone: "Зона", qs_zone_h: "Определяет скорость по закону, если нет другого знака.",
      qs_z_urban: "Населённый пункт", qs_z_residential_zone: "Жилая зона", qs_z_rural_paved: "Вне населённого пункта (асфальт)",
      qs_z_rural_gravel: "Вне населённого пункта (гравий)", qs_z_motorway: "Автомагистраль",
      qs_posted: "Скорость по знаку, км/ч", qs_posted_h: "Заполните, только если знак устанавливает скорость, отличную от зоны ({d} км/ч).",
      qs_limit: "Разрешённая скорость для легковых: {v} км/ч", qs_limit_season: "В сезон: {s}",
      qs_season: "Сезонное ограничение", qs_season_on: "Есть знак с сезонной скоростью", qs_season_v: "Скорость, км/ч",
      qs_season_from: "С (ММ-ДД)", qs_season_to: "По (ММ-ДД)", qs_season_fmt: "{v} км/ч с {f} по {t}",
      qs_road_t: "Дорога", qs_road_t_h: "Напр., A2 или ул. Бривибас.", qs_place_t: "Место", qs_place_t_h: "Населённый пункт или ориентир.",
      qs_height: "Высота камеры над дорогой, м", qs_height_h: "Если известна — повышает точность расстояний и скорости.",
      qs_more: "Дополнительные параметры", qs_lane: "Ширина полосы, м", qs_lane_h: "Если известна (обычно 3,0–3,75 м).",
      qs_start: "Начать обучение", qs_start_again: "Начать обучение заново", qs_starting: "Запуск обучения…",
      qs_v_title: "Проверьте поля", qs_v_coords: "Введите и широту, и долготу (или оставьте обе пустыми).",
      qs_v_heading: "Направление должно быть от 0 до 360°.", qs_v_posted: "Скорость — целое число от 5 до 250 км/ч.",
      qs_v_season_v: "Сезонная скорость — от 5 до 250 км/ч.", qs_v_mmdd: "Дата в формате ММ-ДД, напр. 03-01.",
      qs_v_height: "Высота — от 1 до 40 м.", qs_v_lane: "Ширина полосы — от 2,2 до 5,5 м.",
      qs_learn_intro: "Система наблюдает за движением и сама определяет масштаб, полосы и зону измерения. Обычно это занимает 1–5 минут.",
      qs_bg_hint: "Окно можно закрыть — обучение продолжится в фоне.",
      qs_live_alt: "Трансляция камеры с наложением калибровки", qs_live_none: "Трансляция недоступна (камера не запущена). Обучение идёт в фоне.",
      qs_layers: "Слои наложения", qs_layer_traj: "Траектории", qs_layer_lanes: "Полосы", qs_layer_zone: "Зона измерения", qs_layer_grid: "Сетка 5 м и горизонт",
      qs_s_collecting: "Обучение на трафике…", qs_s_analysing: "Анализ…", qs_s_ready: "Результат готов", qs_s_low_traffic: "Слишком мало трафика",
      qs_s_failed: "Не удалось", qs_s_stopped: "Остановлено",
      qs_sd_collecting: "Ожидание достаточного числа длинных прямых проездов.", qs_sd_analysing: "Расчёт калибровки по собранным траекториям.",
      qs_sd_ready: "Проверьте качество и примените калибровку.",
      qs_sd_low_traffic: "Не удалось собрать достаточно проездов. Повторите позже, когда трафик будет больше.",
      qs_sd_failed: "Автоматическая калибровка не удалась. Повторите или используйте профессиональную калибровку.",
      qs_sd_stopped: "Обучение остановлено.",
      qs_tracks: "Пригодные траектории: {n} (нужно не менее {of})", qs_k_plates: "Замечено номеров", qs_k_time: "Время", qs_k_source: "Источник", qs_k_analyses: "Расчёты",
      qs_src_worker: "поток камеры", qs_src_own: "отдельный анализ видео",
      qs_ae_auto_few_tracks: "Пока мало пригодных траекторий.", qs_ae_auto_no_vp: "Пока не удаётся определить направление дороги (перспективу).",
      qs_ae_auto_no_scale: "Пока не удаётся определить масштаб.", qs_ae_solve_failed: "Расчёт не удался.", qs_ae_other: "Пока нет результата ({code}).",
      qs_feed_error: "Ошибка источника видео: {e}", qs_no_session: "Нет активного обучения. Вернитесь к шагу 1 и начните.",
      qs_q_green: "Хорошее", qs_q_amber: "Приемлемое", qs_q_red: "Недостаточное", qs_quality: "Качество",
      qs_qd_green: "Калибровка пригодна для мониторинга. Для штрафов нужна проверка на шаге 3.",
      qs_qd_amber: "Пригодно для мониторинга с осторожностью. Лучше подождать ещё или указать высоту камеры.",
      qs_qd_red: "Результат ненадёжен. Продолжите обучение или используйте профессиональную калибровку.",
      qs_r_no_result: "Автоматическая калибровка пока не удалась.", qs_r_uncertain: "Результат очень неуверенный — нужно больше трафика.",
      qs_r_somewhat_uncertain: "Результат частично неуверенный — лучше подождать ещё.",
      qs_r_speeds_implausible: "Измеренные скорости неправдоподобны — возможно, неверный масштаб.",
      qs_r_scale_uncertain: "Велика неопределённость масштаба расстояний.", qs_r_speed_noise: "Измерения скорости зашумлены.",
      qs_r_no_zone: "Не удалось найти подходящую зону измерения.",
      qs_r_scale_from_car_size: "Масштаб определён только по размеру автомобилей — укажите высоту камеры.",
      qs_r_height_mismatch: "Указанная высота ({given} м) отличается от расчётной ({estimated} м).",
      qs_r_no_lanes: "Не удалось определить полосы.", qs_r_mixed_lane: "В одной полосе движение в обе стороны — проверьте полосы.",
      qs_r_lane_width_mismatch: "Расчётная ширина полосы ({estimated} м) отличается от указанной ({given} м).",
      qs_r_zone_short: "Зона измерения слишком короткая ({length_m} м).", qs_r_far_too_small: "Дальняя часть зоны в кадре слишком мелкая.",
      qs_est_h: "Расчётная высота", qs_est_tilt: "Наклон", qs_est_fov: "Угол обзора", qs_est_lanes: "Полосы",
      qs_est_zone: "Длина зоны измерения", qs_est_speed: "Медианная скорость", qs_est_u95: "Неопределённость скорости (95 %)", qs_est_scale: "Масштаб по",
      qs_scale_plates: "номерным знакам", qs_scale_car_width: "ширине автомобилей", qs_scale_mounting_height: "высоте камеры",
      qs_ack: "Понимаю, что качество недостаточное. Применить только для мониторинга (штрафы заблокированы до успешной проверки).",
      qs_stop: "Остановить", qs_restart: "Начать заново", qs_apply: "Применить калибровку", qs_to_mode: "К режиму",
      qs_applied: "Калибровка v{v} применена. Режим: мониторинг.", qs_applied_v: "Применена как версия калибровки v{v}.",
      qs_apply_early: "Обучение продолжается — результат может улучшиться.",
      qs_mode_mon: "Мониторинг", qs_mode_mon_d: "Измеряет скорость и собирает статистику. Дела о штрафах не создаются.",
      qs_mode_enf: "Штрафы", qs_mode_enf_d: "Нарушения скорости становятся делами для проверки.",
      qs_on: "Включено", qs_on_locked: "Включено, но заблокировано — дела не создаются",
      qs_to_mon: "Переключить на мониторинг", qs_to_enf: "Включить штрафы",
      qs_lock_not_calibrated: "Камера не откалибрована.", qs_lock_not_verified: "Калибровка ещё не проверена. Выполните одну из проверок ниже.",
      qs_lock_verification_failed: "Последняя проверка не пройдена. Повторите проверку.",
      qs_lock_calibration_changed: "Калибровка изменена после проверки — проверку нужно повторить.",
      qs_lock_verification_expired: "Проверка устарела. Повторите проверку.",
      qs_legacy: "Эта камера настроена без быстрой настройки, поэтому режим штрафов не блокируется автоматически. Выбор режима здесь включит защиту: штрафы только после успешной проверки.",
      qs_verify_h: "Проверка для штрафов",
      qs_verify_intro: "Перед включением штрафов докажите, что калибровка измеряет верно. Достаточно одной успешной проверки; она действует {d} дней и только для этой калибровки.",
      qs_v_none: "Проверка ещё не выполнялась.", qs_v_last: "Последняя проверка: {m}, {at}, {by}",
      qs_v_err_pct: "ошибка {e} %, допустимо ±{tol} %", qs_v_err_kmh: "ошибка {e} км/ч, допустимо ±{tol} км/ч",
      qs_v_expires: "действует до {at}", qs_v_expired_at: "устарела {at}", qs_passed: "пройдена", qs_failed: "не пройдена",
      qs_va_h: "Контрольное расстояние",
      qs_va_d: "Измерьте рулеткой расстояние между двумя точками на дороге (напр., начало и конец линии разметки, не менее 5 м). Отметьте обе точки в кадре (сначала A, затем B) и введите метры. Допустимая ошибка ±2 %.",
      qs_snap_alt: "Кадр камеры для отметки точек — щёлкните точки A и B", qs_snap_none: "Кадр недоступен — камера должна работать.",
      qs_snap_new: "Новый кадр", qs_pts_clear: "Очистить точки", qs_pts_legend: "Координаты точек (% от ширины и высоты кадра)",
      qs_ax: "A x, %", qs_ay: "A y, %", qs_bx: "B x, %", qs_by: "B y, %",
      qs_va_dist: "Измеренное расстояние, м", qs_va_dist_h: "Не менее 5 м. Чем длиннее, тем точнее проверка.",
      qs_check: "Проверить", qs_va_need_pts: "Отметьте в кадре обе точки — A и B.", qs_va_need_dist: "Введите расстояние от 5 до 1000 м.",
      qs_va_res: "Система: {m} м, рулетка: {d} м — ошибка {e} % (допустимо ±{tol} %).",
      qs_vb_h: "Контрольный проезд", qs_vb_s1: "Проедьте через зону измерения с постоянной скоростью (не менее 20 км/ч).",
      qs_vb_s2: "Сразу после этого нажмите «Только что проехал».", qs_vb_s3: "Введите скорость по GPS и нажмите «Проверить».",
      qs_vb_now: "Только что проехал", qs_vb_ts_none: "Время не отмечено — будет использовано текущее.", qs_vb_ts: "Отмеченное время: {at}",
      qs_vb_gps: "Скорость по GPS, км/ч", qs_vb_gps_h: "Скорость, которую показывал GPS при проезде зоны.",
      qs_vb_pick: "Выбрать проезд из списка (необязательно)", qs_vb_auto: "Автоматически — ближайший по времени", qs_vb_refresh: "Обновить список",
      qs_vb_empty: "Последних проездов нет (список пополняется, пока камера работает).", qs_vb_list: "Последние проезды",
      qs_vb_time: "Время", qs_vb_cls: "Класс", qs_vb_valid: "Пригоден", qs_vb_pick_col: "Выбор", qs_yes: "да", qs_no: "нет",
      qs_vb_note: "Примечание (необязательно)", qs_vb_need_gps: "Введите скорость по GPS от 20 до 300 км/ч.",
      qs_vb_res: "Система: {m} км/ч, GPS: {g} км/ч — ошибка {e} км/ч (допустимо ±{tol} км/ч).", qs_vb_when: "Проезд {at} (разница {dt} с).",
      qs_check_ok: "Проверка пройдена", qs_check_bad: "Проверка не пройдена", qs_check_ok_next: "Теперь можно включить штрафы.",
      qs_check_bad_next: "Штрафы остаются заблокированными. Проверьте измерение и повторите или улучшите калибровку.",
      qs_cr_too_short: "Расстояние слишком короткое (не менее {min_m} м).",
      qs_cr_beyond_horizon: "Точка за горизонтом — выберите точки на дороге ближе к камере.",
      qs_cr_error_too_large: "Ошибка превышает допустимую.", qs_cr_too_slow: "Скорость проезда — не менее {min_kmh} км/ч.",
      qs_cr_no_passage: "В это время (±3 мин) не найден проезд с измеренной скоростью.",
      qs_cr_passage_not_valid: "Система отметила это измерение как непригодное.",
      qs_enf_confirm_t: "Включить штрафы?", qs_enf_confirm: "Для камеры «{n}» нарушения скорости будут регистрироваться как дела для проверки.",
      qs_enf_on: "Штрафы включены.", qs_mon_on: "Режим: мониторинг.",
      qs_pro: "Профессиональная калибровка", qs_pro_d: "Точная калибровка по контрольным точкам и измерениям.",
      qs_chip_mon: "Мониторинг", qs_chip_enf: "Штрафы", qs_chip_locked: "Штрафы заблокированы", qs_chip_learning: "Обучение",
      qs_e_already_running: "Обучение уже идёт.", qs_e_busy: "Система занята: одновременно возможно не более {max} обучений. Повторите позже.",
      qs_e_no_session: "Нет сеанса обучения.", qs_e_no_result: "Ещё нет результата для применения.",
      qs_e_rating_red_ack_required: "Качество недостаточное — подтвердите, что понимаете.", qs_e_not_calibrated: "Камера не откалибрована.",
      qs_e_enforcement_locked: "Нельзя включить штрафы: {r}", qs_e_bad_input: "Недопустимое значение ({field}).", qs_e_bad_coordinates: "Недопустимые координаты.",
      qs_e_invalid: "Недопустимые данные.", qs_e_forbidden: "Недостаточно прав.", qs_e_code: "Ошибка: {code}", qs_e_generic: "Не удалось.",
      qs_e_busy_generic: "Слишком много запросов — повторите через минуту.",
      qs_e_version_conflict: "Калибровку только что изменил кто-то другой. Обновите вид и повторите.",
      qs_e_bad_camera_id: "Недопустимый идентификатор камеры.", qs_e_not_found: "Камера или данные больше не найдены.",
      qs_e_too_large: "Слишком большой запрос.", qs_e_starting: "Система ещё запускается — повторите через минуту.",
      qs_e_network: "Нет связи с сервером. Проверьте сеть и повторите.",
      qs_s_applied: "Калибровка применена", qs_sd_applied: "Результат сохранён как калибровка камеры. Перейдите к выбору режима.",
      qs_lead: "Камера в работе за несколько минут: укажите место, дайте системе обучиться на трафике и выберите режим.",
    },
    en: {
      qs_title: "Quick setup", qs_action: "Quick setup", qs_close: "Close", qs_steps: "Setup steps",
      qs_step1: "Location", qs_step2: "Automatic calibration", qs_step3: "Mode", qs_step_done: "done",
      qs_loading: "Loading…", qs_warn: "Warning", qs_ok: "OK", qs_next: "Continue", qs_back: "Back", qs_done: "Done", qs_cancel: "Cancel",
      qs_readonly: "View only — only an administrator can make changes.",
      qs_pick: "Choose a camera", qs_pick_cam: "Camera", qs_pick_none: "There are no cameras. Add a camera first.",
      qs_map_hint: "Click the map where the camera is. Then drag the arrow towards where the camera is looking.",
      qs_map_label: "Map for placing the camera", qs_map_none: "The map is unavailable — enter the coordinates below.",
      qs_pin: "Camera location (drag to move)", qs_hdl: "Viewing direction (drag)",
      qs_lat: "Latitude", qs_lon: "Longitude", qs_hdg: "Viewing direction, °", qs_hdg_h: "0° north, 90° east, 180° south, 270° west.",
      qs_road_idle: "Place the camera on the map — the system will find the road and suggest the speed limit.",
      qs_road_loading: "Looking up the road…", qs_road_offline: "Road database unavailable",
      qs_road_offline_d: "Offline: choose the zone and speed yourself from the road signs.",
      qs_road_unnamed: "Unnamed road", qs_road_none: "No road found nearby — choose the zone yourself.",
      qs_road_zone: "Suggested zone", qs_road_limit: "Speed limit", qs_road_sign: "signed", qs_road_season: "Seasonal",
      qs_road_place: "Settlement", qs_road_lanes: "Lanes (OSM)", qs_road_dist: "{d} m from the point",
      qs_road_verify: "Suggestion from OpenStreetMap — check it against the road signs on site.",
      qs_apply_proposal: "Use suggestion", qs_proposal_applied: "Suggestion filled into the form.",
      qs_conf_high: "High confidence", qs_conf_medium: "Medium confidence", qs_conf_low: "Low confidence — please check",
      qs_b_osm_living_street: "OSM: residential zone", qs_b_osm_motorway: "OSM: motorway — check for sign 552",
      qs_b_osm_maxspeed_urban: "OSM: built-up area limit", qs_b_osm_maxspeed_rural: "OSM: outside built-up area limit",
      qs_b_osm_inside_place: "Inside a settlement boundary", qs_b_osm_landuse: "Built-up land nearby",
      qs_b_osm_residential_road: "Residential street", qs_b_osm_outside_place: "Outside a settlement",
      qs_b_no_road_data: "No road data", qs_b_osm_surface_gravel: "Surface: gravel",
      qs_b_osm_maxspeed_default: "Tagged speed equals the general limit", qs_b_osm_maxspeed_sign: "A sign sets a different speed",
      qs_b_osm_maxspeed_multiple: "The road has several limits — check on site",
      qs_season_suggest: "A seasonal limit {s} is possible — tick it if there is a sign.",
      qs_zone: "Zone", qs_zone_h: "Sets the statutory speed when no other sign applies.",
      qs_z_urban: "Built-up area", qs_z_residential_zone: "Residential zone", qs_z_rural_paved: "Outside built-up area (paved)",
      qs_z_rural_gravel: "Outside built-up area (gravel)", qs_z_motorway: "Motorway",
      qs_posted: "Signed speed, km/h", qs_posted_h: "Fill in only if a sign sets a speed different from the zone ({d} km/h).",
      qs_limit: "Speed limit for cars: {v} km/h", qs_limit_season: "In season: {s}",
      qs_season: "Seasonal limit", qs_season_on: "There is a sign with a seasonal speed", qs_season_v: "Speed, km/h",
      qs_season_from: "From (MM-DD)", qs_season_to: "To (MM-DD)", qs_season_fmt: "{v} km/h from {f} to {t}",
      qs_road_t: "Road", qs_road_t_h: "E.g. A2 or Brīvības iela.", qs_place_t: "Place", qs_place_t_h: "Settlement or landmark.",
      qs_height: "Camera height above the road, m", qs_height_h: "If known — improves distance and speed accuracy.",
      qs_more: "More parameters", qs_lane: "Lane width, m", qs_lane_h: "If known (usually 3.0–3.75 m).",
      qs_start: "Start learning", qs_start_again: "Restart learning", qs_starting: "Starting…",
      qs_v_title: "Check the fields", qs_v_coords: "Enter both latitude and longitude (or leave both empty).",
      qs_v_heading: "Direction must be 0–360°.", qs_v_posted: "Speed must be a whole number from 5 to 250 km/h.",
      qs_v_season_v: "Seasonal speed must be 5–250 km/h.", qs_v_mmdd: "Date as MM-DD, e.g. 03-01.",
      qs_v_height: "Height must be 1–40 m.", qs_v_lane: "Lane width must be 2.2–5.5 m.",
      qs_learn_intro: "The system watches traffic and works out the scale, lanes and measurement zone by itself. This usually takes 1–5 minutes.",
      qs_bg_hint: "You can close this window — learning continues in the background.",
      qs_live_alt: "Live camera view with calibration overlay", qs_live_none: "Live view unavailable (camera not running). Learning continues in the background.",
      qs_layers: "Overlay layers", qs_layer_traj: "Trajectories", qs_layer_lanes: "Lanes", qs_layer_zone: "Measurement zone", qs_layer_grid: "5 m grid and horizon",
      qs_s_collecting: "Learning from traffic…", qs_s_analysing: "Analysing…", qs_s_ready: "Result ready", qs_s_low_traffic: "Too little traffic",
      qs_s_failed: "Failed", qs_s_stopped: "Stopped",
      qs_sd_collecting: "Waiting for enough long, straight passes.", qs_sd_analysing: "Computing the calibration from collected trajectories.",
      qs_sd_ready: "Check the quality and apply the calibration.",
      qs_sd_low_traffic: "Not enough passes were collected. Try again when there is more traffic.",
      qs_sd_failed: "Automatic calibration failed. Try again or use professional calibration.",
      qs_sd_stopped: "Learning stopped.",
      qs_tracks: "Usable trajectories: {n} (at least {of} needed)", qs_k_plates: "Plates seen", qs_k_time: "Time", qs_k_source: "Source", qs_k_analyses: "Computations",
      qs_src_worker: "camera pipeline", qs_src_own: "separate video analysis",
      qs_ae_auto_few_tracks: "Not enough usable trajectories yet.", qs_ae_auto_no_vp: "Road direction (perspective) not found yet.",
      qs_ae_auto_no_scale: "Scale not found yet.", qs_ae_solve_failed: "Computation failed.", qs_ae_other: "No result yet ({code}).",
      qs_feed_error: "Video source error: {e}", qs_no_session: "No learning in progress. Go back to step 1 and start.",
      qs_q_green: "Good", qs_q_amber: "Acceptable", qs_q_red: "Insufficient", qs_quality: "Quality",
      qs_qd_green: "Good enough for monitoring. Fines still require a check in step 3.",
      qs_qd_amber: "Usable for monitoring with care. Waiting longer or entering the camera height may help.",
      qs_qd_red: "The result is not reliable. Keep learning or use professional calibration.",
      qs_r_no_result: "Automatic calibration has not succeeded yet.", qs_r_uncertain: "The result is very uncertain — more traffic is needed.",
      qs_r_somewhat_uncertain: "The result is somewhat uncertain — waiting longer is advised.",
      qs_r_speeds_implausible: "Measured speeds look implausible — the scale may be wrong.",
      qs_r_scale_uncertain: "The distance scale is quite uncertain.", qs_r_speed_noise: "Speed measurements are noisy.",
      qs_r_no_zone: "No suitable measurement zone was found.",
      qs_r_scale_from_car_size: "Scale comes only from car sizes — enter the camera height to improve it.",
      qs_r_height_mismatch: "The entered height ({given} m) differs from the estimate ({estimated} m).",
      qs_r_no_lanes: "Lanes could not be detected.", qs_r_mixed_lane: "Traffic in both directions in one lane — check the lanes.",
      qs_r_lane_width_mismatch: "Estimated lane width ({estimated} m) differs from the entered one ({given} m).",
      qs_r_zone_short: "The measurement zone is too short ({length_m} m).", qs_r_far_too_small: "The far end of the zone is too small in the image.",
      qs_est_h: "Estimated height", qs_est_tilt: "Tilt", qs_est_fov: "Field of view", qs_est_lanes: "Lanes",
      qs_est_zone: "Measurement zone length", qs_est_speed: "Median speed", qs_est_u95: "Speed uncertainty (95 %)", qs_est_scale: "Scale from",
      qs_scale_plates: "number plates", qs_scale_car_width: "car width", qs_scale_mounting_height: "camera height",
      qs_ack: "I understand the quality is insufficient. Apply for monitoring only (fines stay locked until a check passes).",
      qs_stop: "Stop", qs_restart: "Start again", qs_apply: "Apply calibration", qs_to_mode: "To mode",
      qs_applied: "Calibration v{v} applied. Mode: monitoring.", qs_applied_v: "Applied as calibration version v{v}.",
      qs_apply_early: "Learning is still running — the result may improve.",
      qs_mode_mon: "Monitoring", qs_mode_mon_d: "Measures speed and collects statistics. No fine cases are created.",
      qs_mode_enf: "Fines", qs_mode_enf_d: "Speeding violations become cases for review.",
      qs_on: "On", qs_on_locked: "On, but locked — no cases are created",
      qs_to_mon: "Switch to monitoring", qs_to_enf: "Turn on fines",
      qs_lock_not_calibrated: "The camera is not calibrated.", qs_lock_not_verified: "The calibration has not been checked yet. Do one of the checks below.",
      qs_lock_verification_failed: "The last check failed. Repeat the check.",
      qs_lock_calibration_changed: "The calibration changed after the check — repeat the check.",
      qs_lock_verification_expired: "The check has expired. Repeat the check.",
      qs_legacy: "This camera was set up without quick setup, so fines are not locked automatically. Choosing a mode here turns on the safeguard: fines only after a passed check.",
      qs_verify_h: "Check before fines",
      qs_verify_intro: "Before turning on fines, prove that the calibration measures correctly. One passed check is enough; it is valid for {d} days and only for this calibration.",
      qs_v_none: "No check has been done yet.", qs_v_last: "Last check: {m}, {at}, {by}",
      qs_v_err_pct: "error {e} %, allowed ±{tol} %", qs_v_err_kmh: "error {e} km/h, allowed ±{tol} km/h",
      qs_v_expires: "valid until {at}", qs_v_expired_at: "expired {at}", qs_passed: "passed", qs_failed: "failed",
      qs_va_h: "Control distance",
      qs_va_d: "Measure the distance between two points on the road with a tape (e.g. start and end of a line marking, at least 5 m). Mark both points in the image (A first, then B) and enter the metres. Allowed error ±2 %.",
      qs_snap_alt: "Camera frame for marking points — click points A and B", qs_snap_none: "No frame available — the camera must be running.",
      qs_snap_new: "New frame", qs_pts_clear: "Clear points", qs_pts_legend: "Point coordinates (% of frame width and height)",
      qs_ax: "A x, %", qs_ay: "A y, %", qs_bx: "B x, %", qs_by: "B y, %",
      qs_va_dist: "Measured distance, m", qs_va_dist_h: "At least 5 m. The longer, the more precise the check.",
      qs_check: "Check", qs_va_need_pts: "Mark both points — A and B — in the image.", qs_va_need_dist: "Enter a distance from 5 to 1000 m.",
      qs_va_res: "System: {m} m, tape: {d} m — error {e} % (allowed ±{tol} %).",
      qs_vb_h: "Verification drive", qs_vb_s1: "Drive through the measurement zone at a steady speed (at least 20 km/h).",
      qs_vb_s2: "Right after that, press “Just passed”.", qs_vb_s3: "Enter the GPS speed and press “Check”.",
      qs_vb_now: "Just passed", qs_vb_ts_none: "No time marked — the current time will be used.", qs_vb_ts: "Marked time: {at}",
      qs_vb_gps: "GPS speed, km/h", qs_vb_gps_h: "The speed the GPS showed while crossing the zone.",
      qs_vb_pick: "Pick the pass from the list (optional)", qs_vb_auto: "Automatic — closest in time", qs_vb_refresh: "Refresh list",
      qs_vb_empty: "No recent passes (the list fills while the camera runs).", qs_vb_list: "Recent passes",
      qs_vb_time: "Time", qs_vb_cls: "Class", qs_vb_valid: "Valid", qs_vb_pick_col: "Pick", qs_yes: "yes", qs_no: "no",
      qs_vb_note: "Note (optional)", qs_vb_need_gps: "Enter a GPS speed from 20 to 300 km/h.",
      qs_vb_res: "System: {m} km/h, GPS: {g} km/h — error {e} km/h (allowed ±{tol} km/h).", qs_vb_when: "Pass at {at} ({dt} s apart).",
      qs_check_ok: "Check passed", qs_check_bad: "Check failed", qs_check_ok_next: "You can now turn on fines.",
      qs_check_bad_next: "Fines stay locked. Check the measurement and repeat, or improve the calibration.",
      qs_cr_too_short: "Distance too short (at least {min_m} m).",
      qs_cr_beyond_horizon: "A point is beyond the horizon — pick points on the road closer to the camera.",
      qs_cr_error_too_large: "The error exceeds the allowed limit.", qs_cr_too_slow: "Drive at least {min_kmh} km/h.",
      qs_cr_no_passage: "No pass with a measured speed was found at that time (±3 min).",
      qs_cr_passage_not_valid: "The system marked this measurement as not valid.",
      qs_enf_confirm_t: "Turn on fines?", qs_enf_confirm: "For camera “{n}”, speeding violations will be recorded as cases for review.",
      qs_enf_on: "Fines turned on.", qs_mon_on: "Mode: monitoring.",
      qs_pro: "Professional calibration", qs_pro_d: "Precise calibration with control points and measurements.",
      qs_chip_mon: "Monitoring", qs_chip_enf: "Fines", qs_chip_locked: "Fines locked", qs_chip_learning: "Learning",
      qs_e_already_running: "Learning is already running.", qs_e_busy: "System busy: at most {max} learning sessions can run at once. Try later.",
      qs_e_no_session: "No learning session.", qs_e_no_result: "There is no result to apply yet.",
      qs_e_rating_red_ack_required: "Quality is insufficient — confirm that you understand.", qs_e_not_calibrated: "The camera is not calibrated.",
      qs_e_enforcement_locked: "Fines cannot be turned on: {r}", qs_e_bad_input: "Invalid value ({field}).", qs_e_bad_coordinates: "Invalid coordinates.",
      qs_e_invalid: "Invalid data.", qs_e_forbidden: "Insufficient rights.", qs_e_code: "Error: {code}", qs_e_generic: "Failed.",
      qs_e_busy_generic: "Too many requests — try again in a moment.",
      qs_e_version_conflict: "Someone else has just changed the calibration. Refresh and try again.",
      qs_e_bad_camera_id: "Invalid camera identifier.", qs_e_not_found: "The camera or data can no longer be found.",
      qs_e_too_large: "The request is too large.", qs_e_starting: "The system is still starting — try again in a moment.",
      qs_e_network: "No connection to the server. Check the network and try again.",
      qs_s_applied: "Calibration applied", qs_sd_applied: "The result is saved as the camera calibration. Continue with choosing the mode.",
      qs_lead: "Camera working in a few minutes: mark the location, let the system learn from traffic and choose the mode.",
    },
  };
  const I = window.I18N || (window.I18N = { lv: {}, ru: {}, en: {} });
  ["lv", "ru", "en"].forEach((l) => { I[l] = I[l] || {}; Object.assign(I[l], TR[l]); });

  /* ------------------------------------------------------------------------------- palīgi */
  const R = () => window.RADAR || {};
  const t = (k) => (R().t ? R().t(k) : TR.lv[k] || k);
  const tf = (k, o = {}) => t(k).replace(/\{(\w+)\}/g, (_, n) => (o[n] ?? ""));
  const tk = (k, fb, o) => { const s = t(k); return s === k ? fb : (o ? tf(k, o) : s); };
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const enc = encodeURIComponent;
  const api = (p, o) => R().api(p, o);
  const post = (p, b) => api(p, { method: "POST", body: JSON.stringify(b || {}) });
  const icon = (n, cls = "i--16") => `<svg class="i ${cls}" aria-hidden="true"><use href="/static/icons.svg#i-${n}"/></svg>`;
  const shape = (k, tone, o = {}) => (R().shape ? R().shape(k, tone, o) : "");
  const num = (v, d = 0) => (v == null || v === "" || !isFinite(v) ? "—" : R().fmtNum ? R().fmtNum(v, d) : Number(v).toFixed(d));
  const when = (ts) => (ts ? (R().fmtTime ? R().fmtTime(ts) : new Date(ts * 1000).toLocaleString()) : "—");
  const isoTs = (s) => { const v = Date.parse(s || ""); return isFinite(v) ? v / 1000 : null; };
  const fin = (v) => (typeof v === "number" && isFinite(v) ? v : null);
  const mmss = (s) => { s = Math.max(0, Math.round(+s || 0)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
  const isAdmin = () => (((R().S || {}).me) || {}).role === "admin";
  const CID = /^[A-Za-z0-9_-]{1,64}$/;
  const MMDD = /^(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$/;
  const LIVE = new Set(["collecting", "analysing"]);
  const BLANK = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7";
  const NB = " ";

  function errObj(e) {
    try {
      const j = JSON.parse(e && e.message);
      if (Array.isArray(j)) return { code: "invalid", params: {} };
      if (j && typeof j === "object" && j.code) return j;
    } catch { /* teksts, nevis JSON */ }
    return null;
  }
  function lockText(r) { return tk(`qs_lock_${r}`, t("qs_lock_not_verified")); }
  function errText(e) {
    const j = errObj(e);
    if (j) {
      const p = j.params || {};
      if (j.code === "enforcement_locked") return tf("qs_e_enforcement_locked", { r: lockText(p.reason) });
      // "busy" bez {max} nāk no ceļu meklēšanas ātruma ierobežotāja, nevis no mācīšanās sesiju limita
      if (j.code === "busy" && p.max == null) return t("qs_e_busy_generic");
      return tk(`qs_e_${j.code}`, tf("qs_e_code", { code: j.code }), p);
    }
    // aizmugure ar teksta detail atbild tikai latviski — lietotājam rādām lokalizētu tekstu pēc statusa
    const ST = { 400: "qs_e_invalid", 403: "qs_e_forbidden", 404: "qs_e_not_found", 413: "qs_e_too_large", 429: "qs_e_busy_generic", 503: "qs_e_starting" };
    const s = e && e.status;
    if (ST[s]) return t(ST[s]);
    if (e && s == null && (e.name === "TypeError" || /fetch|network/i.test(e.message || ""))) return t("qs_e_network");
    return (e && e.message) || t("qs_e_generic");
  }
  const zoneName = (z) => tk(`qs_z_${z}`, z || "—");
  const ddmm = (s) => (MMDD.test(s || "") ? `${s.slice(3)}.${s.slice(0, 2)}.` : String(s || ""));
  const seasonText = (s) => (s ? tf("qs_season_fmt", { v: s.value, f: ddmm(s.from), t: ddmm(s.to) }) : "");
  const defLimit = (type) => { const z = ((st && st.zt && st.zt.items) || []).find((x) => x.type === type); return z ? z.default_kmh : null; };
  const notice = (tone, html) => {
    const k = { ok: "circ-check", caut: "tri", info: "circ", off: "sq" }[tone] || "circ";
    return `<div class="notice notice--${tone} qs-notice">${shape(k, tone, { size: 16 })}<div>${html}</div></div>`;
  };

  /* ------------------------------------------------------------------------------- stāvoklis */
  let st = null;
  const OV = { at: 0, items: null, p: null };
  const q = (sel) => (st && st.dlg ? st.dlg.querySelector(sel) : null);
  const qa = (sel) => (st && st.dlg ? Array.from(st.dlg.querySelectorAll(sel)) : []);

  function open(cid) {
    if (!R().api) return;
    if (st) close(true);
    st = { cid: null, step: 0, status: null, zt: null, place: {}, zoneTouched: false, lookup: null, lseq: 0, ltimer: 0, timer: 0,
      ack: false, ackRating: null, lastSt: null, footSig: "", lastStart: null, opener: document.activeElement,
      va: { a: null, b: null }, vb: { ts: null, track: null }, map: null, pin: null, hdl: null, hline: null, cone: null, dragHdl: false };
    build();
    if (cid && CID.test(String(cid))) load(String(cid));
    else renderPick();
  }

  function build() {
    const d = document.createElement("dialog");
    d.className = "qs";
    d.setAttribute("aria-labelledby", "qsTitle");
    d.innerHTML = `<header class="qs-head"><div class="qs-head__t"><h2 id="qsTitle">${esc(t("qs_title"))}</h2><span class="qs-head__cam" id="qsCam"></span></div>
        <button type="button" class="btn btn--ghost qs-x" data-qs="close">${icon("x")}<span>${esc(t("qs_close"))}</span></button></header>
      <nav class="qs-steps" aria-label="${esc(t("qs_steps"))}"><ol>${[1, 2, 3].map((n) => `<li><button type="button" class="qs-step" data-step="${n}" disabled>
        <span class="qs-step__mark" aria-hidden="true">${n}</span><span class="qs-step__label">${esc(t(`qs_step${n}`))}</span><span class="sr-only qs-step__done"></span></button></li>`).join("")}</ol></nav>
      <div class="qs-body" id="qsBody"></div>
      <footer class="qs-foot"><div class="qs-msg" id="qsMsg" role="status" aria-live="polite"></div><div class="qs-foot__btns" id="qsFoot"></div></footer>`;
    document.body.appendChild(d);
    d.addEventListener("cancel", (e) => { e.preventDefault(); close(); });
    d.querySelector('[data-qs="close"]').onclick = () => close();
    d.querySelectorAll("[data-step]").forEach((b) => { b.onclick = () => go(+b.dataset.step); });
    st.dlg = d;
    d.showModal();
  }

  function stopMedia(root) {
    (root || (st && st.dlg) || document).querySelectorAll("img[data-live]").forEach((i) => { i.onerror = null; i.onload = null; i.src = BLANK; });
  }

  function close(silent) {
    if (!st) return;
    const s = st;
    st = null;
    clearTimeout(s.timer);
    clearTimeout(s.ltimer);
    if (s.dlg) stopMedia(s.dlg);
    if (s.map) { try { s.map.remove(); } catch { /* jau noņemta */ } }
    if (s.dlg) { try { s.dlg.close(); } catch { /* */ } s.dlg.remove(); }
    OV.at = 0;
    if (!silent && R().loadCameras) R().loadCameras();
    if (!silent && s.opener && s.opener.isConnected && typeof s.opener.focus === "function") s.opener.focus();
  }

  function setBody(html) { const b = q("#qsBody"); if (b) { b.innerHTML = html; b.scrollTop = 0; } return b; }
  function setFoot(btns, sig) {
    const f = q("#qsFoot");
    if (!f) return;
    if (sig != null && sig === st.footSig) return;
    st.footSig = sig == null ? "" : sig;
    const had = f.contains(document.activeElement) ? document.activeElement.dataset.qs : null;
    f.innerHTML = btns.filter(Boolean).join("");
    if (had) { const b = f.querySelector(`[data-qs="${had}"]`) || f.querySelector(".btn--primary"); if (b && !b.disabled) b.focus(); }
  }
  function msg(text, kind) {
    const m = q("#qsMsg");
    if (!m) return;
    m.className = `qs-msg${kind ? ` qs-msg--${kind}` : ""}`;
    const sh = kind === "bad" ? shape("tri", "high", { label: t("qs_warn") }) : kind === "good" ? shape("circ-check", "ok", { label: t("qs_ok") }) : "";
    m.innerHTML = text ? `${sh}<span>${esc(text)}</span>` : "";
  }
  const roNotice = () => (isAdmin() ? "" : notice("info", `<p>${esc(t("qs_readonly"))}</p>`));
  const fld = (id, label, input, hint) => `<div class="field qs-field"><label for="${id}">${esc(label)}</label>${input}${hint ? `<span class="field__hint" id="${id}H">${esc(hint)}</span>` : ""}</div>`;
  const numIn = (id, o = {}) => `<input id="${id}" class="input-num" type="number" inputmode="decimal"${o.min != null ? ` min="${o.min}"` : ""}${o.max != null ? ` max="${o.max}"` : ""} step="${o.step || "any"}"${o.ph != null ? ` placeholder="${esc(o.ph)}"` : ""} value="${o.v == null ? "" : esc(o.v)}"${o.hint ? ` aria-describedby="${id}H"` : ""}>`;

  /* ------------------------------------------------------------------------------- ielāde un soļi */
  async function renderPick() {
    let cams = (((R().S || {}).cams) || []).filter((c) => c && CID.test(String(c.id)));
    if (!cams.length) {
      // kameru saraksts vēl nav ielādēts (piem., atvērts no cita skata) — paņemam to pašu, ko kameru tabula
      setBody(`<p class="qs-loading">${esc(t("qs_loading"))}</p>`);
      const s0 = st;
      try { const r = await api("/api/cameras"); cams = (Array.isArray(r) ? r : []).filter((c) => c && CID.test(String(c.id))); } catch (e) { if (st === s0 && st) msg(errText(e), "bad"); }
      if (!st || st !== s0 || st.cid) return;
    }
    setBody(`<h3 class="qs-h" tabindex="-1">${esc(t("qs_pick"))}</h3><p class="qs-lead">${esc(t("qs_lead"))}</p>${cams.length
      ? fld("qsPickSel", t("qs_pick_cam"), `<select id="qsPickSel">${cams.map((c) => `<option value="${esc(c.id)}">${esc(c.name || c.id)} · ${esc(c.id)}</option>`).join("")}</select>`)
      : `<p>${esc(t("qs_pick_none"))}</p>`}`);
    setFoot([cams.length ? `<button type="button" class="btn btn--primary" data-qs="pick">${esc(t("qs_next"))}${icon("chevron-right")}</button>` : ""]);
    const b = q('[data-qs="pick"]');
    if (b) b.onclick = () => { const v = q("#qsPickSel").value; if (CID.test(v)) load(v); };
    const h = q(".qs-h");
    if (h) h.focus();
  }

  async function load(cid, step) {
    st.cid = cid;
    msg("");
    setBody(`<p class="qs-loading">${esc(t("qs_loading"))}</p>`);
    try {
      const [s, z] = await Promise.all([api(`/api/autosetup/${enc(cid)}/status`), st.zt ? Promise.resolve(st.zt) : api("/api/autosetup/zone_types")]);
      if (!st || st.cid !== cid) return;
      st.status = s;
      st.zt = z;
    } catch (e) {
      if (!st) return;
      setBody(`<h3 class="qs-h" tabindex="-1">${esc(t("qs_title"))}</h3>${notice("caut", `<p>${esc(errText(e))}</p>`)}`);
      setFoot([`<button type="button" class="btn" data-qs="x2">${esc(t("qs_close"))}</button>`]);
      q('[data-qs="x2"]').onclick = () => close();
      return;
    }
    const c = q("#qsCam");
    if (c) c.textContent = `${st.status.name || cid} · ${cid}`;
    prefill();
    go(step || initialStep(), true);
  }

  async function refresh() {
    try { const s = await api(`/api/autosetup/${enc(st.cid)}/status`); if (st) st.status = s; } catch (e) { if (st) msg(errText(e), "bad"); }
  }

  function initialStep() {
    const s = st.status, ss = s.session;
    if (ss && (LIVE.has(ss.status) || (ss.assessment && !ss.applied))) return 2;
    if (s.calibration && s.calibration.calibrated && !s.enforcement.legacy) return 3;
    return 1;
  }
  function canStep(n) {
    const s = st && st.status;
    if (!s) return false;
    if (n === 1) return true;
    if (n === 2) return !!s.session;
    return !!(s.calibration && s.calibration.calibrated);
  }
  function isDone(n) {
    const s = st.status;
    if (n === 1) return !!s.session || !!(s.calibration && s.calibration.calibrated);
    if (n === 2) return !!(s.session && s.session.applied) || (s.calibration && s.calibration.method === "auto");
    return (s.enforcement || {}).display === "enforcement";
  }
  function paintSteps() {
    qa("[data-step]").forEach((b) => {
      const n = +b.dataset.step, cur = n === st.step, done = !cur && isDone(n);
      b.disabled = !cur && !canStep(n);
      if (cur) b.setAttribute("aria-current", "step"); else b.removeAttribute("aria-current");
      b.classList.toggle("is-done", done);
      b.querySelector(".qs-step__mark").innerHTML = done ? shape("circ-check", "ok", { size: 22 }) : String(n);
      b.querySelector(".qs-step__done").textContent = done ? `, ${t("qs_step_done")}` : "";
    });
  }

  function go(n, force) {
    if (!st || !st.cid || (!force && !canStep(n))) return;
    st.gen = (st.gen || 0) + 1; // vecie aptaujas cikli (arī tie, kas vēl gaida atbildi) vairs neturpinās
    clearTimeout(st.timer);
    clearTimeout(st.ltimer);
    stopMedia();
    if (st.map) { try { st.map.remove(); } catch { /* */ } st.map = st.pin = st.hdl = st.hline = st.cone = null; }
    st.step = n;
    st.footSig = null;
    paintSteps();
    msg("");
    if (n === 1) step1(); else if (n === 2) step2(); else step3();
    const h = q(".qs-h");
    if (h) h.focus();
  }

  /* ------------------------------------------------------------------------------- 1. vieta */
  function prefill() {
    const s = st.status, ss = s.session || {};
    // nepiemērotai sesijai priekšroka tās ievadītajiem datiem (tie vēl nav kameras konfigurācijā)
    const fresh = !!s.session && !ss.applied;
    const z = (fresh && ss.zone) || s.zone || {}, l = (fresh && ss.location) || s.location || {};
    st.place = { lat: fin(l.lat), lon: fin(l.lon), heading: fin(l.heading_deg), road: l.road || "", place: l.place || "",
      type: z.type || "urban", posted: fin(z.posted), posted_heavy: fin(z.posted_heavy),
      seasonal: z.seasonal || null, seasonOn: !!z.seasonal, height: fin(ss.height_m), lane: fin(ss.lane_width_m) };
    st.zoneTouched = !!z.type;
  }

  function step1() {
    const p = st.place, adm = isAdmin();
    const types = (st.zt && st.zt.items) || [];
    const sv = p.seasonal || {};
    setBody(`<h3 class="qs-h" tabindex="-1">${esc(t("qs_step1"))}</h3>${roNotice()}
      <div class="qs-errs" id="qsErrs" tabindex="-1" hidden></div>
      <div class="qs-place">
        <div class="qs-mapcol">
          <p class="hint" id="qsMapHint">${esc(t("qs_map_hint"))}</p>
          <div class="qs-map" id="qsMap" role="region" aria-label="${esc(t("qs_map_label"))}" aria-describedby="qsMapHint"></div>
          <div class="qs-coords">
            ${fld("qsLat", t("qs_lat"), numIn("qsLat", { min: -90, max: 90, step: "0.000001", v: p.lat == null ? "" : p.lat.toFixed(6) }))}
            ${fld("qsLon", t("qs_lon"), numIn("qsLon", { min: -180, max: 180, step: "0.000001", v: p.lon == null ? "" : p.lon.toFixed(6) }))}
            ${fld("qsHdg", t("qs_hdg"), numIn("qsHdg", { min: 0, max: 360, step: "1", v: p.heading == null ? "" : Math.round(p.heading), hint: 1 }), t("qs_hdg_h"))}
          </div>
          <div class="qs-road" id="qsRoad" aria-live="polite"></div>
        </div>
        <div class="qs-formcol">
          ${fld("qsZone", t("qs_zone"), `<select id="qsZone" aria-describedby="qsZoneH">${types.map((z) => `<option value="${esc(z.type)}"${z.type === p.type ? " selected" : ""}>${esc(zoneName(z.type))} (${esc(z.default_kmh)}${NB}km/h)</option>`).join("")}</select>`, t("qs_zone_h"))}
          ${fld("qsPosted", t("qs_posted"), numIn("qsPosted", { min: 5, max: 250, step: "1", v: p.posted, hint: 1 }), tf("qs_posted_h", { d: defLimit(p.type) ?? "—" }))}
          <p class="qs-limit" id="qsLimit"></p>
          <fieldset class="qs-season"><legend>${esc(t("qs_season"))}</legend>
            <label class="check"><input type="checkbox" id="qsSeasOn"${p.seasonOn ? " checked" : ""}><span>${esc(t("qs_season_on"))}</span></label>
            <div class="qs-season__f" id="qsSeasBox"${p.seasonOn ? "" : " hidden"}>
              ${fld("qsSeasV", t("qs_season_v"), numIn("qsSeasV", { min: 5, max: 250, step: "1", v: sv.value ?? 100 }))}
              ${fld("qsSeasF", t("qs_season_from"), `<input id="qsSeasF" type="text" inputmode="numeric" maxlength="5" placeholder="03-01" value="${esc(sv.from || "03-01")}">`)}
              ${fld("qsSeasT", t("qs_season_to"), `<input id="qsSeasT" type="text" inputmode="numeric" maxlength="5" placeholder="11-30" value="${esc(sv.to || "11-30")}">`)}
            </div>
            <p class="hint" id="qsSeasHint" hidden></p>
          </fieldset>
          ${fld("qsRoadT", t("qs_road_t"), `<input id="qsRoadT" type="text" maxlength="120" value="${esc(p.road)}" aria-describedby="qsRoadTH">`, t("qs_road_t_h"))}
          ${fld("qsPlaceT", t("qs_place_t"), `<input id="qsPlaceT" type="text" maxlength="120" value="${esc(p.place)}" aria-describedby="qsPlaceTH">`, t("qs_place_t_h"))}
          ${fld("qsHeight", t("qs_height"), numIn("qsHeight", { min: 1, max: 40, step: "0.1", v: p.height, hint: 1 }), t("qs_height_h"))}
          <details class="qs-more"><summary>${esc(t("qs_more"))}</summary>
            ${fld("qsLane", t("qs_lane"), numIn("qsLane", { min: 2.2, max: 5.5, step: "0.05", v: p.lane, hint: 1 }), t("qs_lane_h"))}
          </details>
        </div>
      </div>`);
    const zoneEdit = () => { st.zoneTouched = true; readZone(); updateLimit(); };
    q("#qsZone").onchange = () => { zoneEdit(); const h = q("#qsPostedH"); if (h) h.textContent = tf("qs_posted_h", { d: defLimit(st.place.type) ?? "—" }); };
    q("#qsPosted").oninput = zoneEdit;
    q("#qsSeasOn").onchange = () => { q("#qsSeasBox").hidden = !q("#qsSeasOn").checked; zoneEdit(); };
    ["#qsSeasV", "#qsSeasF", "#qsSeasT"].forEach((s) => { q(s).oninput = zoneEdit; });
    q("#qsLat").onchange = q("#qsLon").onchange = () => {
      const la = parseFloat(q("#qsLat").value), lo = parseFloat(q("#qsLon").value);
      if (isFinite(la) && isFinite(lo) && Math.abs(la) <= 90 && Math.abs(lo) <= 180) setPos(la, lo, true);
    };
    q("#qsHdg").onchange = () => {
      const h = parseFloat(q("#qsHdg").value);
      st.place.heading = isFinite(h) && h >= 0 && h <= 360 ? h % 360 : null;
      drawHeading();
      lookupSoon();
    };
    updateLimit();
    roadCard();
    initMap();
    const again = !!st.status.session;
    setFoot([`<button type="button" class="btn btn--primary" data-qs="start"${adm ? "" : " disabled"}>${icon("play")}${esc(t(again ? "qs_start_again" : "qs_start"))}</button>`]);
    q('[data-qs="start"]').onclick = (e) => startLearning(e.currentTarget);
    if (st.place.lat != null && !st.lookup) lookupSoon(50);
  }

  function readZone() {
    const p = st.place;
    p.type = q("#qsZone").value;
    const v = parseInt(q("#qsPosted").value, 10);
    p.posted = isFinite(v) ? v : null;
    p.seasonOn = q("#qsSeasOn").checked;
    p.seasonal = { value: parseInt(q("#qsSeasV").value, 10), from: q("#qsSeasF").value.trim(), to: q("#qsSeasT").value.trim() };
  }
  function updateLimit() {
    const el = q("#qsLimit");
    if (!el) return;
    const p = st.place, lim = p.posted || defLimit(p.type);
    const s = p.seasonOn && p.seasonal && isFinite(p.seasonal.value) ? seasonText(p.seasonal) : "";
    el.innerHTML = `${icon("info")}<span><b>${esc(tf("qs_limit", { v: lim ?? "—" }))}</b>${s ? `<br>${esc(tf("qs_limit_season", { s }))}` : ""}</span>`;
  }

  function writeZone() {
    const p = st.place, sv = p.seasonal || {};
    if (!q("#qsZone")) return;
    q("#qsZone").value = p.type;
    q("#qsPosted").value = p.posted == null ? "" : p.posted;
    q("#qsSeasOn").checked = !!p.seasonOn;
    q("#qsSeasBox").hidden = !p.seasonOn;
    if (sv.value != null) q("#qsSeasV").value = sv.value;
    if (sv.from) q("#qsSeasF").value = sv.from;
    if (sv.to) q("#qsSeasT").value = sv.to;
    const h = q("#qsPostedH");
    if (h) h.textContent = tf("qs_posted_h", { d: defLimit(p.type) ?? "—" });
    updateLimit();
  }

  function applyProposal(r, auto) {
    const z = (r && r.zone) || null;
    if (!z) return;
    const p = st.place;
    p.type = z.type;
    p.posted = fin(z.posted);
    if (z.seasonal) { p.seasonal = z.seasonal; p.seasonOn = true; } else if (!auto) p.seasonOn = false;
    if (z.seasonal_suggested && !z.seasonal) p.seasonal = p.seasonal && p.seasonOn ? p.seasonal : z.seasonal_suggested;
    const rd = r.road || {};
    const roadTxt = [rd.ref, rd.name].filter(Boolean).join(" ");
    const ri = q("#qsRoadT"), pi = q("#qsPlaceT");
    if (ri && roadTxt && (!auto || !ri.value.trim())) ri.value = roadTxt.slice(0, 120);
    if (pi && r.place && (!auto || !pi.value.trim())) pi.value = String(r.place).slice(0, 120);
    writeZone();
    const sh = q("#qsSeasHint");
    if (sh) { sh.hidden = !(z.seasonal_suggested && !z.seasonal); sh.textContent = sh.hidden ? "" : tf("qs_season_suggest", { s: seasonText(z.seasonal_suggested) }); }
  }

  /* karte (Leaflet; marķieri bez attēliem – divIcon) */
  const RAD = Math.PI / 180;
  const dest = (lat, lon, brg, d) => [lat + (d * Math.cos(brg * RAD)) / 110540, lon + (d * Math.sin(brg * RAD)) / (111320 * Math.cos(lat * RAD))];
  const bearing = (la1, lo1, la2, lo2) => (Math.atan2((lo2 - lo1) * 111320 * Math.cos(la1 * RAD), (la2 - la1) * 110540) / RAD + 360) % 360;
  const handleDist = () => { const m = st.map; return (60 * 156543.03392 * Math.cos(st.place.lat * RAD)) / Math.pow(2, m.getZoom()); };

  function initMap() {
    const box = q("#qsMap");
    if (!box) return;
    if (!window.L) { box.outerHTML = notice("info", `<p>${esc(t("qs_map_none"))}</p>`); return; }
    const S = R().S || {}, p = st.place, has = p.lat != null && p.lon != null;
    const m = L.map(box, { zoomControl: true, attributionControl: true }).setView(has ? [p.lat, p.lon] : [56.95, 24.11], has ? 17 : 7);
    const tiles = L.tileLayer((S.sys && S.sys.map_tiles_url) || "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
      { maxZoom: 19, attribution: (S.sys && S.sys.map_tiles_attribution) || "© OpenStreetMap" }).addTo(m);
    // bez interneta (slēgts tīkls) fona flīzes neielādējas — vienreiz norādām uz koordinātu laukiem
    tiles.once("tileerror", () => { if (st && st.map === m && box.isConnected) box.insertAdjacentHTML("afterend", notice("info", `<p>${esc(t("qs_map_none"))}</p>`)); });
    st.map = m;
    m.on("click", (e) => setPos(e.latlng.lat, e.latlng.lng, false));
    m.on("zoomend", () => drawHeading());
    drawPin();
    setTimeout(() => { if (st && st.map === m) m.invalidateSize(); }, 80);
  }

  function setPos(lat, lon, pan) {
    st.place.lat = Math.round(lat * 1e6) / 1e6;
    st.place.lon = Math.round(lon * 1e6) / 1e6;
    syncInputs();
    drawPin();
    if (pan && st.map) st.map.setView([st.place.lat, st.place.lon], Math.max(st.map.getZoom(), 16));
    lookupSoon();
  }
  function syncInputs() {
    const p = st.place, a = document.activeElement;
    const set = (id, v) => { const el = q(id); if (el && el !== a) el.value = v; };
    set("#qsLat", p.lat == null ? "" : p.lat.toFixed(6));
    set("#qsLon", p.lon == null ? "" : p.lon.toFixed(6));
    set("#qsHdg", p.heading == null ? "" : Math.round(p.heading));
  }
  function drawPin() {
    const m = st && st.map;
    if (!m) return;
    const p = st.place;
    if (p.lat == null || p.lon == null) return;
    if (!st.pin) {
      st.pin = L.marker([p.lat, p.lon], { icon: L.divIcon({ className: "qs-pin", html: icon("camera", ""), iconSize: [30, 30], iconAnchor: [15, 15] }),
        draggable: true, keyboard: false, title: t("qs_pin"), zIndexOffset: 500 }).addTo(m);
      st.pin.on("drag", (e) => { const ll = e.target.getLatLng(); st.place.lat = ll.lat; st.place.lon = ll.lng; syncInputs(); drawHeading(); });
      st.pin.on("dragend", (e) => { const ll = e.target.getLatLng(); setPos(ll.lat, ll.lng, false); });
    } else st.pin.setLatLng([p.lat, p.lon]);
    drawHeading();
  }
  function drawHeading() {
    const m = st && st.map, p = st && st.place;
    if (!m || !p || p.lat == null || p.lon == null) return;
    const h = p.heading == null ? 0 : p.heading, d = handleDist();
    const c = [p.lat, p.lon], tip = dest(p.lat, p.lon, h, d);
    const cone = [c, dest(p.lat, p.lon, h - 28, d * 1.5), dest(p.lat, p.lon, h + 28, d * 1.5)];
    const unset = p.heading == null;
    if (!st.cone) st.cone = L.polygon(cone, { className: "qs-cone", interactive: false }).addTo(m); else st.cone.setLatLngs(cone);
    if (!st.hline) st.hline = L.polyline([c, tip], { className: "qs-hline", interactive: false }).addTo(m); else st.hline.setLatLngs([c, tip]);
    const el = st.hline.getElement && st.hline.getElement();
    if (el) el.classList.toggle("is-unset", unset);
    const ce = st.cone.getElement && st.cone.getElement();
    if (ce) ce.classList.toggle("is-unset", unset);
    if (!st.hdl) {
      st.hdl = L.marker(tip, { icon: L.divIcon({ className: "qs-hdl", html: '<span class="qs-hdl__a"></span>', iconSize: [26, 26], iconAnchor: [13, 13] }),
        draggable: true, keyboard: false, title: t("qs_hdl"), zIndexOffset: 600 }).addTo(m);
      st.hdl.on("dragstart", () => { st.dragHdl = true; });
      st.hdl.on("drag", (e) => {
        const ll = e.target.getLatLng();
        st.place.heading = Math.round(bearing(st.place.lat, st.place.lon, ll.lat, ll.lng)) % 360;
        syncInputs();
        drawHeading();
      });
      st.hdl.on("dragend", () => { st.dragHdl = false; drawHeading(); lookupSoon(); });
    } else if (!st.dragHdl) st.hdl.setLatLng(tip);
    const a = st.hdl.getElement && st.hdl.getElement();
    if (a) { const s = a.querySelector(".qs-hdl__a"); if (s) s.style.transform = `rotate(${h}deg)`; }
  }

  function lookupSoon(ms) { clearTimeout(st.ltimer); st.ltimer = setTimeout(lookup, ms == null ? 700 : ms); }
  async function lookup() {
    const p = st && st.place;
    if (!p || p.lat == null || p.lon == null || st.step !== 1) return;
    const seq = ++st.lseq, cid = st.cid;
    roadCard("loading");
    try {
      const r = await post("/api/autosetup/road_lookup", { lat: p.lat, lon: p.lon, heading_deg: p.heading == null ? null : p.heading });
      if (!st || seq !== st.lseq || st.cid !== cid) return;
      st.lookup = r;
      if (st.step === 1 && r.zone && !st.zoneTouched && !r.offline) applyProposal(r, true);
      roadCard();
    } catch (e) {
      if (!st || seq !== st.lseq) return;
      st.lookup = null;
      roadCard("error", errText(e));
    }
  }
  function roadCard(state, text) {
    const el = q("#qsRoad");
    if (!el) return;
    if (state === "loading") { el.innerHTML = `<p class="qs-road__st">${shape("circ-dash", "info", { size: 16 })}<span>${esc(t("qs_road_loading"))}</span></p>`; return; }
    if (state === "error") { el.innerHTML = notice("caut", `<p>${esc(text)}</p>`); return; }
    const r = st.lookup;
    if (!r) { el.innerHTML = `<p class="hint">${esc(t("qs_road_idle"))}</p>`; return; }
    if (r.offline || !r.ok) { el.innerHTML = notice("info", `<p><b>${esc(t("qs_road_offline"))}</b></p><p>${esc(t("qs_road_offline_d"))}</p>`); return; }
    const rd = r.road, z = r.zone || {};
    const conf = { high: ["circ-check", "ok"], medium: ["dia", "info"], low: ["tri", "caut"] }[z.confidence] || ["dia", "info"];
    const name = rd ? ([rd.ref, rd.name].filter(Boolean).join(" · ") || t("qs_road_unnamed")) : t("qs_road_none");
    el.innerHTML = `<div class="qs-roadcard">
      <div class="qs-roadcard__h">${icon("map")}<b>${esc(name)}</b>${rd && rd.distance_m != null ? `<span class="qs-muted">${esc(tf("qs_road_dist", { d: num(rd.distance_m) }))}</span>` : ""}</div>
      <dl class="qs-kv">
        <dt>${esc(t("qs_road_zone"))}</dt><dd>${esc(zoneName(z.type))}</dd>
        <dt>${esc(t("qs_road_limit"))}</dt><dd>${esc(num(z.limit_kmh))}${NB}km/h${z.posted ? ` (${esc(t("qs_road_sign"))})` : ""}</dd>
        ${z.seasonal ? `<dt>${esc(t("qs_road_season"))}</dt><dd>${esc(seasonText(z.seasonal))}</dd>` : ""}
        ${r.place ? `<dt>${esc(t("qs_road_place"))}</dt><dd>${esc(r.place)}</dd>` : ""}
        ${z.lanes ? `<dt>${esc(t("qs_road_lanes"))}</dt><dd>${esc(num(z.lanes))}</dd>` : ""}
      </dl>
      <p><span class="chip chip--${conf[1]}">${shape(conf[0], conf[1])}${esc(t(`qs_conf_${z.confidence}`))}</span></p>
      ${(z.basis || []).length ? `<ul class="qs-basis">${z.basis.map((b) => `<li>${esc(tk(`qs_b_${b}`, b))}</li>`).join("")}</ul>` : ""}
      ${z.seasonal_suggested && !z.seasonal ? `<p class="hint">${esc(tf("qs_season_suggest", { s: seasonText(z.seasonal_suggested) }))}</p>` : ""}
      <p class="hint">${esc(t("qs_road_verify"))}</p>
      <button type="button" class="btn btn--sm" data-qs="propose">${icon("check")}${esc(t("qs_apply_proposal"))}</button>
      ${r.source ? `<p class="qs-src">${esc(r.source)}</p>` : ""}
    </div>`;
    el.querySelector('[data-qs="propose"]').onclick = () => { applyProposal(st.lookup, false); st.zoneTouched = false; msg(t("qs_proposal_applied"), "good"); };
  }

  function validate1() {
    const errs = [], v = (id) => (q(`#${id}`).value || "").trim();
    const nv = (id) => { const s = v(id); if (s === "") return null; const n = Number(s.replace(",", ".")); return isFinite(n) ? n : NaN; };
    const lat = nv("qsLat"), lon = nv("qsLon"), hdg = nv("qsHdg");
    if ((lat == null) !== (lon == null) || (lat != null && !(lat >= -90 && lat <= 90)) || (lon != null && !(lon >= -180 && lon <= 180))) errs.push(["qsLat", "qs_v_coords"]);
    if (hdg != null && !(hdg >= 0 && hdg <= 360)) errs.push(["qsHdg", "qs_v_heading"]);
    const posted = nv("qsPosted");
    if (posted != null && !(Number.isInteger(posted) && posted >= 5 && posted <= 250)) errs.push(["qsPosted", "qs_v_posted"]);
    let seasonal = null;
    if (q("#qsSeasOn").checked) {
      const sv = nv("qsSeasV"), f = v("qsSeasF"), to = v("qsSeasT");
      if (!(Number.isInteger(sv) && sv >= 5 && sv <= 250)) errs.push(["qsSeasV", "qs_v_season_v"]);
      if (!MMDD.test(f)) errs.push(["qsSeasF", "qs_v_mmdd"]);
      if (!MMDD.test(to)) errs.push(["qsSeasT", "qs_v_mmdd"]);
      seasonal = { value: sv, from: f, to };
    }
    const h = nv("qsHeight"), lw = nv("qsLane");
    if (h != null && !(h >= 1 && h <= 40)) errs.push(["qsHeight", "qs_v_height"]);
    if (lw != null && !(lw >= 2.2 && lw <= 5.5)) { errs.push(["qsLane", "qs_v_lane"]); q(".qs-more").open = true; }
    showErrs(errs);
    if (errs.length) return null;
    const zone = { type: q("#qsZone").value };
    if (posted != null) zone.posted = posted;
    const ph = st.place.posted_heavy; // formā netiek rādīts — paturam esošo, ja tas ir derīgs
    if (Number.isInteger(ph) && ph >= 5 && ph <= 250) zone.posted_heavy = ph;
    if (seasonal) zone.seasonal = seasonal;
    st.place.height = h;
    st.place.lane = lw;
    return { lat, lon, heading_deg: hdg == null ? null : hdg % 360, road: v("qsRoadT").slice(0, 120), place: v("qsPlaceT").slice(0, 120),
      zone, height_m: h, lane_width_m: lw };
  }
  function showErrs(errs) {
    const box = q("#qsErrs");
    qa("[aria-invalid]").forEach((e) => e.removeAttribute("aria-invalid"));
    if (!box) return;
    if (!errs.length) { box.hidden = true; box.innerHTML = ""; return; }
    errs.forEach(([id]) => { const el = q(`#${id}`); if (el) el.setAttribute("aria-invalid", "true"); });
    box.innerHTML = `<p class="qs-errs__h">${shape("tri", "high", { size: 16 })}<b>${esc(t("qs_v_title"))}</b></p>
      <ul>${errs.map(([id, k]) => `<li><a href="#${id}" data-f="${id}">${esc(t(k))}</a></li>`).join("")}</ul>`;
    box.hidden = false;
    box.querySelectorAll("[data-f]").forEach((a) => { a.onclick = (e) => { e.preventDefault(); const f = q(`#${a.dataset.f}`); if (f) f.focus(); }; });
    box.focus();
  }

  async function startLearning(btn, payload) {
    const body = payload || validate1();
    if (!body) return;
    btn.disabled = true;
    msg(t("qs_starting"));
    try {
      const r = await post(`/api/autosetup/${enc(st.cid)}/start`, { ...body, restart: true });
      if (!st) return;
      st.lastStart = body;
      st.status.session = r.session;
      st.ack = false;
      st.lastSt = null;
      go(2);
    } catch (e) {
      if (!st) return;
      btn.disabled = !isAdmin();
      msg(errText(e), "bad");
    }
  }

  /* ------------------------------------------------------------------------------- 2. automātiskā kalibrācija */
  function frameSize() {
    const s = st.status, f = (s.session && s.session.frame_size) || (s.calibration && s.calibration.frame_size);
    return f && f[0] > 0 && f[1] > 0 ? [Math.round(f[0]), Math.round(f[1])] : [1600, 900];
  }

  function step2() {
    const fs = frameSize();
    st.fs = fs;
    setBody(`<h3 class="qs-h" tabindex="-1">${esc(t("qs_step2"))}</h3>${roNotice()}
      <p class="hint">${esc(t("qs_learn_intro"))}</p>
      <div class="qs-learn">
        <div class="qs-learn__stage">
          <div class="qs-stage" id="qsStage" style="aspect-ratio:${fs[0]} / ${fs[1]}">
            <img data-live alt="${esc(t("qs_live_alt"))}">
            <svg class="qs-ov" id="qsOv" viewBox="0 0 ${fs[0]} ${fs[1]}" preserveAspectRatio="none" aria-hidden="true"></svg>
            <div class="qs-stage__off" id="qsOff" hidden>${icon("camera", "i--24")}<span>${esc(t("qs_live_none"))}</span></div>
          </div>
          <fieldset class="qs-legend"><legend class="sr-only">${esc(t("qs_layers"))}</legend>
            ${["traj", "lanes", "zone", "grid"].map((k) => `<label class="check qs-legend__i"><input type="checkbox" data-layer="${k}" checked><span class="qs-sw qs-sw--${k}" aria-hidden="true"></span><span>${esc(t(`qs_layer_${k}`))}</span></label>`).join("")}
          </fieldset>
        </div>
        <div class="qs-learn__side">
          <section class="qs-prog" id="qsProg"></section>
          <section class="qs-qual" id="qsQual" aria-label="${esc(t("qs_quality"))}"></section>
          <div class="qs-ack" id="qsAckBox" hidden><label class="check"><input type="checkbox" id="qsAck"><span>${esc(t("qs_ack"))}</span></label></div>
        </div>
      </div>
      <p class="hint">${esc(t("qs_bg_hint"))}</p>`);
    const img = q("img[data-live]");
    img.onerror = () => { img.hidden = true; const o = q("#qsOff"); if (o) o.hidden = false; };
    img.onload = () => { const o = q("#qsOff"); if (o) o.hidden = true; img.hidden = false; };
    img.src = `/api/cameras/${enc(st.cid)}/stream?raw=1`;
    qa("[data-layer]").forEach((c) => { c.onchange = () => q("#qsOv").classList.toggle(`hide-${c.dataset.layer}`, !c.checked); });
    const ack = q("#qsAck");
    ack.checked = st.ack;
    ack.disabled = !isAdmin();
    ack.onchange = () => { st.ack = ack.checked; foot2(); };
    update2();
    const ss = st.status.session, g = st.gen;
    if (ss && LIVE.has(ss.status)) st.timer = setTimeout(() => poll(g), 2000);
  }

  /* Aptauja ik 2 s, kamēr sesija mācās. Cikls pieder vienai soļa atvēršanai (st.gen): pēc go(), close() vai
     atkārtotas open() atbilde, kas vēl bija ceļā, vairs neko nezīmē un neieplāno jaunu ciklu. */
  async function poll(g) {
    if (!st || st.step !== 2 || st.gen !== g) return;
    const s0 = st;
    let wait = 2000;
    try {
      const s = await api(`/api/autosetup/${enc(s0.cid)}/status`);
      if (st !== s0 || st.step !== 2 || st.gen !== g) return;
      st.status = s;
      update2();
    } catch (e) {
      if (st !== s0 || st.step !== 2 || st.gen !== g) return;
      msg(errText(e), "bad");
      if ([401, 403, 404].includes(e && e.status)) return; // atkārtot nav jēgas (sesija beigusies, nav tiesību, kamera dzēsta)
      wait = 5000;
    }
    const ss = st.status.session;
    if (ss && LIVE.has(ss.status)) st.timer = setTimeout(() => poll(g), wait);
  }

  const SST = { collecting: ["circ-dash", "info"], analysing: ["circ-dash", "info"], ready: ["circ-check", "ok"],
    low_traffic: ["tri", "caut"], failed: ["circ-x", "high"], stopped: ["sq", "off"], applied: ["circ-check", "ok"] };
  const QL = { green: ["circ-check", "ok"], amber: ["tri", "caut"], red: ["circ-x", "high"] };

  function update2() {
    if (!st || st.step !== 2) return;
    const ss = st.status.session;
    const fs = frameSize();
    if (fs[0] !== st.fs[0] || fs[1] !== st.fs[1]) {
      st.fs = fs;
      q("#qsStage").style.aspectRatio = `${fs[0]} / ${fs[1]}`;
      q("#qsOv").setAttribute("viewBox", `0 0 ${fs[0]} ${fs[1]}`);
    }
    const prog = q("#qsProg"), qual = q("#qsQual");
    if (!ss) {
      prog.innerHTML = notice("info", `<p>${esc(t("qs_no_session"))}</p>`);
      qual.innerHTML = "";
      drawOv(null);
    } else {
      // piemērota sesija paliek "ready"/"stopped" — lietotājam rādām, ka rezultāts jau ir kameras kalibrācija
      const sk = ss.applied ? "applied" : ss.status;
      const [k, tone] = SST[sk] || ["circ", "off"];
      const fe = ss.feed_error ? (typeof ss.feed_error === "object" ? ss.feed_error.code || JSON.stringify(ss.feed_error) : String(ss.feed_error)) : "";
      const err = ss.error && !ss.assessment ? tk(`qs_ae_${ss.error.code}`, tf("qs_ae_other", { code: ss.error.code || "?" })) : "";
      prog.innerHTML = `<p class="qs-prog__st">${shape(k, tone, { size: 16 })}<b>${esc(tk(`qs_s_${sk}`, sk))}</b></p>
        <p class="hint">${esc(tk(`qs_sd_${sk}`, ""))}</p>
        <div class="qs-bar"><label for="qsBar">${esc(tf("qs_tracks", { n: num(ss.usable), of: num(ss.target) }))}</label>
          <progress id="qsBar" max="${Math.max(1, ss.target)}" value="${Math.min(ss.usable, ss.target)}"></progress></div>
        <dl class="qs-kv">
          <dt>${esc(t("qs_k_plates"))}</dt><dd>${esc(num(ss.plates))}</dd>
          <dt>${esc(t("qs_k_time"))}</dt><dd class="qs-num">${esc(mmss(ss.elapsed_s))} / ${esc(mmss(ss.max_s))}</dd>
          <dt>${esc(t("qs_k_source"))}</dt><dd>${esc(tk(`qs_src_${ss.source}`, ss.source || "—"))}</dd>
          <dt>${esc(t("qs_k_analyses"))}</dt><dd>${esc(num(ss.analyses))}</dd>
        </dl>
        ${err ? `<p class="hint">${esc(err)}</p>` : ""}
        ${fe ? notice("caut", `<p>${esc(tf("qs_feed_error", { e: fe }))}</p>`) : ""}
        ${ss.applied ? notice("ok", `<p>${esc(tf("qs_applied_v", { v: ss.applied.version }))}</p>`) : ""}`;
      if (sk !== st.lastSt) {
        if (st.lastSt) msg(tk(`qs_s_${sk}`, sk), sk === "ready" || sk === "applied" ? "good" : sk === "failed" || sk === "low_traffic" ? "bad" : null);
        st.lastSt = sk;
      }
      qual.innerHTML = qualHTML(ss);
      drawOv(ss.overlays);
    }
    const a = ss && ss.assessment;
    const rt = a ? a.rating : null;
    if (rt !== st.ackRating) { st.ackRating = rt; st.ack = false; const c = q("#qsAck"); if (c) c.checked = false; }
    q("#qsAckBox").hidden = !(rt === "red" && !(ss && ss.applied));
    foot2();
    paintSteps();
  }

  function qualHTML(ss) {
    const a = ss.assessment;
    if (!a) return "";
    const [k, tone] = QL[a.rating] || QL.red;
    const e = ss.estimate || {};
    const rs = (a.reasons || []).map((r) => {
      const p = {};
      Object.entries(r.params || {}).forEach(([n, v]) => { p[n] = typeof v === "number" ? num(v, Number.isInteger(v) ? 0 : 1) : v; });
      const red = r.level === "red";
      return `<li>${shape(red ? "circ-x" : "tri", red ? "high" : "caut")}<span>${esc(tk(`qs_r_${r.code}`, r.code, p))}</span></li>`;
    }).join("");
    const row = (lab, v) => (v == null || v === "—" ? "" : `<dt>${esc(t(lab))}</dt><dd>${esc(v)}</dd>`);
    const u = (v, d, unit) => (fin(v) == null ? null : `${num(v, d)}${NB}${unit}`);
    return `<p class="qs-qual__h"><span class="qs-light qs-light--${esc(a.rating)}">${shape(k, tone, { size: 20 })}<span>${esc(t("qs_quality"))}: <b>${esc(t(`qs_q_${a.rating}`))}</b></span></span></p>
      <p>${esc(t(`qs_qd_${a.rating}`))}</p>
      ${rs ? `<ul class="qs-reasons">${rs}</ul>` : ""}
      <dl class="qs-kv">${row("qs_est_h", u(e.height_m, 1, "m"))}${row("qs_est_tilt", u(e.tilt_deg, 1, "°"))}${row("qs_est_fov", u(e.hfov_deg, 0, "°"))}
        ${row("qs_est_lanes", fin(e.lanes) == null ? null : num(e.lanes))}${row("qs_est_zone", u(e.zone_length_m, 0, "m"))}
        ${row("qs_est_speed", u(e.median_speed_kmh, 0, "km/h"))}${row("qs_est_u95", fin(e.u95_pct) == null ? null : `±${num(e.u95_pct, 1)}${NB}%`)}
        ${row("qs_est_scale", e.scale_source ? tk(`qs_scale_${e.scale_source}`, e.scale_source) : null)}</dl>
      ${LIVE.has(ss.status) && !ss.applied ? `<p class="hint">${esc(t("qs_apply_early"))}</p>` : ""}`;
  }

  function drawOv(ov) {
    const svg = q("#qsOv");
    if (!svg) return;
    if (!ov) { svg.innerHTML = ""; return; }
    const [W, H] = st.fs;
    const P = (pts) => (pts || []).filter((p) => p && isFinite(p[0]) && isFinite(p[1])).map(([x, y]) => `${(x * W).toFixed(1)},${(y * H).toFixed(1)}`).join(" ");
    const mk = Math.max(W, H) * 0.012;
    let h = `<defs><marker id="qsArrow" viewBox="0 0 10 10" refX="5" refY="5" markerUnits="userSpaceOnUse" markerWidth="${mk.toFixed(1)}" markerHeight="${mk.toFixed(1)}" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" class="qs-ov__head"/></marker></defs>`;
    (ov.grid || []).forEach((g) => { if (g && g.pts && g.pts.length > 1) h += `<polyline class="qs-ov__grid" points="${P(g.pts)}"/>`; });
    if (ov.horizon && ov.horizon.visible && ov.horizon.pts) h += `<polyline class="qs-ov__hor" points="${P(ov.horizon.pts)}"/>`;
    (ov.trajectories || []).forEach((s) => { h += `<polyline class="qs-ov__traj" points="${P(s)}"/>`; });
    (ov.lanes || []).forEach((l) => {
      if (l.polygon && l.polygon.length > 2) h += `<polygon class="qs-ov__lane" points="${P(l.polygon)}"/>`;
      if (l.direction && l.direction.length === 2) h += `<polyline class="qs-ov__dir" points="${P(l.direction)}" marker-end="url(#qsArrow)"/>`;
    });
    if (ov.zone && ov.zone.length > 2) h += `<polygon class="qs-ov__zone" points="${P(ov.zone)}"/>`;
    const ap = ov.approach_point;
    if (ap && isFinite(ap[0]) && isFinite(ap[1])) h += `<circle class="qs-ov__ap" cx="${(ap[0] * W).toFixed(1)}" cy="${(ap[1] * H).toFixed(1)}" r="${(Math.max(W, H) * 0.009).toFixed(1)}"/>`;
    svg.innerHTML = h;
  }

  function foot2() {
    const ss = st.status.session, adm = isAdmin();
    const live = !!(ss && LIVE.has(ss.status)), hasRes = !!(ss && ss.assessment), applied = !!(ss && ss.applied);
    const red = hasRes && ss.assessment.rating === "red";
    const canApply = adm && hasRes && (!red || st.ack);
    const sig = [live, hasRes, applied, red, canApply, adm].join("|");
    setFoot([
      `<button type="button" class="btn btn--ghost" data-qs="back">${icon("chevron-left")}${esc(t("qs_back"))}</button>`,
      live ? `<button type="button" class="btn" data-qs="stop"${adm ? "" : " disabled"}>${icon("pause")}${esc(t("qs_stop"))}</button>`
        : `<button type="button" class="btn" data-qs="restart"${adm ? "" : " disabled"}>${icon("refresh")}${esc(t("qs_restart"))}</button>`,
      applied ? `<button type="button" class="btn btn--primary" data-qs="next">${esc(t("qs_to_mode"))}${icon("chevron-right")}</button>`
        : `<button type="button" class="btn btn--primary" data-qs="apply"${canApply ? "" : " disabled"}${red ? ' aria-describedby="qsAckBox"' : ""}>${icon("check")}${esc(t("qs_apply"))}</button>`,
    ], sig);
    const on = (k, fn) => { const b = q(`#qsFoot [data-qs="${k}"]`); if (b) b.onclick = (e) => fn(e.currentTarget); };
    on("back", () => go(1));
    on("next", () => go(3));
    on("stop", stopLearning);
    // "Sākt no jauna" — ar pēdējiem ievadītajiem datiem (arī, ja logs atvērts no jauna un 1. solis nav aizpildīts)
    on("restart", (b) => startLearning(b, st.lastStart || placeBody()));
    on("apply", applyResult);
  }

  /* StartIn no st.place (sagatavots no sesijas vai kameras konfigurācijas) — tikai derīgas vērtības,
     lai atkārtota palaišana nekad nesaņemtu 422. */
  function placeBody() {
    const p = st.place || {}, b = { road: String(p.road || "").slice(0, 120), place: String(p.place || "").slice(0, 120) };
    const lat = fin(p.lat), lon = fin(p.lon), hdg = fin(p.heading);
    if (lat != null && lon != null && Math.abs(lat) <= 90 && Math.abs(lon) <= 180) {
      b.lat = lat;
      b.lon = lon;
      if (hdg != null) b.heading_deg = ((hdg % 360) + 360) % 360;
    }
    const kmh = (v) => Number.isInteger(v) && v >= 5 && v <= 250;
    if (((st.zt && st.zt.items) || []).some((z) => z.type === p.type)) {
      const z = { type: p.type }, s = p.seasonOn ? p.seasonal : null;
      if (kmh(p.posted)) z.posted = p.posted;
      if (kmh(p.posted_heavy)) z.posted_heavy = p.posted_heavy;
      if (s && kmh(s.value) && MMDD.test(s.from || "") && MMDD.test(s.to || "")) z.seasonal = { value: s.value, from: s.from, to: s.to };
      b.zone = z;
    }
    const h = fin(p.height), lw = fin(p.lane);
    if (h != null && h >= 1 && h <= 40) b.height_m = h;
    if (lw != null && lw >= 2.2 && lw <= 5.5) b.lane_width_m = lw;
    return b;
  }

  async function stopLearning(btn) {
    btn.disabled = true;
    try {
      const r = await post(`/api/autosetup/${enc(st.cid)}/stop`);
      if (!st) return;
      st.status.session = r.session;
      msg(t("qs_sd_stopped"));
      update2();
    } catch (e) {
      if (!st) return;
      btn.disabled = false;
      msg(errText(e), "bad");
    }
  }

  async function applyResult(btn) {
    btn.disabled = true;
    try {
      const r = await post(`/api/autosetup/${enc(st.cid)}/apply`, { acknowledge: !!st.ack });
      if (!st) return;
      OV.at = 0;
      if (R().toast) R().toast(tf("qs_applied", { v: r.version }));
      await refresh();
      if (!st) return;
      if (R().loadCameras) R().loadCameras();
      go(3, true);
      msg(tf("qs_applied", { v: r.version }), "good");
    } catch (e) {
      if (!st) return;
      btn.disabled = false;
      msg(errText(e), "bad");
      // vērtējums starp aptaujām kļuva sarkans (vai sesija mainījās) — parādām aktuālo stāvokli un apstiprinājuma lodziņu
      const j = errObj(e);
      if (j && (j.code === "rating_red_ack_required" || j.code === "no_result")) {
        await refresh();
        if (st && st.step === 2) { update2(); msg(errText(e), "bad"); }
      }
    }
  }

  /* ------------------------------------------------------------------------------- 3. režīms un pārbaudes */
  function step3() {
    const adm = isAdmin(), e = st.status.enforcement || {};
    st.va = { a: null, b: null };
    setBody(`<h3 class="qs-h" tabindex="-1">${esc(t("qs_step3"))}</h3>${roNotice()}
      ${e.legacy ? notice("info", `<p>${esc(t("qs_legacy"))}</p>`) : ""}
      <div class="qs-modes" id="qsModes"></div>
      <h4 class="qs-sub">${esc(t("qs_verify_h"))}</h4>
      <p class="hint">${esc(tf("qs_verify_intro", { d: e.check_valid_days ?? 7 }))}</p>
      <div class="qs-verify">
        <section class="qs-panel" aria-labelledby="qsVaH">
          <h5 class="qs-panel__h" id="qsVaH">${icon("ruler")}${esc(t("qs_va_h"))}</h5>
          <p class="hint">${esc(t("qs_va_d"))}</p>
          <div class="qs-stage qs-stage--pick" id="qsSnapBox" style="aspect-ratio:16 / 9">
            <img id="qsSnap" alt="${esc(t("qs_snap_alt"))}">
            <svg class="qs-ov" id="qsPickOv" viewBox="0 0 1600 900" preserveAspectRatio="none" aria-hidden="true"></svg>
            <div class="qs-stage__off" id="qsSnapOff" hidden>${icon("camera", "i--24")}<span>${esc(t("qs_snap_none"))}</span></div>
          </div>
          <div class="btn-row qs-row">
            <button type="button" class="btn btn--sm" data-qs="snap">${icon("refresh")}${esc(t("qs_snap_new"))}</button>
            <button type="button" class="btn btn--sm btn--ghost" data-qs="clearpts">${icon("x")}${esc(t("qs_pts_clear"))}</button>
          </div>
          <fieldset class="qs-pts"><legend>${esc(t("qs_pts_legend"))}</legend>
            ${[["qsAx", "qs_ax"], ["qsAy", "qs_ay"], ["qsBx", "qs_bx"], ["qsBy", "qs_by"]].map(([id, k]) => fld(id, t(k), numIn(id, { min: 0, max: 100, step: "0.1" }))).join("")}
          </fieldset>
          ${fld("qsVaM", t("qs_va_dist"), numIn("qsVaM", { min: 5, max: 1000, step: "0.01", hint: 1 }), t("qs_va_dist_h"))}
          <div class="btn-row"><button type="button" class="btn" data-qs="va"${adm ? "" : " disabled"}>${icon("check")}${esc(t("qs_check"))}</button></div>
          <div class="qs-result" id="qsVaRes" aria-live="polite"></div>
        </section>
        <section class="qs-panel" aria-labelledby="qsVbH">
          <h5 class="qs-panel__h" id="qsVbH">${icon("point")}${esc(t("qs_vb_h"))}</h5>
          <ol class="qs-howto"><li>${esc(t("qs_vb_s1"))}</li><li>${esc(t("qs_vb_s2"))}</li><li>${esc(t("qs_vb_s3"))}</li></ol>
          <div class="btn-row qs-row"><button type="button" class="btn" data-qs="now"${adm ? "" : " disabled"}>${icon("point")}${esc(t("qs_vb_now"))}</button>
            <span class="qs-vbts" id="qsVbTs">${esc(t("qs_vb_ts_none"))}</span></div>
          ${fld("qsVbG", t("qs_vb_gps"), numIn("qsVbG", { min: 20, max: 300, step: "0.1", hint: 1 }), t("qs_vb_gps_h"))}
          <details class="qs-pass" id="qsPass"><summary>${esc(t("qs_vb_pick"))}</summary><div id="qsPassL"></div></details>
          ${fld("qsVbN", t("qs_vb_note"), '<input id="qsVbN" type="text" maxlength="300">')}
          <div class="btn-row"><button type="button" class="btn" data-qs="vb"${adm ? "" : " disabled"}>${icon("check")}${esc(t("qs_check"))}</button></div>
          <div class="qs-result" id="qsVbRes" aria-live="polite"></div>
        </section>
      </div>
      <p class="qs-pro">${icon("calib")}<button type="button" class="linkbtn" data-qs="pro">${esc(t("qs_pro"))}</button><span class="hint">${esc(t("qs_pro_d"))}</span></p>`);
    renderModes();
    wireVa();
    wireVb();
    q('[data-qs="pro"]').onclick = () => {
      const cid = st.cid;
      close(true);
      if (window.CalibStudio && window.CalibStudio.open) window.CalibStudio.open(cid);
      else if (R().openCalib) R().openCalib(cid);
    };
    const back = st.status.session ? 2 : 1;
    setFoot([`<button type="button" class="btn btn--ghost" data-qs="back">${icon("chevron-left")}${esc(t("qs_back"))}</button>`,
      `<button type="button" class="btn btn--primary" data-qs="done">${icon("check")}${esc(t("qs_done"))}</button>`]);
    q('#qsFoot [data-qs="back"]').onclick = () => go(back);
    q('#qsFoot [data-qs="done"]').onclick = () => close();
  }

  function renderModes() {
    const box = q("#qsModes");
    if (!box) return;
    const e = st.status.enforcement || {}, adm = isAdmin();
    const mode = e.mode, allowed = !!e.enforcement_allowed && !e.verification_expired;
    const reason = e.enforcement_allowed && e.verification_expired ? "verification_expired" : e.reason;
    const enfOn = mode === "enforcement";
    const enfChip = !enfOn ? "" : e.display === "enforcement"
      ? `<span class="chip chip--ok">${shape("circ-check", "ok")}${esc(t("qs_on"))}</span>`
      : `<span class="chip chip--caut">${shape("tri", "caut")}${esc(t("qs_on_locked"))}</span>`;
    box.innerHTML = `
      <div class="qs-modecard${mode === "monitoring" ? " is-on" : ""}">
        <p class="qs-modecard__h">${shape("circ-dash", "info", { size: 16 })}<b>${esc(t("qs_mode_mon"))}</b>${mode === "monitoring" ? `<span class="chip chip--info">${shape("circ-dash", "info")}${esc(t("qs_on"))}</span>` : ""}</p>
        <p>${esc(t("qs_mode_mon_d"))}</p>
        ${mode !== "monitoring" ? `<div class="btn-row"><button type="button" class="btn" data-mode="monitoring"${adm ? "" : " disabled"}>${esc(t("qs_to_mon"))}</button></div>` : ""}
      </div>
      <div class="qs-modecard${enfOn ? " is-on" : ""}${allowed ? "" : " is-locked"}">
        <p class="qs-modecard__h">${allowed ? shape("circ-check", "ok", { size: 16 }) : icon("lock")}<b>${esc(t("qs_mode_enf"))}</b>${enfChip}</p>
        <p>${esc(t("qs_mode_enf_d"))}</p>
        ${allowed ? "" : `<p class="qs-lock" id="qsLockWhy">${icon("lock")}<span>${esc(lockText(reason))}</span></p>`}
        ${!enfOn ? `<div class="btn-row"><button type="button" class="btn btn--primary" data-mode="enforcement"${adm && allowed ? "" : " disabled"}${allowed ? "" : ' aria-describedby="qsLockWhy"'}>${icon("check")}${esc(t("qs_to_enf"))}</button></div>` : ""}
      </div>
      <div class="qs-lastv">${verifSummary(e)}</div>`;
    box.querySelectorAll("[data-mode]").forEach((b) => { b.onclick = () => setMode(b.dataset.mode, b); });
  }

  function verifSummary(e) {
    const v = e.verification;
    if (!v) return `<p class="hint">${esc(t("qs_v_none"))}</p>`;
    const stale = e.reason === "calibration_changed";
    const ok = !!v.passed && !stale;
    const m = v.method === "control_distance" ? t("qs_va_h") : t("qs_vb_h");
    const det = v.method === "control_distance"
      ? (fin(v.error_pct) != null ? tf("qs_v_err_pct", { e: num(v.error_pct, 2), tol: num(v.tolerance_pct, 0) }) : "")
      : (fin(v.error_kmh) != null ? tf("qs_v_err_kmh", { e: num(v.error_kmh, 1), tol: num(v.tolerance_kmh, 1) }) : "");
    const exp = e.verification_expires_at ? tf(e.verification_expired ? "qs_v_expired_at" : "qs_v_expires", { at: when(isoTs(e.verification_expires_at)) }) : "";
    return `<p class="qs-lastv__p">${shape(ok ? "circ-check" : "circ-x", ok ? "ok" : "high", { size: 16 })}<span>${esc(tf("qs_v_last", { m, at: when(v.ts || isoTs(v.at)), by: v.by || "—" }))} — <b>${esc(t(v.passed ? "qs_passed" : "qs_failed"))}</b>${det ? ` (${esc(det)})` : ""}${v.passed && exp ? `; ${esc(exp)}` : ""}</span></p>`;
  }

  async function setMode(mode, btn) {
    if (mode === "enforcement") {
      const o = { title: t("qs_enf_confirm_t"), body: tf("qs_enf_confirm", { n: st.status.name || st.cid }), confirmLabel: t("qs_to_enf"), cancelLabel: t("qs_cancel") };
      const ok = window.Dialogs && window.Dialogs.confirmDialog ? await window.Dialogs.confirmDialog(o) : window.confirm(o.body);
      if (!ok || !st) return;
    }
    btn.disabled = true;
    try {
      const r = await post(`/api/autosetup/${enc(st.cid)}/mode`, { mode });
      if (!st) return;
      st.status.enforcement = r.enforcement;
      OV.at = 0;
      renderModes();
      paintSteps();
      const txt = t(mode === "enforcement" ? "qs_enf_on" : "qs_mon_on");
      msg(txt, "good");
      if (R().toast) R().toast(`${st.status.name || st.cid}: ${txt}`);
      const f = q("#qsModes [data-mode]") || q(".qs-h");
      if (f) f.focus();
    } catch (e) {
      if (!st) return;
      btn.disabled = false;
      msg(errText(e), "bad");
      if (errObj(e)) { await refresh(); if (st) renderModes(); }
    }
  }

  function checkHTML(c) {
    const ok = !!c.passed;
    let line = "";
    if (c.method === "control_distance") {
      if (fin(c.measured_m) != null) line = tf("qs_va_res", { m: num(c.measured_m, 2), d: num(c.distance_m, 2), e: num(c.error_pct, 2), tol: num(c.tolerance_pct, 0) });
    } else if (fin(c.measured_kmh) != null) {
      line = tf("qs_vb_res", { m: num(c.measured_kmh, 1), g: num(c.gps_kmh, 1), e: num(c.error_kmh, 1), tol: num(c.tolerance_kmh, 1) });
      if (c.passage && c.passage.ts) line += ` ${tf("qs_vb_when", { at: when(c.passage.ts), dt: num(c.dt_s, 0) })}`;
    }
    const why = ok ? "" : tk(`qs_cr_${c.reason}`, c.reason || "", { min_m: num(c.min_m, 0), min_kmh: num(c.min_kmh, 0) });
    return `<div class="notice notice--${ok ? "ok" : "caut"} qs-notice">${shape(ok ? "circ-check" : "circ-x", ok ? "ok" : "high", { size: 16 })}<div>
      <p><b>${esc(t(ok ? "qs_check_ok" : "qs_check_bad"))}</b></p>${line ? `<p>${esc(line)}</p>` : ""}${why ? `<p>${esc(why)}</p>` : ""}
      <p>${esc(t(ok ? "qs_check_ok_next" : "qs_check_bad_next"))}</p></div></div>`;
  }
  function afterCheck(r, resSel) {
    st.status.enforcement = r.enforcement;
    OV.at = 0;
    q(resSel).innerHTML = checkHTML(r.check || {});
    renderModes();
    paintSteps();
  }

  /* (a) kontrolattālums: divi punkti kadrā + mērlentes metri */
  function wireVa() {
    const img = q("#qsSnap"), box = q("#qsSnapBox");
    const loadSnap = () => {
      img.hidden = false;
      q("#qsSnapOff").hidden = true;
      img.src = `/api/cameras/${enc(st.cid)}/snapshot?t=${Date.now()}`;
    };
    img.onload = () => {
      const W = img.naturalWidth || 1600, H = img.naturalHeight || 900;
      box.style.aspectRatio = `${W} / ${H}`;
      q("#qsPickOv").setAttribute("viewBox", `0 0 ${W} ${H}`);
      drawPick();
    };
    img.onerror = () => { img.hidden = true; q("#qsSnapOff").hidden = false; };
    loadSnap();
    box.addEventListener("click", (ev) => {
      if (img.hidden) return;
      const r = img.getBoundingClientRect();
      if (!r.width || !r.height) return;
      const x = Math.min(1, Math.max(0, (ev.clientX - r.left) / r.width)), y = Math.min(1, Math.max(0, (ev.clientY - r.top) / r.height));
      const p = [Math.round(x * 1e5) / 1e5, Math.round(y * 1e5) / 1e5];
      if (!st.va.a || st.va.b) { st.va.a = p; st.va.b = null; } else st.va.b = p;
      ptsToInputs();
      drawPick();
    });
    q('[data-qs="snap"]').onclick = loadSnap;
    q('[data-qs="clearpts"]').onclick = () => { st.va = { a: null, b: null }; ptsToInputs(); drawPick(); };
    ["#qsAx", "#qsAy", "#qsBx", "#qsBy"].forEach((s) => { q(s).onchange = inputsToPts; });
    q('[data-qs="va"]').onclick = (e) => runVa(e.currentTarget);
  }
  function ptsToInputs() {
    const f = (v) => (v == null ? "" : (v * 100).toFixed(1));
    const { a, b } = st.va;
    q("#qsAx").value = f(a && a[0]); q("#qsAy").value = f(a && a[1]);
    q("#qsBx").value = f(b && b[0]); q("#qsBy").value = f(b && b[1]);
  }
  function inputsToPts() {
    const g = (s) => { const v = parseFloat(q(s).value); return isFinite(v) && v >= 0 && v <= 100 ? v / 100 : null; };
    const ax = g("#qsAx"), ay = g("#qsAy"), bx = g("#qsBx"), by = g("#qsBy");
    st.va.a = ax != null && ay != null ? [ax, ay] : null;
    st.va.b = bx != null && by != null ? [bx, by] : null;
    drawPick();
  }
  function drawPick() {
    const svg = q("#qsPickOv");
    if (!svg) return;
    const vb = (svg.getAttribute("viewBox") || "0 0 1600 900").split(/\s+/).map(Number);
    const W = vb[2], H = vb[3], r = Math.max(W, H) * 0.008, fs = Math.max(W, H) * 0.022;
    const { a, b } = st.va;
    let h = "";
    if (a && b) h += `<line class="qs-pick__ln" x1="${a[0] * W}" y1="${a[1] * H}" x2="${b[0] * W}" y2="${b[1] * H}"/>`;
    [[a, "A"], [b, "B"]].forEach(([p, l]) => {
      if (!p) return;
      h += `<circle class="qs-pick__pt" cx="${p[0] * W}" cy="${p[1] * H}" r="${r.toFixed(1)}"/>
        <text class="qs-pick__tx" x="${p[0] * W + r * 1.6}" y="${p[1] * H - r * 1.6}" font-size="${fs.toFixed(0)}">${l}</text>`;
    });
    svg.innerHTML = h;
  }
  async function runVa(btn) {
    const res = q("#qsVaRes"), din = q("#qsVaM");
    din.removeAttribute("aria-invalid");
    if (!st.va.a || !st.va.b) { res.innerHTML = notice("caut", `<p>${esc(t("qs_va_need_pts"))}</p>`); return; }
    const d = Number(din.value);
    if (!(d >= 5 && d <= 1000)) { din.setAttribute("aria-invalid", "true"); res.innerHTML = notice("caut", `<p>${esc(t("qs_va_need_dist"))}</p>`); din.focus(); return; }
    btn.disabled = true;
    res.innerHTML = `<p class="qs-road__st">${shape("circ-dash", "info", { size: 16 })}<span>${esc(t("qs_loading"))}</span></p>`;
    try {
      const r = await post(`/api/autosetup/${enc(st.cid)}/verify/control_distance`, { a: st.va.a, b: st.va.b, distance_m: d });
      if (!st) return;
      afterCheck(r, "#qsVaRes");
    } catch (e) {
      if (!st) return;
      res.innerHTML = notice("caut", `<p>${esc(errText(e))}</p>`);
    } finally {
      if (st && btn.isConnected) btn.disabled = !isAdmin();
    }
  }

  /* (b) kontrolbrauciens: GPS ātrums ↔ tuvākā caurbraukšana */
  function wireVb() {
    // servera laikā (S.clockSkew): caurbraukšanu meklē ±3 min logā, tāpēc pārlūka pulksteņa nobīde nedrīkst traucēt
    q('[data-qs="now"]').onclick = () => { st.vb.ts = (Date.now() + (+((R().S || {}).clockSkew) || 0)) / 1000; st.vb.track = null; const a = q('input[name="qsPassSel"][value=""]'); if (a) a.checked = true; vbTs(); };
    q('[data-qs="vb"]').onclick = (e) => runVb(e.currentTarget);
    const det = q("#qsPass");
    det.addEventListener("toggle", () => { if (det.open) loadPassages(); });
    vbTs();
  }
  function vbTs() {
    const el = q("#qsVbTs");
    if (el) el.textContent = st.vb.ts ? tf("qs_vb_ts", { at: when(st.vb.ts) }) : t("qs_vb_ts_none");
  }
  async function loadPassages() {
    const box = q("#qsPassL");
    if (!box) return;
    box.innerHTML = `<p class="hint">${esc(t("qs_loading"))}</p>`;
    let items = [];
    try { items = (await api(`/api/autosetup/${enc(st.cid)}/passages`)).items || []; } catch (e) { if (st) box.innerHTML = notice("caut", `<p>${esc(errText(e))}</p>`); return; }
    if (!st) return;
    st.passages = items;
    const vs = (v) => (v === true ? shape("circ-check", "ok", { label: t("qs_yes") }) : v === false ? shape("circ-slash", "off", { label: t("qs_no") }) : "—");
    box.innerHTML = `<div class="btn-row qs-row"><button type="button" class="btn btn--sm" data-qs="passref">${icon("refresh")}${esc(t("qs_vb_refresh"))}</button></div>
      ${items.length ? `<div class="qs-ptbl"><table class="tbl"><caption class="sr-only">${esc(t("qs_vb_list"))}</caption>
        <thead><tr><th><span class="sr-only">${esc(t("qs_vb_pick_col"))}</span></th><th>${esc(t("qs_vb_time"))}</th><th class="num">km/h</th><th>${esc(t("qs_vb_cls"))}</th><th>${esc(t("qs_vb_valid"))}</th></tr></thead>
        <tbody><tr><td><input type="radio" name="qsPassSel" id="qsP_a" value=""${st.vb.track == null ? " checked" : ""}></td><td colspan="4"><label for="qsP_a">${esc(t("qs_vb_auto"))}</label></td></tr>
        ${items.map((p, i) => `<tr><td><input type="radio" name="qsPassSel" id="qsP_${i}" value="${i}"${st.vb.track != null && st.vb.track === p.track && st.vb.ts === p.ts ? " checked" : ""}></td>
          <td><label for="qsP_${i}">${esc(when(p.ts))}</label></td><td class="num">${esc(num(p.speed, 1))}</td><td>${esc(p.cls || "—")}</td><td>${vs(p.valid)}</td></tr>`).join("")}
        </tbody></table></div>` : `<p class="hint">${esc(t("qs_vb_empty"))}</p>`}`;
    box.querySelector('[data-qs="passref"]').onclick = loadPassages;
    box.querySelectorAll('input[name="qsPassSel"]').forEach((r) => {
      r.onchange = () => {
        if (!r.checked) return;
        const p = r.value === "" ? null : st.passages[+r.value];
        st.vb.track = p && Number.isInteger(p.track) ? p.track : null;
        if (p && p.ts) st.vb.ts = p.ts;
        vbTs();
      };
    });
  }
  async function runVb(btn) {
    const res = q("#qsVbRes"), gin = q("#qsVbG");
    gin.removeAttribute("aria-invalid");
    const g = Number(gin.value);
    if (!(gin.value !== "" && g >= 20 && g <= 300)) { gin.setAttribute("aria-invalid", "true"); res.innerHTML = notice("caut", `<p>${esc(t("qs_vb_need_gps"))}</p>`); gin.focus(); return; }
    const body = { gps_kmh: g, note: (q("#qsVbN").value || "").trim().slice(0, 300) };
    if (st.vb.ts) body.ts = Math.round(st.vb.ts * 1000) / 1000;
    if (st.vb.track != null) body.track = st.vb.track;
    btn.disabled = true;
    res.innerHTML = `<p class="qs-road__st">${shape("circ-dash", "info", { size: 16 })}<span>${esc(t("qs_loading"))}</span></p>`;
    try {
      const r = await post(`/api/autosetup/${enc(st.cid)}/verify/drive`, body);
      if (!st) return;
      afterCheck(r, "#qsVbRes");
    } catch (e) {
      if (!st) return;
      res.innerHTML = notice("caut", `<p>${esc(errText(e))}</p>`);
    } finally {
      if (st && btn.isConnected) btn.disabled = !isAdmin();
    }
  }

  /* ------------------------------------------------------------------------------- kameru tabulas režīma čipi */
  function modeChip(it) {
    if (!it) return "";
    const D = { monitoring: ["circ-dash", "info", "qs_chip_mon"], enforcement: ["circ-check", "ok", "qs_chip_enf"],
      enforcement_locked: ["tri", "caut", "qs_chip_locked"] }[it.display];
    if (!D) return "";
    const why = it.display === "enforcement_locked" ? ` title="${esc(lockText(it.reason))}"` : "";
    let h = `<span class="chip chip--${D[1]}"${why}>${shape(D[0], D[1])}${esc(t(D[2]))}</span>`;
    if (it.session && LIVE.has(it.session)) h += `<span class="chip chip--info">${shape("circ-dash", "info")}${esc(t("qs_chip_learning"))}</span>`;
    return h;
  }
  function overview() {
    if (OV.items && Date.now() - OV.at < 15000) return Promise.resolve(OV.items);
    if (!OV.p) {
      OV.p = api("/api/autosetup/overview")
        .then((r) => { OV.items = (r && r.items) || {}; OV.at = Date.now(); return OV.items; })
        .catch(() => OV.items || {})
        .finally(() => { OV.p = null; });
    }
    return OV.p;
  }
  function decorate(root) {
    if (!R().api) return;
    const scope = root || document;
    const paint = (items) => scope.querySelectorAll("[data-qsmode]").forEach((el) => { el.innerHTML = modeChip(items && items[el.dataset.qsmode]); });
    if (!scope.querySelector("[data-qsmode]")) return;
    if (OV.items) paint(OV.items);
    overview().then(paint);
  }

  window.QuickSetupUI = { open, decorate, modeChip };
})();
