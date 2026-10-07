/* Kalibrācijas studija: pilnekrāna kameras kalibrēšana pār tiešraidi + ainas (zonu, joslu, noteikumu) redaktors.
   Vienīgā globālā vārdtelpa: CalibStudio (atver caur RADAR.openCalib / CalibStudio.open; open(null) = jaunas kameras režīms). */
(() => {
  "use strict";

  // ================================================================== tulkojumi [atslēga, LV, RU, EN]
  const TX = [
    ["cs_title", "Kalibrācijas studija", "Студия калибровки", "Calibration studio"],
    ["cs_mode_calib", "Kalibrācija", "Калибровка", "Calibration"],
    ["cs_mode_scene", "Aina", "Сцена", "Scene"],
    ["cs_m_points", "Punkti", "Точки", "Points"],
    ["cs_m_lanes", "Joslas", "Полосы", "Lanes"],
    ["cs_m_vanishing", "Nogriešanās punkti", "Точки схода", "Vanishing points"],
    ["cs_m_auto", "Auto", "Авто", "Auto"],
    ["cs_bg_live", "Tiešraide", "Эфир", "Live"],
    ["cs_bg_still", "Iesaldēt", "Стоп-кадр", "Freeze"],
    ["cs_bg_clean", "Tīrs fons", "Чистый фон", "Clean plate"],
    ["cs_fit", "Ietilpināt", "Вписать", "Fit"],
    ["cs_zoom_in", "Tuvināt", "Приблизить", "Zoom in"],
    ["cs_zoom_out", "Tālināt", "Отдалить", "Zoom out"],
    ["cs_undo", "Atsaukt (Ctrl+Z)", "Отменить (Ctrl+Z)", "Undo (Ctrl+Z)"],
    ["cs_redo", "Atkārtot (Ctrl+Y)", "Повторить (Ctrl+Y)", "Redo (Ctrl+Y)"],
    ["cs_grid", "Režģis", "Сетка", "Grid"],
    ["cs_grid_off", "nav", "нет", "off"],
    ["cs_residuals", "Atlikumi", "Остатки", "Residuals"],
    ["cs_loupe", "Lupa", "Лупа", "Loupe"],
    ["cs_snap", "Piesaiste malām", "Привязка к краям", "Edge snap"],
    ["cs_scene_ov", "Ainas slāņi", "Слои сцены", "Scene layers"],
    ["cs_history", "Vēsture", "История", "History"],
    ["cs_help", "Īsinājumtaustiņi", "Горячие клавиши", "Shortcuts"],
    ["cs_close", "Aizvērt", "Закрыть", "Close"],
    ["cs_panel", "Panelis", "Панель", "Panel"],
    ["cs_stage", "Kameras attēls – klikšķiniet, lai novietotu punktus", "Изображение камеры – щёлкайте, чтобы ставить точки", "Camera image – click to place points"],
    ["cs_no_frame", "Kamera nedarbojas vai vēl nav kadra. Saglabājiet iestatījumus un palaidiet kameru.", "Камера не работает или кадра ещё нет. Сохраните настройки и запустите камеру.", "Camera not running or no frame yet. Save settings and start the camera."],
    ["cs_computing", "Aprēķina…", "Расчёт…", "Computing…"],
    ["cs_loading", "Ielādē…", "Загрузка…", "Loading…"],
    ["cs_unsaved", "Ir nesaglabātas izmaiņas. Aizvērt?", "Есть несохранённые изменения. Закрыть?", "There are unsaved changes. Close anyway?"],
    ["cs_unsaved_t", "Nesaglabātas izmaiņas", "Несохранённые изменения", "Unsaved changes"],
    ["cs_discard", "Aizvērt bez saglabāšanas", "Закрыть без сохранения", "Close without saving"],
    ["cs_keep", "Turpināt rediģēt", "Продолжить редактирование", "Keep editing"],
    ["cs_marked", "atzīmēts", "отмечен", "marked"],
    ["cs_outlier", "izlēcējs", "выброс", "outlier"],
    ["cs_integrity_bad", "integritāte bojāta", "целостность нарушена", "integrity broken"],
    ["cs_hash_ok", "jaucējvērtība sakrīt", "хэш совпадает", "hash matches"],
    ["cs_old", "Bija", "Было", "Was"],
    ["cs_new", "Kļūst", "Станет", "Becomes"],
    ["cs_field", "Lauks", "Поле", "Field"],
    ["cs_tools", "Rīki", "Инструменты", "Tools"],
    ["cs_t_select", "Atlasīt/vilkt", "Выбор/перетаскивание", "Select/drag"],
    ["cs_t_point", "+ Punkts", "+ Точка", "+ Point"],
    ["cs_t_check", "+ Kontrole", "+ Контроль", "+ Check"],
    ["cs_t_zone", "Mērīšanas zona", "Зона измерения", "Measurement zone"],
    ["cs_t_ruler", "Lineāls", "Линейка", "Ruler"],
    ["cs_t_line", "+ Joslas līnija", "+ Линия полосы", "+ Lane line"],
    ["cs_t_ref", "+ Garenatskaite", "+ Продольный эталон", "+ Longitudinal ref"],
    ["cs_t_road", "+ Ceļa virziena līnija", "+ Линия вдоль дороги", "+ Road-direction line"],
    ["cs_t_cross", "+ Šķērslīnija", "+ Поперечная линия", "+ Cross line"],
    ["cs_t_scale", "Mērogs (attālums)", "Масштаб (расстояние)", "Scale (distance)"],
    ["cs_t_lane", "+ Josla", "+ Полоса", "+ Lane"],
    ["cs_t_loopA", "Cilpa A", "Петля A", "Loop A"],
    ["cs_t_loopB", "Cilpa B", "Петля B", "Loop B"],
    ["cs_t_stop", "Stop līnija", "Стоп-линия", "Stop line"],
    ["cs_t_tl", "Luksofora ROI", "ROI светофора", "Traffic-light ROI"],
    ["cs_t_nostop", "+ Apstāties aizliegts", "+ Остановка запрещена", "+ No-stopping zone"],
    ["cs_t_approach", "Pieejas puse", "Сторона подъезда", "Approach side"],
    ["cs_h_select", "Velciet punktus; bultiņas – 1 px, Shift – 10 px, Alt – 0,1 px. Ritenis – tālummaiņa, labā poga/atstarpe – pārvietot.", "Перетаскивайте точки; стрелки – 1 px, Shift – 10 px, Alt – 0,1 px. Колесо – масштаб, правая кнопка/пробел – панорама.", "Drag points; arrows – 1 px, Shift – 10 px, Alt – 0.1 px. Wheel – zoom, right button/space – pan."],
    ["cs_h_point", "Klikšķiniet uz ceļa punkta ar zināmām koordinātēm (marķējuma stūris, vāks, stabiņa pamatne). Pēc tam ievadiet X, Y metros.", "Щёлкните по точке дороги с известными координатами (угол разметки, люк, основание столбика). Затем введите X, Y в метрах.", "Click a road point with known coordinates (marking corner, manhole, post base). Then enter X, Y in metres."],
    ["cs_h_check", "Divi klikšķi – neatkarīgs kontroles attālums (netiek izmantots aprēķinā, tikai pārbaudei).", "Два щелчка – независимое контрольное расстояние (не участвует в расчёте, только для проверки).", "Two clicks – an independent check distance (not used in the solve, only for verification)."],
    ["cs_h_zone", "Klikšķiniet daudzstūri, kur mēra ātrumu; Enter – pabeigt.", "Щёлкайте многоугольник зоны измерения скорости; Enter – завершить.", "Click the polygon where speed is measured; Enter to finish."],
    ["cs_h_ruler", "Divi klikšķi – attālums metros ar nenoteiktību.", "Два щелчка – расстояние в метрах с неопределённостью.", "Two clicks – distance in metres with uncertainty."],
    ["cs_h_line", "Klikšķiniet vairākus punktus gar vienu joslas robežlīniju (no tuvuma uz tālumu); Enter – pabeigt.", "Щёлкайте несколько точек вдоль одной границы полосы (от ближней к дальней); Enter – завершить.", "Click several points along one lane boundary (near to far); Enter to finish."],
    ["cs_h_ref", "Divi klikšķi gar joslu – zināms garenattālums (svītra, svītra+atstarpe, stabiņi).", "Два щелчка вдоль полосы – известное продольное расстояние (штрих, штрих+разрыв, столбики).", "Two clicks along the lane – a known longitudinal distance (dash, dash+gap, posts)."],
    ["cs_h_road", "Līnija paralēli ceļam (joslu malas, apmales); Enter – pabeigt.", "Линия параллельно дороге (края полос, бордюры); Enter – завершить.", "Line parallel to the road (lane edges, kerbs); Enter to finish."],
    ["cs_h_cross", "Līnija perpendikulāri ceļam (stop līnija, gājēju pāreja); Enter – pabeigt.", "Линия перпендикулярно дороге (стоп-линия, переход); Enter – завершить.", "Line perpendicular to the road (stop line, crossing); Enter to finish."],
    ["cs_h_scale", "Divi klikšķi uz ceļa – zināms attālums mērogam.", "Два щелчка на дороге – известное расстояние для масштаба.", "Two clicks on the road – a known distance for scale."],
    ["cs_h_lane", "Joslas daudzstūris, Enter; tad 2 klikšķi braukšanas virzienā.", "Многоугольник полосы, Enter; затем 2 щелчка по направлению движения.", "Lane polygon, Enter; then 2 clicks in the driving direction."],
    ["cs_h_lane_dir", "Tagad 2 klikšķi braukšanas virzienā.", "Теперь 2 щелчка по направлению движения.", "Now 2 clicks in the driving direction."],
    ["cs_h_loopA", "Divi punkti – pirmā virtuālā līnija pāri joslām.", "Две точки – первая виртуальная линия поперёк полос.", "Two points – first virtual line across lanes."],
    ["cs_h_loopB", "Divi punkti – otrā virtuālā līnija.", "Две точки – вторая виртуальная линия.", "Two points – second virtual line."],
    ["cs_h_stop", "Divi punkti – stop līnija pie luksofora.", "Две точки – стоп-линия у светофора.", "Two points – stop line at the traffic light."],
    ["cs_h_tl", "Divi pretēji luksofora taisnstūra stūri.", "Два противоположных угла прямоугольника светофора.", "Two opposite corners of the traffic-light box."],
    ["cs_h_nostop", "Daudzstūris, kur apstāties aizliegts; Enter – pabeigt.", "Многоугольник, где остановка запрещена; Enter – завершить.", "Polygon where stopping is prohibited; Enter to finish."],
    ["cs_h_approach", "Viens punkts tajā stop līnijas pusē, no kuras brauc transportlīdzekļi.", "Одна точка на той стороне стоп-линии, откуда едут ТС.", "One point on the side of the stop line vehicles come from."],
    ["cs_need_pts", "Vajag vismaz {n} punktus", "Нужно минимум {n} точек", "At least {n} points needed"],
    ["cs_points", "Kalibrācijas punkti", "Точки калибровки", "Calibration points"],
    ["cs_axes", "X – šķērsām (pa labi), Y – gar ceļu (prom no kameras), metri. Izmantojiet uz vietas uzmērītas koordinātes (rulete, tahimetrs, GNSS).", "X – поперёк (вправо), Y – вдоль дороги (от камеры), метры. Используйте измеренные на месте координаты (рулетка, тахеометр, GNSS).", "X – across (right), Y – along the road (away from camera), metres. Use coordinates surveyed on site (tape, total station, GNSS)."],
    ["cs_need_4", "Vajag ≥4 punktus ar koordinātēm (≥6 – izlēcēju atklāšanai un LOO).", "Нужно ≥4 точек с координатами (≥6 – для поиска выбросов и LOO).", "≥4 points with coordinates needed (≥6 for outlier detection and LOO)."],
    ["cs_col_x", "X, m", "X, м", "X, m"],
    ["cs_col_y", "Y, m", "Y, м", "Y, m"],
    ["cs_col_sigma", "σ, m", "σ, м", "σ, m"],
    ["cs_col_res", "Δ, m", "Δ, м", "Δ, m"],
    ["cs_col_on", "Lietot", "Исп.", "Use"],
    ["cs_quickfill", "Ātrā aizpilde (taisnstūris)", "Быстрое заполнение (прямоугольник)", "Quick fill (rectangle)"],
    ["cs_qf_hint", "Pēdējiem 4 punktiem secībā: tuvu-kr., tuvu-lab., tālu-lab., tālu-kr.", "Последним 4 точкам по порядку: ближн.-лев., ближн.-прав., дальн.-прав., дальн.-лев.", "Last 4 points in order: near-left, near-right, far-right, far-left."],
    ["cs_width", "Platums", "Ширина", "Width"],
    ["cs_length", "Garums", "Длина", "Length"],
    ["cs_apply", "Piešķirt", "Применить", "Apply"],
    ["cs_custom", "— vērtība —", "— значение —", "— value —"],
    ["cs_lines", "Joslu robežlīnijas", "Границы полос", "Lane boundaries"],
    ["cs_line_n", "Līnija {n}", "Линия {n}", "Line {n}"],
    ["cs_widths", "Joslu platumi (no kreisās uz labo)", "Ширины полос (слева направо)", "Lane widths (left to right)"],
    ["cs_width_all", "Visiem platumiem", "Для всех ширин", "For all widths"],
    ["cs_width_sigma", "Platuma σ, m", "σ ширины, м", "Width σ, m"],
    ["cs_refs", "Garenatskaites", "Продольные эталоны", "Longitudinal references"],
    ["cs_dist", "Attālums", "Расстояние", "Distance"],
    ["cs_measured", "Izmērīts", "Измерено", "Measured"],
    ["cs_preset", "Sagatave", "Шаблон", "Preset"],
    ["cs_roll", "Sasvērums", "Крен", "Roll"],
    ["cs_roll_auto", "automātiski", "автоматически", "automatic"],
    ["cs_roll_zero", "0° (pieņemts)", "0° (принят)", "0° (assumed)"],
    ["cs_roll_free", "brīvs", "свободный", "free"],
    ["cs_road_lines", "Ceļa virziena līnijas", "Линии вдоль дороги", "Road-direction lines"],
    ["cs_cross_lines", "Šķērslīnijas", "Поперечные линии", "Cross lines"],
    ["cs_scale_mode", "Mērogs", "Масштаб", "Scale"],
    ["cs_scale_dist", "Zināms attālums", "Известное расстояние", "Known distance"],
    ["cs_scale_height", "Kameras augstums", "Высота камеры", "Camera height"],
    ["cs_height", "Augstums virs ceļa", "Высота над дорогой", "Height above road"],
    ["cs_focal_opt", "Fokusa attālums (neobligāti)", "Фокусное расстояние (необязательно)", "Focal length (optional)"],
    ["cs_scale_seg", "Mēroga nogrieznis", "Отрезок масштаба", "Scale segment"],
    ["cs_none", "nav", "нет", "none"],
    ["cs_auto_title", "Automātisks ieteikums no satiksmes", "Автоматическое предложение по трафику", "Automatic suggestion from traffic"],
    ["cs_auto_hint", "Izmanto pabeigto trajektoriju nogriešanās punktu, transportlīdzekļu malas un ES numura zīmes platumu (0,520 m). Rezultāts ir tikai ieteikums – pirms saglabāšanas pārbaudiet ar kontroles attālumiem.", "Использует точку схода траекторий, края ТС и ширину номера ЕС (0,520 м). Результат – только предложение: перед сохранением проверьте контрольными расстояниями.", "Uses the vanishing point of completed trajectories, vehicle edges and the EU plate width (0.520 m). The result is only a suggestion – verify with check distances before saving."],
    ["cs_auto_run", "Analizēt satiksmi", "Анализировать трафик", "Analyse traffic"],
    ["cs_auto_use", "Izmantot kā sākumpunktu (Punkti)", "Использовать как начальные точки", "Use as starting points"],
    ["cs_auto_used", "Ieteikums pārnests uz punktu metodi. Pievienojiet kontroles attālumus un pārbaudiet.", "Предложение перенесено в метод точек. Добавьте контрольные расстояния и проверьте.", "Suggestion moved to the points method. Add check distances and verify."],
    ["cs_conf", "Ticamība", "Достоверность", "Confidence"],
    ["cs_conf_high", "augsta", "высокая", "high"],
    ["cs_conf_medium", "vidēja", "средняя", "medium"],
    ["cs_conf_low", "zema", "низкая", "low"],
    ["cs_tracks", "Trajektorijas", "Траектории", "Trajectories"],
    ["cs_focal_src", "Fokusa avots", "Источник фокуса", "Focal source"],
    ["cs_scale_src", "Mēroga avots", "Источник масштаба", "Scale source"],
    ["cs_median_speed", "Mediānais ātrums", "Медианная скорость", "Median speed"],
    ["cs_checks", "Kontroles attālumi", "Контрольные расстояния", "Check distances"],
    ["cs_checks_hint", "Vismaz viens neatkarīgs, uz vietas izmērīts attālums ir obligāts vērtējumam „Laba”.", "Для оценки «Хорошая» обязательно хотя бы одно независимое расстояние, измеренное на месте.", "At least one independent distance measured on site is required for a “Good” rating."],
    ["cs_true", "Patiess", "Истинное", "True"],
    ["cs_meas", "Mērīts", "Измерено", "Measured"],
    ["cs_err", "Kļūda", "Ошибка", "Error"],
    ["cs_zone", "Mērīšanas zona", "Зона измерения", "Measurement zone"],
    ["cs_zone_draw", "Zīmēt", "Нарисовать", "Draw"],
    ["cs_zone_sugg", "Izmantot ieteikto", "Использовать предложенную", "Use suggested"],
    ["cs_zone_clear", "Notīrīt", "Очистить", "Clear"],
    ["cs_zone_none", "Zona nav norādīta – izmanto kalibrēto apgabalu.", "Зона не задана – используется калиброванная область.", "No zone – the calibrated area is used."],
    ["cs_zone_len", "Ceļa garums zonā", "Длина пути в зоне", "Path length in zone"],
    ["cs_zone_out", "Ārpus kalibrētā apgabala", "Вне калиброванной области", "Outside calibrated area"],
    ["cs_sugg_info", "Ieteiktā zona: {len} m, gadījuma σ {rp} %", "Предложенная зона: {len} м, случайная σ {rp} %", "Suggested zone: {len} m, random σ {rp} %"],
    ["cs_ref_speed", "Atsauces ātrums", "Опорная скорость", "Reference speed"],
    ["cs_quality", "Kvalitāte un nenoteiktība", "Качество и неопределённость", "Quality and uncertainty"],
    ["cs_q_none", "Ievadiet datus – kvalitāte tiks aprēķināta automātiski.", "Введите данные – качество рассчитается автоматически.", "Enter data – quality is computed automatically."],
    ["cs_r_green", "Laba", "Хорошая", "Good"],
    ["cs_r_amber", "Pieņemama", "Приемлемая", "Acceptable"],
    ["cs_r_red", "Jāpārkalibrē", "Нужна перекалибровка", "Recalibrate"],
    ["cs_rms", "RMS atlikums", "RMS остаток", "RMS residual"],
    ["cs_max", "Maks. atlikums", "Макс. остаток", "Max residual"],
    ["cs_loo", "LOO (atstāj vienu ārā)", "LOO (исключить один)", "LOO (leave-one-out)"],
    ["cs_dof", "Brīvības pakāpes", "Степени свободы", "Degrees of freedom"],
    ["cs_mpp", "m/px tuvu / tālu", "м/px близко / далеко", "m/px near / far"],
    ["cs_u_sys", "Sistemātiskā U95 (kalibrācija)", "Систематическая U95 (калибровка)", "Systematic U95 (calibration)"],
    ["cs_u_rand", "Gadījuma σ pie {v} km/h", "Случайная σ при {v} км/ч", "Random σ at {v} km/h"],
    ["cs_u_total", "Kopējā U95 pie {v} km/h", "Общая U95 при {v} км/ч", "Total U95 at {v} km/h"],
    ["cs_mc", "Monte Karlo paraugi", "Выборки Монте-Карло", "Monte Carlo samples"],
    ["cs_speed_tbl", "Paredzamā ātruma nenoteiktība (k=2)", "Ожидаемая неопределённость скорости (k=2)", "Expected speed uncertainty (k=2)"],
    ["cs_samples", "kadri", "кадры", "frames"],
    ["cs_law_note", "Izpildlaika σ neietver kalibrācijas sistemātisko kļūdu; tai jābūt krietni mazākai par ierīces kļūdas atskaitījumu (3 km/h līdz 100 km/h, 3 % virs).", "Сигма в работе не включает систематическую ошибку калибровки; она должна быть намного меньше вычета погрешности прибора (3 км/ч до 100 км/ч, 3 % выше).", "Runtime σ does not include the calibration's systematic error; it must stay well below the device error deduction (3 km/h up to 100 km/h, 3 % above)."],
    ["cs_camera", "Kamera", "Камера", "Camera"],
    ["cs_focal", "Fokusa attālums", "Фокусное расстояние", "Focal length"],
    ["cs_hfov", "Horizontālais skata leņķis", "Горизонтальный угол обзора", "Horizontal FOV"],
    ["cs_tilt", "Slīpums", "Наклон", "Tilt"],
    ["cs_pan", "Pagrieziens", "Поворот", "Pan"],
    ["cs_cam_h", "Augstums", "Высота", "Height"],
    ["cs_zone_dist", "Attālums līdz zonai", "Расстояние до зоны", "Distance to zone"],
    ["cs_assumptions", "Pieņēmumi", "Допущения", "Assumptions"],
    ["cs_a_principal_point_center", "galvenais punkts attēla centrā", "главная точка в центре кадра", "principal point at image centre"],
    ["cs_a_square_pixels", "kvadrātiski pikseļi", "квадратные пиксели", "square pixels"],
    ["cs_a_no_distortion", "bez objektīva kropļojumiem", "без дисторсии объектива", "no lens distortion"],
    ["cs_a_roll_zero", "sasvērums 0°", "крен 0°", "roll 0°"],
    ["cs_a_focal_given", "fokusa attālums norādīts", "фокусное расстояние задано", "focal length given"],
    ["cs_ruler", "Lineāls", "Линейка", "Ruler"],
    ["cs_verify", "Kontrolbrauciens", "Контрольный заезд", "Verification drive"],
    ["cs_verify_hint", "Brauciet caur zonu ar etalona ātrumu (GNSS/kalibrēts mērītājs) un ievadiet atsauces vērtību katram braucienam.", "Проезжайте зону с эталонной скоростью (GNSS/поверенный измеритель) и введите опорное значение для каждого проезда.", "Drive through the zone at a reference speed (GNSS/calibrated meter) and enter the reference for each pass."],
    ["cs_verify_wait", "Gaida braucienus šajā kamerā…", "Ожидание проездов этой камеры…", "Waiting for passes on this camera…"],
    ["cs_ref_kmh", "Atsauce", "Эталон", "Reference"],
    ["cs_ref_device", "Etalona ierīce", "Эталонный прибор", "Reference device"],
    ["cs_comment", "Komentārs", "Комментарий", "Comment"],
    ["cs_ver_save", "Saglabāt protokolu", "Сохранить протокол", "Save protocol"],
    ["cs_ver_saved", "Kontrolbrauciena protokols saglabāts", "Протокол контрольного заезда сохранён", "Verification protocol saved"],
    ["cs_ver_need", "Ievadiet atsauces ātrumu vismaz vienam braucienam un etalona ierīci.", "Введите эталонную скорость хотя бы для одного проезда и эталонный прибор.", "Enter a reference speed for at least one pass and the reference device."],
    ["cs_ver_prev", "Iepriekšējie protokoli", "Предыдущие протоколы", "Previous protocols"],
    ["cs_ver_ok", "visi atskaitījuma robežās", "все в пределах вычета", "all within deduction"],
    ["cs_ver_bad", "ir ārpus atskaitījuma", "есть вне вычета", "some outside deduction"],
    ["cs_save", "Saglabāt jaunu versiju", "Сохранить новую версию", "Save new version"],
    ["cs_save_title", "Saglabāšana", "Сохранение", "Saving"],
    ["cs_comment_req", "Obligāts komentārs (kas, kā un ar ko mērīts) – vismaz 5 rakstzīmes.", "Обязательный комментарий (что, как и чем измерено) – минимум 5 символов.", "Mandatory comment (what, how and with what measured) – at least 5 characters."],
    ["cs_ack_red", "Apzinos, ka kvalitāte ir nepietiekama (jāpārkalibrē), un saglabāju tikai pārbaudei, ne sodiem.", "Понимаю, что качество недостаточное (нужна перекалибровка), и сохраняю только для проверки, не для штрафов.", "I understand the quality is insufficient (recalibrate) and save for testing only, not for fines."],
    ["cs_saved_v", "Kalibrācija saglabāta: versija {v}", "Калибровка сохранена: версия {v}", "Calibration saved: version {v}"],
    ["cs_read_only", "Tikai skatīšanās: saglabāt var uzraugs vai administrators.", "Только просмотр: сохранять может супервайзер или администратор.", "View only: a supervisor or administrator can save."],
    ["cs_auto_no_save", "Automātisko ieteikumu nevar saglabāt tieši – pārnesiet to uz punktu metodi un pārbaudiet.", "Автоматическое предложение нельзя сохранить напрямую – перенесите в метод точек и проверьте.", "An auto suggestion cannot be saved directly – move it to the points method and verify."],
    ["cs_current", "Pašreizējā", "Текущая", "Current"],
    ["cs_legacy", "Vecā formāta kalibrācija (bez versijas). Saglabājiet, lai izveidotu 1. versiju ar jaucējvērtību un kvalitātes novērtējumu.", "Калибровка старого формата (без версии). Сохраните, чтобы создать версию 1 с хэшем и оценкой качества.", "Legacy calibration (no version). Save to create version 1 with a hash and quality assessment."],
    ["cs_chain_bad", "Kalibrācijas vēstures integritātes problēma: {p}", "Нарушена целостность истории калибровки: {p}", "Calibration history integrity problem: {p}"],
    ["cs_c_record_hash", "ieraksta jaucējvērtība nesakrīt", "хэш записи не совпадает", "record hash mismatch"],
    ["cs_c_chain_broken", "ķēde pārtraukta", "цепочка нарушена", "chain broken"],
    ["cs_c_config_not_in_history", "konfigurācijas kalibrācija nav vēsturē", "калибровки из конфигурации нет в истории", "configured calibration not in history"],
    ["cs_c_config_modified", "konfigurācija labota ārpus studijas", "конфигурация изменена вне студии", "configuration edited outside the studio"],
    ["cs_hist_title", "Kalibrācijas vēsture", "История калибровки", "Calibration history"],
    ["cs_chain_ok", "SHA-256 ķēde vesela", "Цепочка SHA-256 цела", "SHA-256 chain intact"],
    ["cs_hist_empty", "Versiju vēl nav.", "Версий пока нет.", "No versions yet."],
    ["cs_diff", "Izmaiņas pret v{v}", "Изменения относительно v{v}", "Changes vs v{v}"],
    ["cs_no_diff", "Bez izmaiņām", "Без изменений", "No changes"],
    ["cs_load_editor", "Ielādēt redaktorā", "Загрузить в редактор", "Load into editor"],
    ["cs_rollback", "Atgriezt šo versiju", "Откатить к этой версии", "Roll back to this version"],
    ["cs_rollback_c", "Atgriešanas iemesls", "Причина отката", "Reason for rollback"],
    ["cs_rolled", "Atgriezta v{from} kā v{v}", "Восстановлена v{from} как v{v}", "Restored v{from} as v{v}"],
    ["cs_by", "Saglabāja", "Сохранил", "Saved by"],
    ["cs_rollback_of", "atgriešana no v{v}", "откат с v{v}", "rollback of v{v}"],
    ["cs_scene_zones", "Zonas un joslas", "Зоны и полосы", "Zones and lanes"],
    ["cs_scene_settings", "Iestatījumi", "Настройки", "Settings"],
    ["cs_scene_save", "Saglabāt ainu", "Сохранить сцену", "Save scene"],
    ["cs_scene_saved", "Ainas iestatījumi saglabāti", "Настройки сцены сохранены", "Scene settings saved"],
    ["cs_scene_admin", "Ainas iestatījumus maina tikai administrators.", "Настройки сцены меняет только администратор.", "Only an administrator can change scene settings."],
    ["cs_lane_n", "Josla {n}", "Полоса {n}", "Lane {n}"],
    ["cs_lane_normal", "parasta", "обычная", "normal"],
    ["cs_lane_bus", "sabiedriskā transporta", "общественного транспорта", "bus lane"],
    ["cs_allowed", "Atļauts", "Разрешено", "Allowed"],
    ["cs_cls_bus", "autobusi", "автобусы", "buses"],
    ["cs_cls_truck", "kravas", "грузовые", "trucks"],
    ["cs_cls_motorcycle", "motocikli", "мотоциклы", "motorcycles"],
    ["cs_taxi", "taksometri", "такси", "taxis"],
    ["cs_schedule", "Grafiks (piem. weekdays 07:00-10:00)", "График (напр. weekdays 07:00-10:00)", "Schedule (e.g. weekdays 07:00-10:00)"],
    ["cs_no_dir", "nav virziena", "нет направления", "no direction"],
    ["cs_zone_n", "Zona {n}", "Зона {n}", "Zone {n}"],
    ["cs_dwell", "Maks. stāvēšana, s", "Макс. стоянка, с", "Max dwell, s"],
    ["cs_loops", "Virtuālās cilpas", "Виртуальные петли", "Virtual loops"],
    ["cs_loops_d", "Attālums A–B, m", "Расстояние A–B, м", "Distance A–B, m"],
    ["cs_loops_calc", "No kalibrācijas", "Из калибровки", "From calibration"],
    ["cs_loops_calc_r", "Pēc kalibrācijas: {d} ± {s} m (uzmēriet uz vietas!)", "По калибровке: {d} ± {s} м (измерьте на месте!)", "From calibration: {d} ± {s} m (measure on site!)"],
    ["cs_stop_line", "Stop līnija", "Стоп-линия", "Stop line"],
    ["cs_tl_roi", "Luksofora ROI", "ROI светофора", "Traffic-light ROI"],
    ["cs_approach", "Pieejas punkts", "Точка подъезда", "Approach point"],
    ["cs_delete", "Dzēst", "Удалить", "Delete"],
    ["cs_empty", "—", "—", "—"],
    ["cs_src", "Avots", "Источник", "Source"],
    ["cs_id", "ID", "ID", "ID"],
    ["cs_name", "Nosaukums", "Название", "Name"],
    ["cs_source", "Video avots (RTSP/HTTP URL, fails vai kameras nr.)", "Видеоисточник (RTSP/HTTP URL, файл или номер камеры)", "Video source (RTSP/HTTP URL, file or camera no.)"],
    ["cs_source_masked", "Paroles slēptas (***). Ja nemaināt, tiek paturētas esošās.", "Пароли скрыты (***). Если не менять, сохранятся текущие.", "Passwords hidden (***). Left unchanged, the current ones are kept."],
    ["cs_enabled", "Ieslēgta", "Включена", "Enabled"],
    ["cs_location", "Atrašanās vieta", "Местоположение", "Location"],
    ["cs_lat", "Platums (lat)", "Широта (lat)", "Latitude"],
    ["cs_lon", "Garums (lon)", "Долгота (lon)", "Longitude"],
    ["cs_road", "Ceļš/iela", "Дорога/улица", "Road/street"],
    ["cs_km", "km", "км", "km"],
    ["cs_direction", "Virziens", "Направление", "Direction"],
    ["cs_speed_regime", "Ātruma režīms", "Скоростной режим", "Speed regime"],
    ["cs_ztype", "Zonas tips", "Тип зоны", "Zone type"],
    ["cs_z_urban", "Apdzīvota vieta (50)", "Населённый пункт (50)", "Built-up area (50)"],
    ["cs_z_residential_zone", "Dzīvojamā zona (20)", "Жилая зона (20)", "Residential zone (20)"],
    ["cs_z_rural_paved", "Ārpus apdz. vietām, segums (90/80)", "Вне населённых пунктов, покрытие (90/80)", "Outside built-up, paved (90/80)"],
    ["cs_z_rural_gravel", "Grants ceļš (80)", "Гравийная дорога (80)", "Gravel road (80)"],
    ["cs_posted", "Zīme, km/h", "Знак, км/ч", "Sign, km/h"],
    ["cs_posted_heavy", "Smagajiem, km/h", "Для тяжёлых, км/ч", "Heavy vehicles, km/h"],
    ["cs_seasonal", "Sezonālais 100 km/h (01.03.–30.11.)", "Сезонные 100 км/ч (01.03.–30.11.)", "Seasonal 100 km/h (01.03–30.11)"],
    ["cs_rules", "Noteikumi", "Правила", "Rules"],
    ["cs_rule_speeding", "Ātruma kontrole", "Контроль скорости", "Speed enforcement"],
    ["cs_rule_red_light", "Sarkanā gaisma", "Красный свет", "Red light"],
    ["cs_rule_bus_lane", "Sabiedriskā transporta josla", "Полоса общественного транспорта", "Bus lane"],
    ["cs_rule_wrong_way", "Braukšana pretējā virzienā", "Движение во встречном направлении", "Wrong-way driving"],
    ["cs_rule_safe_distance", "Droša distance (pilots)", "Безопасная дистанция (пилот)", "Safe distance (pilot)"],
    ["cs_rule_no_stopping", "Apstāšanās aizliegums", "Запрет остановки", "No stopping"],
    ["cs_rule_stopped_vehicle", "Apstājies TL (incidents)", "Остановившееся ТС (инцидент)", "Stopped vehicle (incident)"],
    ["cs_rule_pedestrian_on_road", "Gājējs uz brauktuves", "Пешеход на проезжей части", "Pedestrian on roadway"],
    ["cs_rule_registry_checks", "OCTA / tehniskā apskate (CSDD)", "ОСАГО / техосмотр (CSDD)", "Insurance / inspection (CSDD)"],
    ["cs_new_cam", "Jauna kamera", "Новая камера", "New camera"],
    ["cs_bad_id", "ID: tikai burti, cipari, _ un - (līdz 64)", "ID: только буквы, цифры, _ и - (до 64)", "ID: letters, digits, _ and - only (up to 64)"],
    ["cs_verify_site", "pārbaudiet uz vietas", "проверьте на месте", "verify on site"],
    ["cs_sources", "Avoti", "Источники", "Sources"],
    ["cs_keys", "V – atlasīt un vilkt · 1–9 – rīki · Bultiņas – pārbīdīt atlasīto punktu (Shift ×10, Alt ×0,1) · Del – dzēst · Enter – pabeigt figūru · Esc – atcelt vai noņemt atlasi · Ctrl+Z – atsaukt · Ctrl+Shift+Z vai Ctrl+Y – atkārtot · F – ietilpināt · 0 – 1:1 · + / − – tālummaiņa · G – režģis · L – lupa · S – piesaiste · R – atlikumi · Atstarpe + vilkt – pārvietot", "V – выбор и перетаскивание · 1–9 – инструменты · Стрелки – сдвиг выбранной точки (Shift ×10, Alt ×0,1) · Del – удалить · Enter – завершить фигуру · Esc – отмена или снять выбор · Ctrl+Z – отменить · Ctrl+Shift+Z или Ctrl+Y – повторить · F – вписать · 0 – 1:1 · + / − – масштаб · G – сетка · L – лупа · S – привязка · R – остатки · Пробел + тянуть – панорама", "V – select and drag · 1–9 – tools · Arrows – nudge selected point (Shift ×10, Alt ×0.1) · Del – delete · Enter – finish shape · Esc – cancel or deselect · Ctrl+Z – undo · Ctrl+Shift+Z or Ctrl+Y – redo · F – fit · 0 – 1:1 · + / − – zoom · G – grid · L – loupe · S – snap · R – residuals · Space + drag – pan"],
    ["cs_hor", "horizonts", "горизонт", "horizon"],
    ["cs_res_x", "atlikumi ×{k}", "остатки ×{k}", "residuals ×{k}"],
    ["cs_fs_vp2", "šķērsvirziena VP", "VP поперечного направления", "cross-direction VP"],
    ["cs_fs_vp3", "vertikāļu VP", "VP вертикалей", "vertical VP"],
    ["cs_fs_vp2+vp3", "abi VP (saskan)", "оба VP (согласуются)", "both VPs (agree)"],
    ["cs_fs_assumed", "pieņemts (60°)", "принято (60°)", "assumed (60°)"],
    ["cs_ss_plates", "ES numura zīmes", "номера ЕС", "EU plates"],
    ["cs_ss_car_width", "auto platums", "ширина авто", "car width"],
    // kļūdas
    ["cs_e_bad_input", "Nederīga ievade", "Неверный ввод", "Invalid input"],
    ["cs_e_net", "Tīkla kļūda", "Ошибка сети", "Network error"],
    ["cs_e_bad_method", "Nezināma metode", "Неизвестный метод", "Unknown method"],
    ["cs_e_too_many_inputs", "Pārāk daudz ievades elementu", "Слишком много элементов ввода", "Too many inputs"],
    ["cs_e_need_4_points", "Vajag ≥4 punktus ar koordinātēm (ir {n})", "Нужно ≥4 точек с координатами (есть {n})", "≥4 points with coordinates needed (have {n})"],
    ["cs_e_points_collinear", "Punkti ir uz vienas taisnes – izvēlieties punktus abās ceļa pusēs un dažādos attālumos", "Точки на одной прямой – выберите точки по обе стороны дороги и на разных расстояниях", "Points are collinear – choose points on both sides of the road at different distances"],
    ["cs_e_solve_failed", "Aprēķins neizdevās", "Расчёт не удался", "Solve failed"],
    ["cs_e_need_2_lines", "Vajag ≥2 joslu līnijas (ir {n})", "Нужно ≥2 линии полос (есть {n})", "≥2 lane lines needed (have {n})"],
    ["cs_e_need_widths", "Ievadiet {n} joslu platumus", "Введите {n} ширин полос", "Enter {n} lane widths"],
    ["cs_e_need_longitudinal_ref", "Vajag ≥1 garenatskaiti (svītra, attālums starp stabiņiem…)", "Нужен ≥1 продольный эталон (штрих, расстояние между столбиками…)", "≥1 longitudinal reference needed (dash, distance between posts…)"],
    ["cs_e_line_horizontal", "Joslas līnija ir horizontāla – zīmējiet līnijas gar ceļu", "Линия полосы горизонтальна – рисуйте линии вдоль дороги", "Lane line is horizontal – draw lines along the road"],
    ["cs_e_vp_at_infinity", "Līnijas ir paralēlas attēlā – nogriešanās punkts bezgalībā", "Линии параллельны на изображении – точка схода в бесконечности", "Lines are parallel in the image – vanishing point at infinity"],
    ["cs_e_vp_below_lines", "Nogriešanās punkts zem līnijām – pārbaudiet līnijas", "Точка схода ниже линий – проверьте линии", "Vanishing point below the lines – check the lines"],
    ["cs_e_lanes_inconsistent", "Līnijas, platumi un atskaites nesaskan – pārbaudiet ievadi", "Линии, ширины и эталоны не согласуются – проверьте ввод", "Lines, widths and references are inconsistent – check the input"],
    ["cs_e_need_2_road_lines", "Vajag ≥2 ceļa virziena līnijas (ir {n})", "Нужно ≥2 линии вдоль дороги (есть {n})", "≥2 road-direction lines needed (have {n})"],
    ["cs_e_need_cross_lines", "Vajag ≥2 šķērslīnijas vai fokusa attālumu (ir {n})", "Нужно ≥2 поперечные линии или фокусное расстояние (есть {n})", "≥2 cross lines or a focal length needed (have {n})"],
    ["cs_e_need_scale", "Norādiet mērogu: zināmu attālumu vai kameras augstumu", "Задайте масштаб: известное расстояние или высоту камеры", "Provide scale: a known distance or camera height"],
    ["cs_e_segment_too_short", "Nogrieznis par īsu", "Отрезок слишком короткий", "Segment too short"],
    ["cs_e_vp2_at_infinity", "Šķērslīnijas paralēlas attēlā – fokusu nevar noteikt; norādiet to", "Поперечные линии параллельны – фокус не определить; задайте его", "Cross lines are parallel in the image – focal cannot be determined; enter it"],
    ["cs_e_vp_not_orthogonal", "Nogriešanās punkti nav ortogonāli (f² < 0) – pārbaudiet šķērslīnijas", "Точки схода не ортогональны (f² < 0) – проверьте поперечные линии", "Vanishing points are not orthogonal (f² < 0) – check cross lines"],
    ["cs_e_focal_implausible", "Neticams fokusa attālums ({focal_px} px)", "Неправдоподобное фокусное расстояние ({focal_px} px)", "Implausible focal length ({focal_px} px)"],
    ["cs_e_scale_above_horizon", "Mēroga nogrieznis virs horizonta", "Отрезок масштаба выше горизонта", "Scale segment above the horizon"],
    ["cs_e_region_empty", "Kalibrētais apgabals tukšs", "Калиброванная область пуста", "Calibrated area is empty"],
    ["cs_e_bad_frame_size", "Nederīgs kadra izmērs", "Неверный размер кадра", "Invalid frame size"],
    ["cs_e_auto_few_tracks", "Par maz taisnu trajektoriju ({n}, vajag {need}) – pagaidiet satiksmi", "Мало прямых траекторий ({n}, нужно {need}) – подождите трафик", "Too few straight trajectories ({n}, need {need}) – wait for traffic"],
    ["cs_e_auto_no_vp", "Neizdevās noteikt satiksmes nogriešanās punktu", "Не удалось определить точку схода трафика", "Could not determine the traffic vanishing point"],
    ["cs_e_auto_no_scale", "Nav mēroga: numura zīmes {plates}, auto {cars}", "Нет масштаба: номера {plates}, авто {cars}", "No scale: plates {plates}, cars {cars}"],
    ["cs_e_auto_no_traj_log", "Kamerai nav trajektoriju žurnāla (vajag CameraWorker integrāciju)", "У камеры нет журнала траекторий (нужна интеграция CameraWorker)", "Camera has no trajectory log (CameraWorker integration needed)"],
    ["cs_e_camera_not_running", "Kamera nedarbojas", "Камера не работает", "Camera not running"],
    ["cs_e_no_frame", "Nav kadra", "Нет кадра", "No frame"],
    ["cs_e_busy", "Serveris aizņemts – mēģiniet vēlreiz", "Сервер занят – попробуйте снова", "Server busy – try again"],
    ["cs_e_rating_red_ack_required", "Kvalitāte nepietiekama (jāpārkalibrē) – apstipriniet, ja tiešām saglabāt", "Качество недостаточное (нужна перекалибровка) – подтвердите, если сохранять", "Quality is insufficient (recalibrate) – acknowledge to save anyway"],
    ["cs_e_not_calibrated", "Kamera nav kalibrēta", "Камера не откалибрована", "Camera is not calibrated"],
    ["cs_e_history_tampered", "Vēstures ieraksts v{version} bojāts – atgriešana aizliegta", "Запись истории v{version} повреждена – откат запрещён", "History record v{version} is corrupted – rollback refused"],
    ["cs_e_version_conflict", "Versiju konflikts – mēģiniet vēlreiz", "Конфликт версий – попробуйте снова", "Version conflict – try again"],
    ["cs_e_bad_schedule", "Nederīgs grafiks „{value}” – formāts: [weekdays ]HH:MM-HH:MM[,HH:MM-HH:MM]", "Неверный график «{value}» – формат: [weekdays ]HH:MM-HH:MM[,HH:MM-HH:MM]", "Invalid schedule “{value}” – format: [weekdays ]HH:MM-HH:MM[,HH:MM-HH:MM]"],
    ["cs_e_too_large", "Pieprasījums par lielu", "Запрос слишком большой", "Request too large"],
    // brīdinājumi
    ["cs_w_zone_beyond_horizon", "Mērīšanas zona sniedzas pāri horizontam", "Зона измерения заходит за горизонт", "Measurement zone extends beyond the horizon"],
    ["cs_w_zone_extrapolation", "{pct}% zonas ir ārpus kalibrētā apgabala (ekstrapolācija)", "{pct}% зоны вне калиброванной области (экстраполяция)", "{pct}% of the zone lies outside the calibrated area (extrapolation)"],
    ["cs_w_zone_too_short", "Zona par īsu ({length_m} m) – vajag ≥8 m", "Зона слишком короткая ({length_m} м) – нужно ≥8 м", "Zone too short ({length_m} m) – need ≥8 m"],
    ["cs_w_low_resolution_far", "Zemā izšķirtspēja tālajā galā: {mpp} m/px", "Низкое разрешение в дальнем конце: {mpp} м/px", "Low resolution at the far end: {mpp} m/px"],
    ["cs_w_systematic_uncertainty", "Kalibrācijas sistemātiskā U95 = {u95_pct} %", "Систематическая U95 калибровки = {u95_pct} %", "Calibration systematic U95 = {u95_pct} %"],
    ["cs_w_mc_unstable", "Monte Karlo novērtējums nestabils ({n} paraugi)", "Оценка Монте-Карло нестабильна ({n} выборок)", "Monte Carlo estimate unstable ({n} samples)"],
    ["cs_w_too_few_samples", "Par maz kadru zonā ({samples})", "Слишком мало кадров в зоне ({samples})", "Too few frames in the zone ({samples})"],
    ["cs_w_random_uncertainty", "Gadījuma σ {pct} % pie {kmh} km/h", "Случайная σ {pct} % при {kmh} км/ч", "Random σ {pct} % at {kmh} km/h"],
    ["cs_w_loo_error", "LOO relatīvā kļūda {pct} %", "Относительная ошибка LOO {pct} %", "LOO relative error {pct} %"],
    ["cs_w_zone_invalid", "Zona nederīga braukšanas virzienā", "Зона недействительна по направлению движения", "Zone invalid along the travel direction"],
    ["cs_w_no_zone", "Nav mērīšanas zonas", "Нет зоны измерения", "No measurement zone"],
    ["cs_w_check_beyond_horizon", "Kontrole {i} virs horizonta", "Контроль {i} выше горизонта", "Check {i} above the horizon"],
    ["cs_w_check_failed", "Kontrole {i}: kļūda {pct} %", "Контроль {i}: ошибка {pct} %", "Check {i}: error {pct} %"],
    ["cs_w_no_checks", "Nav neatkarīgu kontroles attālumu", "Нет независимых контрольных расстояний", "No independent check distances"],
    ["cs_w_no_redundancy", "Nav liekuma (minimālie dati) – kļūdas nav atklājamas", "Нет избыточности (минимум данных) – ошибки не выявить", "No redundancy (minimal data) – errors cannot be detected"],
    ["cs_w_outliers_excluded", "Izlēcēji izslēgti: punkti {points}", "Исключены выбросы: точки {points}", "Outliers excluded: points {points}"],
    ["cs_w_points_nearly_collinear", "Punkti gandrīz uz vienas taisnes ({value})", "Точки почти на одной прямой ({value})", "Points nearly collinear ({value})"],
    ["cs_w_low_resolution", "Zema kadra izšķirtspēja ({height} px)", "Низкое разрешение кадра ({height} px)", "Low frame resolution ({height} px)"],
    ["cs_w_pinhole_inconsistent", "Punkti neatbilst pinhole modelim ({pct} %) – pārbaudiet koordinātes vai objektīva kropļojumus", "Точки не соответствуют модели pinhole ({pct} %) – проверьте координаты или дисторсию", "Points inconsistent with a pinhole model ({pct} %) – check coordinates or lens distortion"],
    ["cs_w_focal_ill_conditioned", "Fokusa attālums slikti noteikts (±{pct} %)", "Фокусное расстояние определено плохо (±{pct} %)", "Focal length poorly determined (±{pct} %)"],
    ["cs_w_auto_unverified", "Automātisks ieteikums – nav pārbaudīts", "Автоматическое предложение – не проверено", "Automatic suggestion – not verified"],
    ["cs_w_auto_speed_implausible", "Mediānais ātrums {median_kmh} km/h neatbilst zīmei {posted}", "Медианная скорость {median_kmh} км/ч не соответствует знаку {posted}", "Median speed {median_kmh} km/h does not fit the sign {posted}"],
    ["cs_w_auto_tracks", "Izmantotas {used} no {total} trajektorijām", "Использовано {used} из {total} траекторий", "Used {used} of {total} trajectories"],
    ["cs_w_auto_scale_plates", "Mērogs no {n} numura zīmēm (0,520 m)", "Масштаб по {n} номерам (0,520 м)", "Scale from {n} plates (0.520 m)"],
    ["cs_w_auto_scale_car_width", "Mērogs no {n} auto platumiem (~1,8 m, vāji)", "Масштаб по {n} ширинам авто (~1,8 м, слабо)", "Scale from {n} car widths (~1.8 m, weak)"],
    ["cs_w_auto_focal_assumed", "Fokuss pieņemts (HFOV {hfov_deg}°)", "Фокус принят (HFOV {hfov_deg}°)", "Focal assumed (HFOV {hfov_deg}°)"],
    ["cs_w_auto_focal_disagree", "VP fokusa novērtējumi nesaskan ({f2} / {f3} px)", "Оценки фокуса по VP расходятся ({f2} / {f3} px)", "Focal estimates from VPs disagree ({f2} / {f3} px)"],
    ["cs_w_auto_confidence_medium", "Vidēja ticamība (U95 {u95_pct} %)", "Средняя достоверность (U95 {u95_pct} %)", "Medium confidence (U95 {u95_pct} %)"],
    ["cs_w_auto_confidence_low", "Zema ticamība (U95 {u95_pct} %)", "Низкая достоверность (U95 {u95_pct} %)", "Low confidence (U95 {u95_pct} %)"],
    // sagataves
    ["cs_p_motorway", "Automaģistrāle 3,75 m", "Автомагистраль 3,75 м", "Motorway 3.75 m"],
    ["cs_p_state_main", "Valsts galvenais 3,75 m", "Гос. главная 3,75 м", "State main road 3.75 m"],
    ["cs_p_regional", "Reģionālais 3,50 m", "Региональная 3,50 м", "Regional road 3.50 m"],
    ["cs_p_local", "Vietējais 3,00 m", "Местная 3,00 м", "Local road 3.00 m"],
    ["cs_p_urban_main", "Pilsētas maģistrāle 3,50 m", "Городская магистраль 3,50 м", "Urban arterial 3.50 m"],
    ["cs_p_urban", "Pilsētas iela 3,25 m", "Городская улица 3,25 м", "Urban street 3.25 m"],
    ["cs_p_urban_narrow", "Šaura iela 3,00 m", "Узкая улица 3,00 м", "Narrow street 3.00 m"],
    ["cs_p_bus_lane", "Autobusu josla 3,50 m", "Автобусная полоса 3,50 м", "Bus lane 3.50 m"],
    ["cs_p_m922_rural", "922 (1:3) ārpus apdz.", "922 (1:3) вне н.п.", "922 (1:3) rural"],
    ["cs_p_m922_short", "922 (1:3) īsā", "922 (1:3) короткая", "922 (1:3) short"],
    ["cs_p_m923", "923 (3:1) brīdinājuma", "923 (3:1) предупреждающая", "923 (3:1) warning"],
    ["cs_p_m924", "924 (2:1)", "924 (2:1)", "924 (2:1)"],
    ["cs_p_m925", "925 (1:1)", "925 (1:1)", "925 (1:1)"],
    ["cs_p_dash", "svītra", "штрих", "dash"],
    ["cs_p_gap", "atstarpe", "разрыв", "gap"],
    ["cs_p_period", "svītra+atstarpe", "штрих+разрыв", "dash+gap"],
    ["cs_p_eu_plate", "ES numura zīmes platums", "Ширина номера ЕС", "EU plate width"],
    ["cs_p_guide_posts", "Signālstabiņi (ik 100 m)", "Сигнальные столбики (каждые 100 м)", "Guide posts (every 100 m)"],
    ["cs_p_km_posts", "Kilometru stabi", "Километровые столбы", "Kilometre posts"],
    ["cs_p_car_width", "Vieglā auto platums (vāji)", "Ширина легкового авто (слабо)", "Car width (weak)"],
  ];
  const ADD = { lv: {}, ru: {}, en: {} };
  TX.forEach(([k, lv, ru, en]) => { ADD.lv[k] = lv; ADD.ru[k] = ru || lv; ADD.en[k] = en || lv; });
  if (window.I18N) {
    Object.assign(I18N.lv, ADD.lv);
    Object.assign(I18N.ru = I18N.ru || {}, ADD.ru);
    Object.assign(I18N.en = I18N.en || {}, ADD.en);
  }

  // ================================================================== palīgi
  const lang = () => { try { return LANG; } catch { return "lv"; } };   // eslint-disable-line no-undef
  const T = (k, p) => {
    const d = window.I18N || {};
    let s = (d[lang()] && d[lang()][k]) || (d.lv && d.lv[k]) || k;
    if (p) s = s.replace(/\{([\w+]+)\}/g, (_, x) => (p[x] === undefined || p[x] === null ? "" : String(p[x])));
    return s;
  };
  const E = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const enc = encodeURIComponent;
  const fx = (v, d = 2) => (v === null || v === undefined || !isFinite(v) ? "—" : (+v).toFixed(d));
  const num = (v) => { if (v === "" || v === null || v === undefined) return null; const x = +String(v).replace(",", "."); return isFinite(x) ? x : null; };
  const clone = (o) => (o === undefined ? undefined : JSON.parse(JSON.stringify(o)));
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const toast = (m) => { if (window.RADAR && window.RADAR.toast) window.RADAR.toast(m); };
  const codeText = (pref, c, p) => { const k = pref + c; const s = T(k, p || {}); return s === k ? c : s; };
  const errText = (e) => (e && e.code ? codeText("cs_e_", e.code, e.params) : (e && e.message) || String(e));
  // krāsa ar caurspīdīgumu no žetona (#hex vai rgb/rgba virkne)
  const alpha = (col, a) => {
    const s0 = String(col || "").trim();
    let m = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(s0);
    if (m) {
      let h = m[1];
      if (h.length === 3) h = h.split("").map((x) => x + x).join("");
      const n = parseInt(h, 16);
      return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
    }
    m = /^rgba?\(([^)]+)\)$/i.exec(s0);
    if (m) return `rgba(${m[1].split(/[\s,/]+/).filter(Boolean).slice(0, 3).join(",")},${a})`;
    return s0;
  };
  const ico = (name, cls) => `<svg class="i ${cls || ""}" aria-hidden="true"><use href="/static/icons.svg#i-${name}"/></svg>`;
  const shp = (kind, tone, o) => (window.RADAR && window.RADAR.shape ? window.RADAR.shape(kind, tone, o || {}) : "");
  // kalibrācijas kvalitāte: forma + tonis + teksts (nekad tikai krāsa)
  const ratingChip = (r) => {
    const m = { green: ["ok", "circ-check", { filled: false }], amber: ["caut", "dia"], red: ["high", "tri"] }[r];
    if (!m) return `<span class="chip chip--off cs-rating">${E(r ? T("cs_r_" + r) : "—")}</span>`;
    return `<span class="chip chip--${m[0]} cs-rating">${shp(m[1], m[0], m[2])}${E(T("cs_r_" + r))}</span>`;
  };
  const CID_RE = /^[A-Za-z0-9_-]{1,64}$/;
  const RULES = ["speeding", "red_light", "bus_lane", "wrong_way", "safe_distance", "no_stopping", "stopped_vehicle",
    "pedestrian_on_road", "registry_checks"];
  const ZTYPES = ["urban", "residential_zone", "rural_paved", "rural_gravel"];
  const METHODS = ["points", "lanes", "vanishing", "auto"];
  const TOOLS = {
    points: ["select", "point", "check", "zone", "ruler"],
    lanes: ["select", "line", "ref", "check", "zone", "ruler"],
    vanishing: ["select", "road", "cross", "scale", "check", "zone", "ruler"],
    auto: ["select", "check", "zone", "ruler"],
    scene: ["select", "lane", "loopA", "loopB", "stop", "tl", "nostop", "approach", "zone"],
  };
  const TOOL_ICON = {
    select: '<path d="M5 3l10.5 6.2-4.6 1.3-2.2 4.4z" fill="currentColor" stroke="none"/>',
    point: '<circle cx="10" cy="10" r="3.2"/><path d="M10 2v4M10 14v4M2 10h4M14 10h4"/>',
    check: '<path d="M3 15L15 4"/><circle cx="3.5" cy="14.5" r="1.6" fill="currentColor"/><circle cx="14.5" cy="4.5" r="1.6" fill="currentColor"/><path d="M11 15.5l2 2 4-4.5"/>',
    zone: '<path d="M4 6.5L10 3l6.5 3.5-1.5 10H5.5z"/>',
    ruler: '<rect x="2" y="7" width="16" height="6" rx="1"/><path d="M5 7v3M8 7v2M11 7v3M14 7v2"/>',
    line: '<path d="M6 18L10 2"/><circle cx="6" cy="18" r="1.4" fill="currentColor"/><circle cx="10" cy="2" r="1.4" fill="currentColor"/><path d="M14 18l-2-8" stroke-dasharray="2 2"/>',
    ref: '<path d="M4 16L14 4" stroke-dasharray="3 2.5"/><path d="M2.5 14.5l3 3M12.5 2.5l3 3"/>',
    road: '<path d="M3 18L9 3M17 18L11 3"/>',
    cross: '<path d="M2 15h16M4 9h12M6 4.5h8"/>',
    scale: '<path d="M3 10h14M3 6v8M17 6v8M6 8l-2 2 2 2M14 8l2 2-2 2"/>',
    lane: '<path d="M7 3h6l4 14H3z"/>',
    loopA: '<rect x="2" y="6" width="16" height="8" rx="1"/><path d="M7.5 12.5L10 7.5l2.5 5M8.3 11h3.4"/>',
    loopB: '<rect x="2" y="6" width="16" height="8" rx="1"/><path d="M8.5 7.5v5h2.2a1.25 1.25 0 000-2.5H8.5h1.9a1.25 1.25 0 000-2.5z"/>',
    stop: '<path d="M2 12h16" stroke-width="3"/><path d="M5 4v5M10 4v5M15 4v5" stroke-dasharray="2 1.5"/>',
    tl: '<rect x="6.5" y="2" width="7" height="16" rx="1.5"/><circle cx="10" cy="6" r="1.4" fill="currentColor"/><circle cx="10" cy="10" r="1.4"/><circle cx="10" cy="14" r="1.4"/>',
    nostop: '<circle cx="10" cy="10" r="7.5"/><path d="M4.7 4.7l10.6 10.6M15.3 4.7L4.7 15.3"/>',
    approach: '<path d="M10 18V4M5 9l5-5 5 5"/>',
  };
  const NCLICK = { check: 2, ref: 2, scale: 2, ruler: 2, loopA: 2, loopB: 2, stop: 2, tl: 2 };
  const POLY = { line: 2, road: 2, cross: 2, zone: 3, nostop: 3, lane: 3 };
  let PRESETS = null;

  async function call(path, opts = {}) {
    const r = await fetch(path, { credentials: "same-origin", headers: { "Content-Type": "application/json" }, ...opts });
    let body = null;
    if ((r.headers.get("content-type") || "").includes("json")) { try { body = await r.json(); } catch { body = null; } }
    if (!r.ok) {
      const d = body && body.detail;
      const err = new Error(typeof d === "string" ? d : (d && d.code) || r.statusText);
      err.status = r.status;
      if (d && typeof d === "object" && !Array.isArray(d)) { err.code = d.code; err.params = d.params; }
      else if (Array.isArray(d) || r.status === 422) err.code = "bad_input";
      throw err;
    }
    return body;
  }

  // ================================================================== stāvoklis
  let root = null, S = null;
  const fresh = () => ({
    cid: null, isNew: false, st: null, W: 1920, H: 1080, mode: "calib", method: "points", stab: "zones",
    inp: {
      points: [],
      lanes: { lines: [], widths: [], refs: [], roll: "auto", width_sigma_m: 0.03, width_preset: "" },
      vanishing: { road_lines: [], cross_lines: [], scale: null, height_m: "", focal_px: "", scale_mode: "distance" },
    },
    checks: [], zone: null, scene: {}, tl: null, speedRef: null,
    tool: "select", draft: null, sel: null, drag: null, pan: null, space: false, mouse: null,
    view: { s: 1, ox: 0, oy: 0 }, userView: false, bg: "live", stillUrl: null, stillCanvas: null, liveTry: 0,
    res: null, auto: null, busy: 0, seq: 0, ab: null, timer: null, raf: 0,
    undo: [], redo: [], pre: null, dirty: false, sceneDirty: false, comment: "", ack: false,
    grid: 5, showRes: true, resK: 20, loupe: true, snap: false, showScene: true, help: false,
    ruler: null, passes: [], ws: null, verifs: [], vdev: "", vcom: "", hist: null, histSel: null, histOpen: false,
    handles: [], loopCalc: null, cols: {},
  });

  // ================================================================== atvēršana / aizvēršana
  async function open(cid) {
    if (root) close(true);
    S = fresh();
    S.cid = cid || null;
    S.isNew = !cid;
    build();
    if (!PRESETS) call("/api/calib/presets").then((p) => { PRESETS = p.presets; if (S) renderPanel(); }).catch(() => {});
    if (S.isNew) {
      S.mode = "scene"; S.stab = "settings"; S.scene = defaultScene();
      renderAll();
      return;
    }
    renderAll();
    try { await loadState(); } catch (e) { toast(errText(e)); }
    if (!S) return;
    startLive();
    startWS();
    loadVerifs();
    renderAll();
    schedule(50);
  }

  function close(force) {
    if (!root) return;
    if (!force && (S.dirty || S.sceneDirty)) {
      const D = window.Dialogs;
      if (D && D.confirmDialog) {
        if (S.confirming) return;
        S.confirming = true;
        D.confirmDialog({ title: T("cs_unsaved_t"), body: T("cs_unsaved"), confirmLabel: T("cs_discard"), cancelLabel: T("cs_keep") })
          .then((ok) => { if (!S) return; S.confirming = false; if (ok) close(true); else { const st = q("#csStage"); if (st) st.focus(); } });
        return;
      }
      if (!window.confirm(T("cs_unsaved"))) return;
    }
    try { if (S.ws) S.ws.close(); } catch { /* ignore */ }
    if (S.ab) S.ab.abort();
    clearTimeout(S.timer);
    cancelAnimationFrame(S.raf);
    qa(".cs-img").forEach((im) => { im.src = ""; });
    if (S.stillUrl) URL.revokeObjectURL(S.stillUrl);
    if (S.ro) S.ro.disconnect();
    document.removeEventListener("keydown", onKey, true);
    document.removeEventListener("keyup", onKeyUp, true);
    root.remove();
    root = null;
    document.body.style.overflow = S.bodyOverflow || "";
    const back = S.returnFocus;
    S = null;
    if (back && back.focus) back.focus();
  }

  function defaultScene() {
    return {
      name: "", source: "rtsp://", enabled: true, loop: true, realtime: true,
      location: { lat: 56.9496, lon: 24.1052, road: "", km: null, direction: "" },
      zone: { type: "urban", posted: 50 },
      rules: { speeding: true, wrong_way: true, stopped_vehicle: true, registry_checks: true },
      lanes: [], no_stopping_zones: [],
    };
  }

  async function loadState() {
    const st = await call(`/api/calib/${enc(S.cid)}/state`);
    if (!S) return;
    S.st = st;
    [S.W, S.H] = st.frame_size;
    S.scene = clone(st.scene || {});
    S.scene.lanes = S.scene.lanes || [];
    S.scene.no_stopping_zones = S.scene.no_stopping_zones || [];
    S.scene.rules = S.scene.rules || {};
    S.scene.location = S.scene.location || {};
    S.scene.zone = S.scene.zone || { type: "urban" };
    S.zone = S.scene.measurement_zone ? clone(S.scene.measurement_zone) : null;
    S.tl = roiToCorners(S.scene.traffic_light_roi);
    S.speedRef = st.speed_kmh;
    const cal = st.calibration || {};
    if (cal.version && cal.inputs && METHODS.includes(cal.method)) {
      S.method = cal.method;
      loadInputs(cal.method, cal.inputs);
      S.checks = clone(cal.checks || []);
    } else if (st.legacy_inputs) {
      S.method = "points";
      S.inp.points = clone(st.legacy_inputs.points);
    }
    S.undo = []; S.redo = []; S.dirty = false; S.sceneDirty = false;
    fit();
  }

  function loadInputs(method, inp) {
    inp = clone(inp || {});
    if (method === "points") S.inp.points = (inp.points || []).map((p) => ({ ...p, world: p.world || [null, null] }));
    if (method === "lanes") S.inp.lanes = { ...fresh().inp.lanes, ...inp, lines: inp.lines || [], widths: inp.widths || [], refs: inp.refs || [] };
    if (method === "vanishing") {
      const h = inp.height_m;
      S.inp.vanishing = { ...fresh().inp.vanishing, road_lines: inp.road_lines || [], cross_lines: inp.cross_lines || [],
        scale: inp.scale || null, height_m: h && typeof h === "object" ? h.value : (h ?? ""),
        focal_px: inp.focal_px ?? "", scale_mode: inp.scale ? "distance" : (h ? "height" : "distance") };
    }
  }

  const roiToCorners = (r) => (r && r.length === 4 ? [[r[0], r[1]], [r[0] + r[2], r[1] + r[3]]] : null);
  const cornersToRoi = (c) => (c && c.length === 2 ? [Math.min(c[0][0], c[1][0]), Math.min(c[0][1], c[1][1]),
    Math.abs(c[1][0] - c[0][0]), Math.abs(c[1][1] - c[0][1])] : null);

  // ================================================================== DOM
  const q = (s, el) => (el || root).querySelector(s);
  const qa = (s, el) => [...(el || root).querySelectorAll(s)];

  function build() {
    S.returnFocus = document.activeElement;
    S.bodyOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    root = document.createElement("div");
    root.className = "cs-root";
    root.setAttribute("role", "dialog");
    root.setAttribute("aria-modal", "true");
    root.setAttribute("aria-label", T("cs_title"));
    root.innerHTML = `
      <div class="cs-top" id="csTop"></div>
      <div class="cs-main">
        <div class="cs-rail" id="csRail" role="toolbar" aria-orientation="vertical" aria-label="${E(T("cs_tools"))}"></div>
        <div class="cs-stage" id="csStage" tabindex="0" aria-label="${E(T("cs_stage"))}">
          <img class="cs-img" id="csLive" alt="" draggable="false">
          <img class="cs-img" id="csStill" alt="" draggable="false" hidden>
          <canvas class="cs-ov" id="csOv"></canvas>
          <canvas class="cs-loupe" id="csLoupe" width="176" height="176" hidden></canvas>
          <div class="cs-empty" id="csEmpty" hidden>${E(T("cs_no_frame"))}</div>
          <div class="cs-hint" id="csHint" hidden></div>
          <div class="cs-busy" id="csBusy" hidden>${E(T("cs_computing"))}</div>
          <div class="cs-hud" id="csHud"></div>
        </div>
        <aside class="cs-panel" id="csPanel" aria-label="${E(T("cs_panel"))}"></aside>
        <div class="cs-drawer" id="csDrawer" aria-hidden="true"></div>
        <div class="cs-help" id="csHelp" hidden></div>
      </div>`;
    document.body.appendChild(root);
    const cols = getComputedStyle(root);
    ["pt", "pt-sel", "road", "cross", "ref", "check", "zone", "sugg", "grid", "grid-major", "hor", "res", "region", "traj",
      "lane", "bus", "nostop", "dir", "loop", "stop", "tl", "ruler", "label-bg", "label", "shadow", "stage"]
      .forEach((k) => { S.cols[k] = cols.getPropertyValue("--cs-" + k).trim() || "#fff"; });
    S.cv = q("#csOv");
    S.ctx = S.cv.getContext("2d");
    const stage = q("#csStage");
    S.ro = new ResizeObserver(() => { sizeCanvas(); if (!S.userView) fit(); else applyView(); });
    S.ro.observe(stage);
    stage.addEventListener("pointerdown", onDown);
    stage.addEventListener("pointermove", onMove);
    stage.addEventListener("pointerup", onUp);
    stage.addEventListener("pointercancel", onUp);
    stage.addEventListener("pointerleave", () => { if (S && !S.drag && !S.pan) { S.mouse = null; draw(); } });
    stage.addEventListener("dblclick", (e) => { e.preventDefault(); finishDraft(); });
    stage.addEventListener("wheel", onWheel, { passive: false });
    stage.addEventListener("contextmenu", (e) => e.preventDefault());
    const live = q("#csLive"), still = q("#csStill");
    live.addEventListener("load", () => { if (!S) return; q("#csEmpty").hidden = true; });
    live.addEventListener("error", () => { if (S && S.bg === "live") nextLive(); });
    still.addEventListener("load", () => { if (S) { q("#csEmpty").hidden = true; draw(); } });
    q("#csTop").addEventListener("click", onTopClick);
    q("#csTop").addEventListener("change", onTopChange);
    q("#csRail").addEventListener("click", onPanelClick);
    q("#csHelp").addEventListener("click", (e) => { if (e.target.closest("[data-help-close]")) toggleHelp(); });
    const panel = q("#csPanel"), drawer = q("#csDrawer");
    [panel, drawer].forEach((el) => {
      el.addEventListener("click", onPanelClick);
      el.addEventListener("input", onPanelInput);
      el.addEventListener("change", onPanelInput);
      el.addEventListener("focusin", (e) => { if (e.target.dataset && e.target.dataset.f) S.pre = snap(); });
    });
    document.addEventListener("keydown", onKey, true);
    document.addEventListener("keyup", onKeyUp, true);
    sizeCanvas();
    stage.focus();
  }

  function renderAll() { renderTop(); renderPanel(); applyView(); hint(); }

  function renderTop() {
    const calib = S.mode === "calib";
    const can = S.st && !S.isNew;
    const seg = (items, cur, attr, lbl) => `<div class="seg seg--sm cs-seg" role="group" aria-label="${E(lbl)}">${items.map(([k, l, dis]) =>
      `<button type="button" data-${attr}="${k}" class="${k === cur ? "on" : ""}" aria-pressed="${k === cur}" ${dis ? "disabled" : ""}>${E(l)}</button>`).join("")}</div>`;
    const tg = (k, on, l) => `<button type="button" class="btn btn--sm cs-tg" data-top="${k}" aria-pressed="${!!on}">${E(l)}</button>`;
    const ib = (k, icon, l, dis, cls) => `<button type="button" class="btn btn--sm btn--ghost btn--icon ${cls || ""}" data-top="${k}" title="${E(l)}" aria-label="${E(l)}" ${dis ? "disabled" : ""}>${ico(icon)}</button>`;
    const name = S.isNew ? T("cs_new_cam") : (S.scene.name || S.cid);
    const cal = S.st && S.st.calibration || {};
    q("#csTop").innerHTML = `
      <h2 title="${E(S.cid || "")}"><span class="cs-title">${E(T("cs_title"))}</span><span class="cs-cam">${E(name)}</span></h2>
      <div class="cs-bar">
        ${seg([["calib", T("cs_mode_calib"), !can], ["scene", T("cs_mode_scene")]], S.mode, "mode", T("cs_title"))}
        ${calib ? seg(METHODS.map((m) => [m, T("cs_m_" + m)]), S.method, "method", T("cs_mode_calib")) : ""}
        <span class="cs-sep" aria-hidden="true"></span>
        ${seg([["live", T("cs_bg_live"), !can], ["still", T("cs_bg_still"), !can], ["clean", T("cs_bg_clean"), !can]], S.bg, "bg", T("cs_stage"))}
        <span class="cs-sep" aria-hidden="true"></span>
        ${ib("zout", "zoom-out", T("cs_zoom_out"))}${ib("zin", "zoom-in", T("cs_zoom_in"))}
        <button type="button" class="btn btn--sm btn--ghost" data-top="fit" title="F">${E(T("cs_fit"))}</button>
        <button type="button" class="btn btn--sm btn--ghost" data-top="one" title="0">1:1</button>
        <span class="cs-sep" aria-hidden="true"></span>
        ${ib("undo", "undo", T("cs_undo"), !S.undo.length)}${ib("redo", "undo", T("cs_redo"), !S.redo.length, "cs-redo")}
        <span class="cs-sep" aria-hidden="true"></span>
        ${calib ? `<select class="cs-gridsel" data-top="grid" aria-label="${E(T("cs_grid"))}" title="G">
          ${[[0, T("cs_grid_off")], [1, "1 m"], [2, "2 m"], [5, "5 m"], [10, "10 m"], [20, "20 m"]].map(([v, l]) =>
            `<option value="${v}" ${S.grid === v ? "selected" : ""}>${E(T("cs_grid"))}: ${E(l)}</option>`).join("")}</select>
          ${tg("res", S.showRes, T("cs_residuals"))}` : ""}
        ${tg("loupe", S.loupe, T("cs_loupe"))}
        ${tg("snap", S.snap, T("cs_snap"))}
        ${calib ? tg("scene", S.showScene, T("cs_scene_ov")) : ""}
        <span class="cs-grow"></span>
        ${cal.version ? `<span class="cs-verid" title="SHA-256 ${E(cal.hash)}"><span class="num">v${E(cal.version)}</span><span class="hash">${E(String(cal.hash || "").slice(0, 10))}</span></span>` : ""}
        <button type="button" class="btn btn--sm" data-top="hist" ${can ? "" : "disabled"}>${E(T("cs_history"))}</button>
        <button type="button" class="btn btn--sm btn--ghost btn--icon" data-top="help" aria-pressed="${S.help}" title="${E(T("cs_help"))} (?)" aria-label="${E(T("cs_help"))}">${ico("keyboard")}</button>
      </div>
      <button type="button" class="btn btn--sm btn--ghost cs-close" data-top="close">${ico("x")}<span>${E(T("cs_close"))}</span></button>`;
  }

  // atjauno tikai mainīgās daļas (nosaukums, atsaukt/atkārtot) – pilna pārzīmēšana starp pogas nospiešanu un atlaišanu
  // (lauka "change" pie fokusa zaudēšanas) pazaudētu klikšķi
  function refreshTop() {
    const top = q("#csTop"), cam = top && q(".cs-cam", top);
    if (!cam) { renderTop(); return; }
    cam.textContent = S.isNew ? T("cs_new_cam") : (S.scene.name || S.cid);
    const u = q('[data-top="undo"]', top), r = q('[data-top="redo"]', top);
    if (u) u.disabled = !S.undo.length;
    if (r) r.disabled = !S.redo.length;
  }

  function onTopClick(e) {
    const b = e.target.closest("button");
    if (!b || b.disabled) return;
    if (b.dataset.mode) { setMode(b.dataset.mode); return; }
    if (b.dataset.method) { setMethod(b.dataset.method); return; }
    if (b.dataset.bg) { setBg(b.dataset.bg); return; }
    const a = b.dataset.top;
    const st = q("#csStage").getBoundingClientRect();
    if (a === "zin") zoomAt(1.4, st.width / 2, st.height / 2);
    else if (a === "zout") zoomAt(1 / 1.4, st.width / 2, st.height / 2);
    else if (a === "fit") fit();
    else if (a === "one") oneToOne();
    else if (a === "undo") undo();
    else if (a === "redo") redo();
    else if (a === "res") { S.showRes = !S.showRes; renderTop(); draw(); }
    else if (a === "loupe") { S.loupe = !S.loupe; renderTop(); draw(); }
    else if (a === "snap") { S.snap = !S.snap; renderTop(); }
    else if (a === "scene") { S.showScene = !S.showScene; renderTop(); draw(); }
    else if (a === "hist") toggleHistory();
    else if (a === "help") toggleHelp();
    else if (a === "close") close(false);
  }

  function onTopChange(e) {
    if (e.target.dataset.top === "grid") { S.grid = +e.target.value; schedule(10); }
  }

  function setMode(m) {
    if (m === S.mode) return;
    S.mode = m;
    S.tool = "select";
    S.draft = null;
    S.sel = null;
    renderAll();
    draw();
  }

  function setMethod(m) {
    if (m === S.method) return;
    S.method = m;
    S.tool = "select";
    S.draft = null;
    S.sel = null;
    S.res = null;
    renderAll();
    if (m !== "auto") schedule(30);
    draw();
  }

  function setTool(t) {
    S.tool = t;
    S.draft = null;
    renderTools();
    hint();
    draw();
    q("#csStage").focus();
  }

  function hint() {
    const el = q("#csHint");
    if (!el) return;
    let k = S.tool && S.tool !== "select" ? "cs_h_" + S.tool : null;
    if (S.draft && S.draft.stage === 1) k = "cs_h_lane_dir";
    if (S.tool === "select") k = null;
    el.hidden = !k;
    if (k) el.textContent = T(k);
  }

  function toggleHelp() {
    S.help = !S.help;
    const h = q("#csHelp");
    h.hidden = !S.help;
    const rows = T("cs_keys").split(" · ").map((x) => {
      const i = x.indexOf(" – ");
      return i > 0 ? `<tr><th scope="row"><kbd>${E(x.slice(0, i))}</kbd></th><td>${E(x.slice(i + 3))}</td></tr>` : `<tr><td colspan="2">${E(x)}</td></tr>`;
    }).join("");
    h.innerHTML = `<div class="cs-help__head"><h3>${E(T("cs_help"))}</h3>
        <button type="button" class="btn btn--sm btn--ghost btn--icon" data-help-close aria-label="${E(T("cs_close"))}">${ico("x")}</button></div>
      <table class="cs-keys"><tbody>${rows}</tbody></table>`;
    renderTop();
  }

  // ================================================================== fons: tiešraide / iesaldēts / tīrs
  function liveUrls() {
    const w = Math.min(S.W || 1920, 1920);
    return [`/api/calib/${enc(S.cid)}/live?width=${w}&fps=8`, `/api/cameras/${enc(S.cid)}/stream?raw=1`,
      `/api/cameras/${enc(S.cid)}/stream`];
  }
  function startLive() {
    if (!S.cid || S.isNew) return;
    S.liveTry = 0;
    const live = q("#csLive");
    live.hidden = false;
    live.src = liveUrls()[0];
    if (S.st && !S.st.running) q("#csEmpty").hidden = false;
  }
  function nextLive() {
    S.liveTry += 1;
    const u = liveUrls();
    if (S.liveTry < u.length) q("#csLive").src = u[S.liveTry];
    else q("#csEmpty").hidden = false;
  }

  async function setBg(kind) {
    if (!S.cid) return;
    const live = q("#csLive"), still = q("#csStill");
    if (kind === "live") {
      S.bg = "live";
      still.hidden = true;
      startLive();
      renderTop();
      draw();
      return;
    }
    busy(1);
    try {
      const r = await fetch(`/api/calib/${enc(S.cid)}/frame${kind === "clean" ? "?avg=12" : ""}`, { credentials: "same-origin" });
      if (!r.ok) { let d = null; try { d = (await r.json()).detail; } catch { /* ignore */ } throw Object.assign(new Error("frame"), d && d.code ? d : { code: "no_frame" }); }
      const fsz = (r.headers.get("x-frame-size") || "").split("x").map(Number);
      const blob = await r.blob();
      if (!S) return;
      if (fsz.length === 2 && fsz[0] > 0 && (fsz[0] !== S.W || fsz[1] !== S.H)) { S.W = fsz[0]; S.H = fsz[1]; S.userView = false; }
      if (S.stillUrl) URL.revokeObjectURL(S.stillUrl);
      S.stillUrl = URL.createObjectURL(blob);
      const bmp = await createImageBitmap(blob);
      const c = document.createElement("canvas");
      c.width = bmp.width; c.height = bmp.height;
      c.getContext("2d").drawImage(bmp, 0, 0);
      S.stillCanvas = c;
      still.src = S.stillUrl;
      still.hidden = false;
      live.hidden = true;
      live.src = "";
      S.bg = kind;
      if (!S.userView) fit(); else applyView();
    } catch (e) { toast(errText(e)); } finally { busy(-1); renderTop(); draw(); }
  }

  function busy(d) {
    if (!S) return;
    S.busy = Math.max(0, S.busy + d);
    const b = q("#csBusy");
    if (b) b.hidden = !S.busy;
  }

  // ================================================================== skats
  function sizeCanvas() {
    const st = q("#csStage"), dpr = window.devicePixelRatio || 1;
    S.sw = st.clientWidth; S.sh = st.clientHeight;
    S.cv.width = Math.max(1, Math.round(S.sw * dpr));
    S.cv.height = Math.max(1, Math.round(S.sh * dpr));
    draw();
  }
  function applyView() {
    const v = S.view;
    qa(".cs-img").forEach((im) => {
      im.style.width = `${S.W}px`;
      im.style.height = `${S.H}px`;
      im.style.transform = `translate(${v.ox}px, ${v.oy}px) scale(${v.s})`;
      im.classList.toggle("cs-pix", v.s * (window.devicePixelRatio || 1) >= 2);
    });
    draw();
  }
  function fit() {
    if (!S.sw || !S.sh) return;
    const s = Math.min(S.sw / S.W, S.sh / S.H);
    S.view = { s, ox: (S.sw - S.W * s) / 2, oy: (S.sh - S.H * s) / 2 };
    S.userView = false;
    applyView();
  }
  function zoomAt(f, sx, sy) {
    const v = S.view, min = Math.min(S.sw / S.W, S.sh / S.H) * 0.5;
    const ns = clamp(v.s * f, min, 40);
    v.ox = sx - (sx - v.ox) * ns / v.s;
    v.oy = sy - (sy - v.oy) * ns / v.s;
    v.s = ns;
    S.userView = true;
    applyView();
  }
  function oneToOne() { zoomAt(1 / (window.devicePixelRatio || 1) / S.view.s, S.sw / 2, S.sh / 2); }
  const toS = (p) => [p[0] * S.W * S.view.s + S.view.ox, p[1] * S.H * S.view.s + S.view.oy];
  const toN = (x, y) => [(x - S.view.ox) / S.view.s / S.W, (y - S.view.oy) / S.view.s / S.H];
  const rnd = (p) => [Math.round(p[0] * 1e7) / 1e7, Math.round(p[1] * 1e7) / 1e7];

  // ================================================================== vēsture (atsaukt/atkārtot)
  const snap = () => JSON.stringify({ inp: S.inp, checks: S.checks, zone: S.zone, scene: S.scene, tl: S.tl });
  function mut(scene) {
    S.undo.push(snap());
    if (S.undo.length > 150) S.undo.shift();
    S.redo = [];
    if (scene) S.sceneDirty = true; else S.dirty = true;
  }
  function restore(js) {
    const o = JSON.parse(js);
    S.inp = o.inp; S.checks = o.checks; S.zone = o.zone; S.scene = o.scene; S.tl = o.tl;
    S.sel = null; S.draft = null;
    renderPanel(); renderTop();
    schedule(); draw();
  }
  function undo() { if (!S.undo.length) return; S.redo.push(snap()); restore(S.undo.pop()); S.dirty = true; }
  function redo() { if (!S.redo.length) return; S.undo.push(snap()); restore(S.redo.pop()); S.dirty = true; }
  function changed(scene) {
    if (scene) S.sceneDirty = true; else S.dirty = true;
    refreshTop();
    if (!scene || S.mode === "calib") schedule();
    draw();
  }

  // ================================================================== aprēķins
  function inputsFor(m) {
    if (m === "points") return { points: S.inp.points };
    if (m === "lanes") return { ...S.inp.lanes };
    const v = S.inp.vanishing;
    return { road_lines: v.road_lines, cross_lines: v.cross_lines,
      scale: v.scale_mode === "distance" ? v.scale : null,
      height_m: v.scale_mode === "height" ? num(v.height_m) : null, focal_px: num(v.focal_px) };
  }
  function payload() {
    return { method: S.method, inputs: inputsFor(S.method), checks: S.checks.filter(okSeg), zone: S.zone,
      opts: { speed_kmh: num(S.speedRef) }, overlays: { grid_step: S.grid } };
  }
  const okSeg = (c) => c && c.a && c.b && num(c.dist_m) > 0;
  function readiness() {
    if (S.method === "points") {
      const n = S.inp.points.filter((p) => p.enabled !== false && p.img && p.world && num(p.world[0]) !== null && num(p.world[1]) !== null).length;
      return n < 4 ? { code: "need_4_points", params: { n } } : null;
    }
    if (S.method === "lanes") {
      const l = S.inp.lanes, n = l.lines.length;
      if (n < 2) return { code: "need_2_lines", params: { n } };
      if (l.widths.slice(0, n - 1).filter((w) => num(w) > 0).length < n - 1) return { code: "need_widths", params: { n: n - 1 } };
      if (!l.refs.some(okSeg)) return { code: "need_longitudinal_ref" };
      return null;
    }
    const v = S.inp.vanishing;
    if (v.road_lines.length < 2) return { code: "need_2_road_lines", params: { n: v.road_lines.length } };
    if (v.cross_lines.length < 2 && !num(v.focal_px)) return { code: "need_cross_lines", params: { n: v.cross_lines.length } };
    if (v.scale_mode === "distance" ? !okSeg(v.scale) : !(num(v.height_m) > 0)) return { code: "need_scale" };
    return null;
  }
  function schedule(ms = 380) {
    if (!S) return;
    clearTimeout(S.timer);
    S.timer = setTimeout(solve, ms);
  }
  async function solve() {
    if (!S || !S.cid || S.isNew || S.method === "auto") return;
    const need = readiness();
    if (need) { S.res = { ok: false, local: true, error: need }; afterSolve(); return; }
    const seq = ++S.seq;
    if (S.ab) S.ab.abort();
    S.ab = new AbortController();
    busy(1);
    try {
      const r = await call(`/api/calib/${enc(S.cid)}/solve`, { method: "POST", body: JSON.stringify(payload()), signal: S.ab.signal });
      if (S && seq === S.seq) { S.res = r; afterSolve(); }
    } catch (e) {
      if (e.name !== "AbortError" && S && seq === S.seq) { S.res = { ok: false, error: { code: e.code || "net", params: e.params } }; afterSolve(); }
    } finally { busy(-1); }
  }
  function curRes() { return S.method === "auto" ? S.auto : S.res; }
  function afterSolve() {
    if (!S) return;
    renderQuality();
    updateCells();
    renderZone();
    renderSave();
    if (S.ruler) measureRuler();
    draw();
  }

  async function measureRuler() {
    const r = curRes();
    if (!S.ruler) return;
    const body = { a: S.ruler.a, b: S.ruler.b, frame_size: [S.W, S.H] };
    if (r && r.ok) { body.homography = r.homography; body.h_cov = r.quality && r.quality.h_cov; }
    try { S.ruler.res = await call(`/api/calib/${enc(S.cid)}/measure`, { method: "POST", body: JSON.stringify(body) }); }
    catch (e) { S.ruler.res = { valid: false, reason: errText(e) }; }
    renderTools();
    draw();
  }

  // ================================================================== panelis
  function renderPanel() {
    const p = q("#csPanel");
    if (!p) return;
    if (S.mode === "calib") {
      p.innerHTML = `${banner()}
        <section class="cs-sec" id="csTools"></section>
        <section class="cs-sec" id="csInputs"></section>
        <section class="cs-sec" id="csChecks"></section>
        <section class="cs-sec" id="csZone"></section>
        <section class="cs-sec" id="csQuality" aria-live="polite"></section>
        <section class="cs-sec" id="csVerify"></section>
        <section class="cs-sec cs-save" id="csSave"></section>`;
      renderTools(); renderInputs(); renderChecks(); renderZone(); renderQuality(); renderVerify(); renderSave();
    } else {
      p.innerHTML = `${banner()}
        <section class="cs-sec"><div class="seg cs-stab" role="group" aria-label="${E(T("cs_mode_scene"))}">
          ${[["zones", T("cs_scene_zones")], ["settings", T("cs_scene_settings")]].map(([k, l]) =>
            `<button type="button" class="${S.stab === k ? "on" : ""}" aria-pressed="${S.stab === k}" data-act="stab" data-k="${k}">${E(l)}</button>`).join("")}</div></section>
        ${S.stab === "zones" ? `<section class="cs-sec" id="csTools"></section><section class="cs-sec" id="csScene"></section>`
          : `<section class="cs-sec" id="csSettings"></section>`}
        <section class="cs-sec" id="csSceneSave"></section>`;
      if (S.stab === "zones") { renderTools(); renderScene(); } else renderSettings();
      renderSceneSave();
    }
  }
  const sec = (id, html) => { const el = q("#" + id); if (el) el.innerHTML = html; };

  function banner() {
    const st = S.st;
    if (!st) return "";
    const out = [];
    const cal = st.calibration || {};
    if (!cal.version && st.legacy_inputs) out.push(`<div class="cs-banner notice notice--info">${shp("circ", "info", { filled: false })}<span>${E(T("cs_legacy"))}</span></div>`);
    if (st.chain && !st.chain.ok) {
      const p = st.chain.problems.map((x) => codeText("cs_c_", x.code) + (x.version ? ` (v${x.version})` : "")).join("; ");
      out.push(`<div class="cs-banner notice notice--crit" role="alert">${shp("oct", "crit")}<span>${E(T("cs_chain_bad", { p }))}</span></div>`);
    }
    if (!st.running) out.push(`<div class="cs-banner notice notice--caut">${shp("dia", "caut")}<span>${E(T("cs_e_camera_not_running"))}</span></div>`);
    return out.join("");
  }

  function renderTools() {
    const tools = TOOLS[S.mode === "scene" ? "scene" : S.method];
    const rail = q("#csRail");
    if (rail) {
      rail.innerHTML = tools.map((t, i) => {
        const key = i ? String(i) : "V";
        const l = T("cs_t_" + t).replace(/^\+\s*/, "");
        return `<button type="button" class="cs-tool" data-act="tool" data-tool="${t}" aria-pressed="${S.tool === t}" aria-label="${E(l)}"
          aria-keyshortcuts="${key}" title="${E(l)} (${key})"><svg class="cs-ti" viewBox="0 0 20 20" aria-hidden="true">${TOOL_ICON[t] || ""}</svg><span class="cs-key" aria-hidden="true">${key}</span></button>`;
      }).join("");
    }
    let rl = "";
    if (S.ruler && S.mode === "calib") {
      const r = S.ruler.res;
      rl = `<div class="cs-item"><span class="cs-grow">${E(T("cs_ruler"))}: ${r ? (r.valid ? `<strong class="num">${fx(r.distance_m, 3)} ± ${fx(r.sigma_m, 3)} m</strong>` : E(r.reason || "—")) : "…"}</span>
        <button type="button" class="btn btn--sm" data-act="ruler-clear">${E(T("cs_delete"))}</button></div>`;
    }
    sec("csTools", rl);
    const ts = q("#csTools");
    if (ts) ts.hidden = !rl;
  }

  // ---------------------------------------------------------------- sagataves
  function presetOptions(kind, cur) {
    const P = PRESETS;
    if (!P) return "";
    const v = (x) => `${fx(x, 2)} m`;
    const ver = (o) => (o.verify ? ` – ${T("cs_verify_site")}` : "");
    let o = `<option value="">${E(T("cs_custom"))}</option>`;
    if (kind === "width") {
      o += P.lane_widths.map((w) => `<option value="w:${w.id}" ${cur === "w:" + w.id ? "selected" : ""}>${E(T("cs_p_" + w.id))}${E(ver(w))}</option>`).join("");
    } else {
      o += P.dash_patterns.map((d) => [["dash", d.dash_m], ["gap", d.gap_m], ["period", d.dash_m + d.gap_m]].map(([k, x]) =>
        `<option value="d:${d.id}:${k}" ${cur === `d:${d.id}:${k}` ? "selected" : ""}>${E(T("cs_p_" + d.id))} – ${E(T("cs_p_" + k))} ${v(x)}${E(ver(d))}</option>`).join("")).join("");
      o += P.objects.map((b) => `<option value="o:${b.id}" ${cur === "o:" + b.id ? "selected" : ""}>${E(T("cs_p_" + b.id))} ${v(b.width_m || b.spacing_m)}${E(ver(b))}</option>`).join("");
    }
    return o;
  }
  function presetValue(id) {
    const P = PRESETS;
    if (!P || !id) return null;
    const [k, a, b] = id.split(":");
    if (k === "w") { const w = P.lane_widths.find((x) => x.id === a); return w ? { value: w.value_m, sigma: w.tol_m / 2 } : null; }
    if (k === "d") {
      const d = P.dash_patterns.find((x) => x.id === a);
      if (!d) return null;
      const val = b === "dash" ? d.dash_m : b === "gap" ? d.gap_m : d.dash_m + d.gap_m;
      return { value: val, sigma: null };
    }
    if (k === "o") { const o = P.objects.find((x) => x.id === a); return o ? { value: o.width_m || o.spacing_m, sigma: o.tol_m } : null; }
    return null;
  }

  // ---------------------------------------------------------------- metodes ievade
  function renderInputs() {
    let h = "";
    if (S.method === "points") h = pointsHTML();
    else if (S.method === "lanes") h = lanesHTML();
    else if (S.method === "vanishing") h = vanishingHTML();
    else h = autoHTML();
    sec("csInputs", h);
    updateCells();
  }

  function unitInput(f, val, unit, extra = "") {
    return `<span class="cs-unit" data-unit="${E(unit)}"><input type="text" inputmode="decimal" data-f="${f}" value="${E(val ?? "")}" ${extra}></span>`;
  }

  function pointsHTML() {
    const rows = S.inp.points.map((p, i) => {
      const sel = S.sel && S.sel.o.type === "point" && S.sel.o.i === i;
      return `<tr class="${sel ? "cs-sel" : ""} ${p.enabled === false ? "cs-off" : ""}" data-row="point" data-i="${i}">
        <td><button type="button" data-act="sel-point" data-i="${i}" title="${E(p.label || "")}">${i + 1}</button></td>
        <td><input type="text" inputmode="decimal" data-f="pw" data-i="${i}" data-k="0" value="${E(p.world && p.world[0] !== null ? p.world[0] : "")}" placeholder="X" aria-label="X ${i + 1}, m"></td>
        <td><input type="text" inputmode="decimal" data-f="pw" data-i="${i}" data-k="1" value="${E(p.world && p.world[1] !== null ? p.world[1] : "")}" placeholder="Y" aria-label="Y ${i + 1}, m"></td>
        <td><input type="text" inputmode="decimal" data-f="ps" data-i="${i}" value="${E(p.sigma_m ?? "")}" placeholder="${fx(S.st && S.st.uncertainty.world_m, 2)}" aria-label="σ ${i + 1}, m"></td>
        <td><input type="checkbox" data-f="pe" data-i="${i}" ${p.enabled === false ? "" : "checked"} aria-label="${E(T("cs_col_on"))} ${i + 1}"></td>
        <td class="cs-num" data-rp="${i}">—</td>
        <td><button type="button" class="cs-x" data-act="del-point" data-i="${i}" aria-label="${E(T("cs_delete"))} ${i + 1}" title="${E(T("cs_delete"))}">${ico("x", "i--16")}</button></td></tr>`;
    }).join("");
    return `<h4>${E(T("cs_points"))}</h4><p class="cs-note">${E(T("cs_axes"))}</p>
      <table class="cs-table"><thead><tr><th>#</th><th>${E(T("cs_col_x"))}</th><th>${E(T("cs_col_y"))}</th><th>${E(T("cs_col_sigma"))}</th>
        <th>${E(T("cs_col_on"))}</th><th class="cs-num">${E(T("cs_col_res"))}</th><th></th></tr></thead><tbody>${rows}</tbody></table>
      ${S.inp.points.length < 4 ? `<p class="cs-note cs-warn">${E(T("cs_need_4"))}</p>` : ""}
      <details><summary class="cs-note">${E(T("cs_quickfill"))}</summary>
        <p class="cs-note">${E(T("cs_qf_hint"))}</p>
        <div class="cs-row"><label>${E(T("cs_width"))}<select data-f="qfw">${presetOptions("width", S.qfw)}</select></label>
          <label>&nbsp;${unitInput("qfwv", S.qfwv ?? "", "m")}</label></div>
        <div class="cs-row"><label>${E(T("cs_length"))}<select data-f="qfl">${presetOptions("dist", S.qfl)}</select></label>
          <label>&nbsp;${unitInput("qflv", S.qflv ?? "", "m")}</label>
          <button type="button" class="btn btn--sm" data-act="qf-apply">${E(T("cs_apply"))}</button></div>
      </details>`;
  }

  function lanesHTML() {
    const l = S.inp.lanes, n = l.lines.length;
    const lines = l.lines.map((ln, i) => `<div class="cs-item ${S.sel && S.sel.o.type === "lline" && S.sel.o.i === i ? "cs-sel" : ""}">
      <span class="cs-grow">${E(T("cs_line_n", { n: i + 1 }))} <span class="cs-note">${ln.pts.length} pt</span> <span class="cs-note num" data-rl="${i}"></span></span>
      <button type="button" class="btn btn--sm" data-act="del-line" data-i="${i}">${E(T("cs_delete"))}</button></div>`).join("");
    const widths = n >= 2 ? Array.from({ length: n - 1 }, (_, i) =>
      `<label>${i + 1}–${i + 2}${unitInput("lw", l.widths[i] ?? "", "m", `data-i="${i}"`)}</label>`).join("") : "";
    const refs = l.refs.map((r, i) => `<tr data-i="${i}"><td>${i + 1}</td>
      <td>${unitInput("rd", r.dist_m ?? "", "m", `data-i="${i}"`)}</td>
      <td><select data-f="rp" data-i="${i}" aria-label="${E(T("cs_preset"))}">${presetOptions("dist", r.preset)}</select></td>
      <td><input type="checkbox" data-f="rm" data-i="${i}" ${r.measured === false ? "" : "checked"} aria-label="${E(T("cs_measured"))}"></td>
      <td class="cs-num" data-rr="${i}">—</td>
      <td><button type="button" class="cs-x" data-act="del-ref" data-i="${i}" aria-label="${E(T("cs_delete"))} ${i + 1}" title="${E(T("cs_delete"))}">${ico("x", "i--16")}</button></td></tr>`).join("");
    return `<h4>${E(T("cs_lines"))}</h4><div class="cs-list">${lines || `<span class="cs-note">${E(T("cs_h_line"))}</span>`}</div>
      ${n >= 2 ? `<h4>${E(T("cs_widths"))}</h4><div class="cs-grid3">${widths}</div>
        <div class="cs-row"><label>${E(T("cs_width_all"))}<select data-f="lwp">${presetOptions("width", l.width_preset ? "w:" + l.width_preset : "")}</select></label>
          <label>${E(T("cs_width_sigma"))}${unitInput("lws", l.width_sigma_m ?? 0.03, "m")}</label></div>` : ""}
      <h4>${E(T("cs_refs"))}</h4>
      <table class="cs-table"><thead><tr><th>#</th><th>${E(T("cs_dist"))}</th><th>${E(T("cs_preset"))}</th><th>${E(T("cs_measured"))}</th>
        <th class="cs-num">${E(T("cs_err"))}</th><th></th></tr></thead><tbody>${refs}</tbody></table>
      ${l.refs.length ? "" : `<p class="cs-note cs-warn">${E(T("cs_e_need_longitudinal_ref"))}</p>`}
      <label>${E(T("cs_roll"))}<select data-f="lroll">${["auto", "zero", "free"].map((k) =>
        `<option value="${k}" ${l.roll === k ? "selected" : ""}>${E(T("cs_roll_" + k))}</option>`).join("")}</select></label>`;
  }

  function vanishingHTML() {
    const v = S.inp.vanishing;
    const list = (arr, key, del) => arr.map((ln, i) => `<div class="cs-item"><span class="cs-grow">${E(T("cs_line_n", { n: i + 1 }))} <span class="cs-note">${ln.pts.length} pt</span></span>
      <button type="button" class="btn btn--sm" data-act="${del}" data-i="${i}">${E(T("cs_delete"))}</button></div>`).join("") || `<span class="cs-note">${E(T("cs_h_" + key))}</span>`;
    return `<h4>${E(T("cs_road_lines"))}</h4><div class="cs-list">${list(v.road_lines, "road", "del-road")}</div>
      <h4>${E(T("cs_cross_lines"))}</h4><div class="cs-list">${list(v.cross_lines, "cross", "del-cross")}</div>
      <h4>${E(T("cs_scale_mode"))}</h4>
      <div class="cs-row">
        <label class="cs-chk"><input type="radio" name="csVmode" data-f="vmode" value="distance" ${v.scale_mode === "distance" ? "checked" : ""}> ${E(T("cs_scale_dist"))}</label>
        <label class="cs-chk"><input type="radio" name="csVmode" data-f="vmode" value="height" ${v.scale_mode === "height" ? "checked" : ""}> ${E(T("cs_scale_height"))}</label></div>
      ${v.scale_mode === "distance" ? `<div class="cs-row">
          <label>${E(T("cs_scale_seg"))}: ${E(T(v.scale && v.scale.a ? "cs_marked" : "cs_none"))}${unitInput("vsd", v.scale ? v.scale.dist_m ?? "" : "", "m")}</label>
          <label>${E(T("cs_preset"))}<select data-f="vsp">${presetOptions("dist", v.scale && v.scale.preset)}</select></label></div>`
        : `<label>${E(T("cs_height"))}${unitInput("vh", v.height_m, "m")}</label>`}
      <label>${E(T("cs_focal_opt"))}${unitInput("vf", v.focal_px, "px")}</label>`;
  }

  function autoHTML() {
    const a = S.auto;
    let r = "";
    if (a && a.ok) {
      const au = a.auto, pct = Math.round(100 * au.confidence);
      const cls = au.label === "high" ? "cs-g" : au.label === "medium" ? "cs-a" : "cs-r";
      r = `<div><div class="cs-row">${au.label === "high" ? shp("circ-check", "ok", { filled: false }) : au.label === "medium" ? shp("dia", "caut") : shp("tri", "high")}<strong>${E(T("cs_conf"))}: ${pct}% (${E(T("cs_conf_" + au.label))})</strong></div>
          <div class="cs-meter ${cls}" aria-hidden="true"><span class="cs-w${Math.round(clamp(pct, 0, 100) / 5) * 5}"></span></div></div>
        <dl class="cs-kv"><dt>${E(T("cs_tracks"))}</dt><dd>${au.tracks_used} / ${au.tracks_total}</dd>
          <dt>${E(T("cs_focal_src"))}</dt><dd>${E(codeText("cs_fs_", au.focal_source))}</dd>
          <dt>${E(T("cs_scale_src"))}</dt><dd>${E(codeText("cs_ss_", au.scale_source))} (${au.scale_source === "plates" ? au.plates : au.cars})</dd>
          <dt>${E(T("cs_median_speed"))}</dt><dd>${fx(au.median_speed_kmh, 0)} km/h</dd></dl>
        <ul class="cs-reasons">${(au.reasons || []).map((x) => `<li>${E(codeText("cs_w_", x.code, x.params))}</li>`).join("")}</ul>
        <button type="button" class="btn" data-act="auto-use">${E(T("cs_auto_use"))}</button>`;
    } else if (a && !a.ok) r = `<p class="cs-note cs-bad">${E(codeText("cs_e_", a.error.code, a.error.params))}</p>`;
    return `<h4>${E(T("cs_auto_title"))}</h4><p class="cs-note">${E(T("cs_auto_hint"))}</p>
      <div class="cs-row"><button type="button" class="btn btn--primary" data-act="auto-run">${E(T("cs_auto_run"))}</button>
      ${S.st && S.st.traj_log !== null && S.st.traj_log !== undefined ? `<span class="cs-note">${E(T("cs_tracks"))}: ${S.st.traj_log}</span>` : ""}</div>${r}`;
  }

  function renderChecks() {
    const rows = S.checks.map((c, i) => `<tr data-i="${i}"><td><input type="text" data-f="cl" data-i="${i}" value="${E(c.label || "")}" aria-label="${E(T("cs_checks"))} ${i + 1}"></td>
      <td>${unitInput("cd", c.dist_m ?? "", "m", `data-i="${i}"`)}</td>
      <td><select data-f="cp" data-i="${i}" aria-label="${E(T("cs_preset"))}">${presetOptions("dist", c.preset)}</select></td>
      <td class="cs-num" data-rc="${i}">—</td>
      <td><button type="button" class="cs-x" data-act="del-check" data-i="${i}" aria-label="${E(T("cs_delete"))} ${i + 1}" title="${E(T("cs_delete"))}">${ico("x", "i--16")}</button></td></tr>`).join("");
    sec("csChecks", `<h4>${E(T("cs_checks"))}<span class="cs-grow"></span><button type="button" class="btn btn--sm" data-act="tool" data-tool="check">${E(T("cs_t_check"))}</button></h4>
      <p class="cs-note">${E(T("cs_checks_hint"))}</p>
      ${S.checks.length ? `<table class="cs-table"><thead><tr><th>#</th><th>${E(T("cs_true"))}</th><th>${E(T("cs_preset"))}</th><th class="cs-num">${E(T("cs_err"))}</th><th></th></tr></thead>
      <tbody>${rows}</tbody></table>` : ""}`);
    updateCells();
  }

  function updateCells() {
    if (!root) return;
    const r = curRes();
    qa("[data-rp]").forEach((td) => { td.textContent = "—"; td.className = "cs-num"; td.title = ""; });
    qa("[data-rr]").forEach((td) => { td.textContent = "—"; td.className = "cs-num"; });
    qa("[data-rc]").forEach((td) => { td.textContent = "—"; td.className = "cs-num"; });
    qa("[data-rl]").forEach((sp) => { sp.textContent = ""; });
    if (!r || !r.ok) return;
    const d = r.diagnostics || {};
    (d.points || []).forEach((p) => {
      const td = q(`[data-rp="${p.i}"]`);
      if (!td) return;
      td.innerHTML = p.outlier ? `${fx(p.res_m, 3)}<span class="sr-only"> (${E(T("cs_outlier"))})</span>` : fx(p.res_m, 3);
      td.className = "cs-num " + (p.outlier ? "cs-red" : p.res_m > 0.1 ? "cs-amber" : "cs-ok");
      td.title = `${p.outlier ? T("cs_outlier") + "; " : ""}${fx(p.res_px, 2)} px; LOO ${fx(p.loo_m, 3)} m`;
    });
    (d.lines || []).forEach((l) => { const sp = q(`[data-rl="${l.input_index}"]`); if (sp) sp.textContent = `${fx(l.offset_m, 2)} m, ${fx(l.rms_px, 2)} px`; });
    let k = 0;
    S.inp.lanes.refs.forEach((rf, i) => {
      if (!okSeg(rf) || S.method !== "lanes") return;
      const e = (d.refs || [])[k++];
      const td = q(`[data-rr="${i}"]`);
      if (td && e) { td.textContent = `${e.err_m >= 0 ? "+" : ""}${fx(e.err_m, 3)} m`; td.className = "cs-num " + (Math.abs(e.err_m) > 3 * e.sigma_m ? "cs-amber" : "cs-ok"); }
    });
    S.checks.forEach((c, i) => {
      const e = checkRes(r, i);
      const td = q(`[data-rc="${i}"]`);
      if (!td || !e) return;
      if (!e.valid) { td.textContent = "∞"; td.className = "cs-num cs-red"; return; }
      td.textContent = `${e.err_pct >= 0 ? "+" : ""}${fx(e.err_pct, 2)} %`;
      td.title = `${fx(e.measured_m, 3)} m; σ ${fx(e.sigma_m, 3)} m; z ${fx(e.z, 1)}`;
      td.className = "cs-num " + (e.status === "fail" ? "cs-red" : e.status === "warn" ? "cs-amber" : "cs-ok");
    });
  }

  function renderZone() {
    const r = curRes();
    let info = `<p class="cs-note">${E(T("cs_zone_none"))}</p>`;
    if (r && r.ok && r.zone && r.zone.chord) {
      info = `<dl class="cs-kv"><dt>${E(T("cs_zone_len"))}</dt><dd>${fx(r.zone.chord.length_m, 1)} m</dd>
        <dt>${E(T("cs_zone_out"))}</dt><dd>${fx(100 * (r.zone.outside_fraction || 0), 0)} %</dd></dl>`;
      if (!S.zone) info = `<p class="cs-note">${E(T("cs_zone_none"))}</p>` + info;
    }
    const sz = r && r.ok && r.suggested_zone;
    sec("csZone", `<h4>${E(T("cs_zone"))}</h4>
      <div class="cs-row"><button type="button" class="btn btn--sm" data-act="tool" data-tool="zone">${E(T("cs_zone_draw"))}</button>
        <button type="button" class="btn btn--sm" data-act="zone-sugg" ${sz ? "" : "disabled"}>${E(T("cs_zone_sugg"))}</button>
        <button type="button" class="btn btn--sm" data-act="zone-clear" ${S.zone ? "" : "disabled"}>${E(T("cs_zone_clear"))}</button></div>
      ${sz ? `<p class="cs-note">${E(T("cs_sugg_info", { len: fx(sz.length_m, 1), rp: fx(sz.rel_random_pct, 2) }))}</p>` : ""}
      ${info}
      <label>${E(T("cs_ref_speed"))}${unitInput("spd", S.speedRef ?? "", "km/h")}</label>`);
  }

  function renderQuality() {
    const r = curRes();
    let h = `<h4>${E(T("cs_quality"))}</h4>`;
    if (!r) { sec("csQuality", h + `<p class="cs-note">${E(T("cs_q_none"))}</p>`); return; }
    if (!r.ok) { sec("csQuality", h + `<p class="cs-note ${r.local ? "cs-warn" : "cs-bad"}">${E(codeText("cs_e_", r.error.code, r.error.params))}</p>`); return; }
    const qd = r.quality, sp = qd.speed || {};
    const lvl = { red: 0, amber: 1, info: 2 };
    const ws = (r.warnings || []).slice().sort((a, b) => lvl[a.level] - lvl[b.level]);
    h += `<div>${ratingChip(qd.rating)}</div>
      ${ws.length ? `<ul class="cs-reasons">${ws.map((w) => `<li class="${w.level === "red" ? "cs-red" : w.level === "amber" ? "cs-amber" : ""}">${E(codeText("cs_w_", w.code, w.params))}</li>`).join("")}</ul>` : ""}
      <dl class="cs-kv">
        ${qd.rms_m !== null && qd.rms_m !== undefined ? `<dt>${E(T("cs_rms"))}</dt><dd>${fx(qd.rms_m, 3)} m${qd.rms_px !== null && qd.rms_px !== undefined ? `, ${fx(qd.rms_px, 2)} px` : ""}</dd>` : ""}
        ${qd.max_m !== null && qd.max_m !== undefined ? `<dt>${E(T("cs_max"))}</dt><dd>${fx(qd.max_m, 3)} m</dd>` : ""}
        ${qd.loo_m !== null && qd.loo_m !== undefined ? `<dt>${E(T("cs_loo"))}</dt><dd>${fx(qd.loo_m, 3)} m${qd.loo_rel_pct !== null && qd.loo_rel_pct !== undefined ? `, ${fx(qd.loo_rel_pct, 2)} %` : ""}</dd>` : ""}
        ${qd.dof !== null && qd.dof !== undefined ? `<dt>${E(T("cs_dof"))}</dt><dd>${qd.dof}</dd>` : ""}
        <dt>${E(T("cs_mpp"))}</dt><dd>${fx(qd.mpp_near, 3)} / ${fx(qd.mpp_far, 3)}</dd>
        <dt>${E(T("cs_u_sys"))}</dt><dd>${fx(sp.u95_systematic_pct, 2)} %</dd>
        <dt>${E(T("cs_u_rand", { v: sp.ref_kmh || "" }))}</dt><dd>${fx(sp.rel_random_pct, 2)} %, ${sp.samples || "—"} ${E(T("cs_samples"))}</dd>
        <dt><strong>${E(T("cs_u_total", { v: sp.ref_kmh || "" }))}</strong></dt><dd><strong>${fx(sp.u95_pct, 2)} %, ±${fx(sp.u95_kmh, 1)} km/h</strong></dd>
        <dt>${E(T("cs_mc"))}</dt><dd>${qd.mc_samples}</dd></dl>
      ${sp.table ? `<details><summary class="cs-note">${E(T("cs_speed_tbl"))}</summary><table class="cs-table"><thead><tr><th>km/h</th><th class="cs-num">U95, km/h</th><th class="cs-num">U95, %</th><th class="cs-num">${E(T("cs_samples"))}</th></tr></thead>
        <tbody>${sp.table.map((x) => `<tr><td>${x.kmh}</td><td class="cs-num">${fx(x.u95_kmh, 2)}</td><td class="cs-num">${fx(x.u95_pct, 2)}</td><td class="cs-num">${x.samples}</td></tr>`).join("")}</tbody></table></details>` : ""}
      <p class="cs-note">${E(T("cs_law_note"))}</p>`;
    const c = r.camera;
    if (c) {
      h += `<h4>${E(T("cs_camera"))}</h4><dl class="cs-kv">
        <dt>${E(T("cs_focal"))}</dt><dd>${fx(c.focal_px, 0)} px${c.focal_sigma_px ? ` ± ${fx(c.focal_sigma_px, 0)}` : ""}</dd>
        <dt>${E(T("cs_hfov"))}</dt><dd>${fx(c.hfov_deg, 1)}°</dd>
        <dt>${E(T("cs_tilt"))} / ${E(T("cs_roll"))} / ${E(T("cs_pan"))}</dt><dd>${fx(c.tilt_deg, 1)}° / ${fx(c.roll_deg, 1)}° / ${fx(c.pan_deg, 1)}°</dd>
        <dt>${E(T("cs_cam_h"))}</dt><dd>${fx(c.height_m, 2)} m</dd>
        ${c.zone_distance_m ? `<dt>${E(T("cs_zone_dist"))}</dt><dd>${fx(c.zone_distance_m, 1)} m</dd>` : ""}</dl>`;
    }
    if (r.assumptions && r.assumptions.length) h += `<p class="cs-note">${E(T("cs_assumptions"))}: ${r.assumptions.map((a) => E(codeText("cs_a_", a))).join(", ")}</p>`;
    sec("csQuality", h);
  }

  function renderVerify() {
    const can = S.st && S.st.can_save;
    const rows = S.passes.map((p, i) => {
      const ref = num(p.ref);
      const err = ref ? 100 * (p.speed - ref) / ref : null;
      const tol = ref ? Math.max(3, 0.03 * ref) : null;
      const ok = ref ? Math.abs(p.speed - ref) <= tol : null;
      return `<tr><td>${E(new Date(p.ts * 1000).toLocaleTimeString("lv-LV", { timeZone: "Europe/Riga" }))}</td><td>${E(p.cls || "")}</td>
        <td class="cs-num ${p.valid === false ? "cs-amber" : ""}" title="${E(p.reason || "")}">${fx(p.speed, 1)}${p.sigma !== null && p.sigma !== undefined ? ` ± ${fx(p.sigma, 1)}` : ""}</td>
        <td>${unitInput("vref", p.ref ?? "", "km/h", `data-i="${i}"`)}</td>
        <td class="cs-num ${ok === null ? "" : ok ? "cs-ok" : "cs-red"}" data-ve="${i}">${err === null ? "—" : `${err >= 0 ? "+" : ""}${fx(err, 1)} %`}</td></tr>`;
    }).join("");
    const prev = S.verifs.slice(0, 3).map((v) => `<div class="cs-item cs-item--col"><span class="cs-grow">${E(v.at || "")}, v${E(v.calibration_version ?? "—")}, n=${v.summary.n}, ${fx(v.summary.mean_err_pct, 2)} %</span>
      ${v.summary.all_within_deduction ? `<span class="chip chip--ok">${shp("circ-check", "ok", { filled: false })}${E(T("cs_ver_ok"))}</span>`
        : `<span class="chip chip--high">${shp("tri", "high")}${E(T("cs_ver_bad"))}</span>`}</div>`).join("");
    sec("csVerify", `<details ${S.passes.length ? "open" : ""}><summary><strong>${E(T("cs_verify"))}</strong> (${S.passes.length})</summary>
      <p class="cs-note">${E(T("cs_verify_hint"))}</p>
      ${S.passes.length ? `<table class="cs-table"><thead><tr><th></th><th></th><th class="cs-num">km/h</th><th>${E(T("cs_ref_kmh"))}</th><th class="cs-num">${E(T("cs_err"))}</th></tr></thead><tbody>${rows}</tbody></table>`
        : `<p class="cs-note">${E(T("cs_verify_wait"))}</p>`}
      ${can ? `<label>${E(T("cs_ref_device"))}<input type="text" data-f="vdev" value="${E(S.vdev)}" maxlength="200"></label>
        <label>${E(T("cs_comment"))}<input type="text" data-f="vcom" value="${E(S.vcom)}" maxlength="2000"></label>
        <button type="button" class="btn btn--sm" data-act="ver-save">${E(T("cs_ver_save"))}</button>` : ""}
      ${prev ? `<p class="cs-note">${E(T("cs_ver_prev"))}</p><div class="cs-list">${prev}</div>` : ""}</details>`);
  }

  function renderSave() {
    if (!S.st) { sec("csSave", ""); return; }
    const cal = S.st.calibration || {};
    const cur = cal.version ? `<p class="cs-note">${E(T("cs_current"))}: v${E(cal.version)}, ${E(cal.saved_at || "")}, ${E(cal.saved_by || "")}</p><p class="hash cs-hash">${E(cal.hash || "")}</p>` : "";
    if (!S.st.can_save) { sec("csSave", `<h4>${E(T("cs_save_title"))}</h4>${cur}<p class="cs-note">${E(T("cs_read_only"))}</p>`); return; }
    const r = curRes();
    const red = r && r.ok && r.quality.rating === "red";
    const dis = S.method === "auto" || !r || !r.ok;
    sec("csSave", `<h4>${E(T("cs_save_title"))}</h4>${cur}
      <label>${E(T("cs_comment"))}<textarea data-f="com" maxlength="2000" placeholder="${E(T("cs_comment_req"))}">${E(S.comment)}</textarea></label>
      ${red ? `<label class="cs-chk"><input type="checkbox" data-f="ack" ${S.ack ? "checked" : ""}> ${E(T("cs_ack_red"))}</label>` : ""}
      ${S.method === "auto" ? `<p class="cs-note">${E(T("cs_auto_no_save"))}</p>` : ""}
      <button type="button" class="btn btn--primary" data-act="save" ${dis ? "disabled" : ""}>${E(T("cs_save"))}</button>`);
  }

  // ---------------------------------------------------------------- aina
  function renderScene() {
    const sc = S.scene, it = [];
    const item = (label, act, i, extra = "") => `<div class="cs-item"><span class="cs-grow">${label}</span>${extra}
      <button type="button" class="btn btn--sm" data-act="${act}" data-i="${i ?? ""}">${E(T("cs_delete"))}</button></div>`;
    if (S.zone) it.push(item(E(T("cs_zone")), "zone-clear"));
    (sc.lanes || []).forEach((l, i) => {
      const cls = new Set(l.allowed_classes || []), pk = new Set(l.allowed_plate_kinds || []);
      it.push(`<div class="cs-item"><div class="cs-grow">
        <strong>${E(T("cs_lane_n", { n: l.id || i + 1 }))}</strong> ${l.direction ? "" : `<span class="cs-note cs-warn">(${E(T("cs_no_dir"))})</span>`}
        <div class="cs-row"><label><select data-f="lk" data-i="${i}">${["normal", "bus"].map((k) => `<option value="${k}" ${l.kind === k ? "selected" : ""}>${E(T("cs_lane_" + k))}</option>`).join("")}</select></label></div>
        ${l.kind === "bus" ? `<div class="cs-note">${E(T("cs_allowed"))}:
          ${["bus", "truck", "motorcycle"].map((c) => `<label class="cs-chk"><input type="checkbox" data-f="lc" data-i="${i}" data-k="${c}" ${cls.has(c) ? "checked" : ""}> ${E(T("cs_cls_" + c))}</label>`).join("")}
          <label class="cs-chk"><input type="checkbox" data-f="lpk" data-i="${i}" data-k="taxi" ${pk.has("taxi") ? "checked" : ""}> ${E(T("cs_taxi"))}</label></div>
          <label>${E(T("cs_schedule"))}<input type="text" data-f="lsch" data-i="${i}" value="${E(l.schedule || "")}" maxlength="200" placeholder="weekdays 07:00-10:00,16:00-19:00" pattern="(weekdays )?[0-9]{1,2}:[0-9]{2}-[0-9]{1,2}:[0-9]{2}(, *[0-9]{1,2}:[0-9]{2}-[0-9]{1,2}:[0-9]{2})*"></label>` : ""}
        </div><button type="button" class="btn btn--sm" data-act="lane-del" data-i="${i}">${E(T("cs_delete"))}</button></div>`);
    });
    (sc.no_stopping_zones || []).forEach((z, i) => it.push(`<div class="cs-item"><div class="cs-grow cs-grid2">
        <label>${E(T("cs_name"))}<input type="text" data-f="nzn" data-i="${i}" value="${E(z.name || "")}" maxlength="80"></label>
        <label>${E(T("cs_dwell"))}<input type="text" inputmode="decimal" data-f="nzd" data-i="${i}" value="${E(z.max_dwell_s ?? 30)}"></label></div>
        <button type="button" class="btn btn--sm" data-act="nostop-del" data-i="${i}">${E(T("cs_delete"))}</button></div>`));
    if (sc.speed_lines && (sc.speed_lines.a || sc.speed_lines.b)) {
      const lc = S.loopCalc;
      it.push(`<div class="cs-item"><div class="cs-grow"><strong>${E(T("cs_loops"))}</strong> <span class="cs-note">A: ${E(T(sc.speed_lines.a ? "cs_marked" : "cs_none"))}, B: ${E(T(sc.speed_lines.b ? "cs_marked" : "cs_none"))}</span>
        <div class="cs-row"><label>${E(T("cs_loops_d"))}${unitInput("loopd", sc.speed_lines.distance_m ?? "", "m")}</label>
        <button type="button" class="btn btn--sm" data-act="loop-calc" ${sc.speed_lines.a && sc.speed_lines.b ? "" : "disabled"}>${E(T("cs_loops_calc"))}</button></div>
        ${lc ? `<p class="cs-note">${E(lc.valid ? T("cs_loops_calc_r", { d: fx(lc.distance_m, 2), s: fx(lc.sigma_m, 2) }) : (lc.reason || "—"))}</p>` : ""}</div>
        <button type="button" class="btn btn--sm" data-act="loop-del">${E(T("cs_delete"))}</button></div>`);
    }
    if (sc.stop_line) it.push(item(E(T("cs_stop_line")), "stop-del"));
    if (S.tl) it.push(item(E(T("cs_tl_roi")), "tl-del"));
    if (sc.approach_point) it.push(item(E(T("cs_approach")), "appr-del"));
    sec("csScene", `<div class="cs-list">${it.join("") || `<span class="cs-note">${E(T("cs_empty"))}</span>`}</div>`);
  }

  function renderSettings() {
    const sc = S.scene, loc = sc.location || {}, z = sc.zone || {};
    const can = S.isNew || (S.st && S.st.can_scene);
    sec("csSettings", `
      <h4>${E(T("cs_src"))}</h4>
      ${S.isNew ? `<label>${E(T("cs_id"))}<input type="text" data-f="sid" value="${E(S.newId || "")}" pattern="[A-Za-z0-9_\\-]{1,64}" maxlength="64" required></label>` : ""}
      <label>${E(T("cs_name"))}<input type="text" data-f="sname" value="${E(sc.name || "")}" maxlength="120"></label>
      <label>${E(T("cs_source"))}<input type="text" data-f="ssrc" value="${E(sc.source || "")}" maxlength="2000" ${can ? "" : "readonly"}></label>
      ${S.st && S.st.source_masked ? `<p class="cs-note">${E(T("cs_source_masked"))}</p>` : ""}
      <label class="cs-chk"><input type="checkbox" data-f="sen" ${sc.enabled !== false ? "checked" : ""}> ${E(T("cs_enabled"))}</label>
      <h4>${E(T("cs_location"))}</h4>
      <div class="cs-grid2"><label>${E(T("cs_lat"))}<input type="text" inputmode="decimal" data-f="sloc" data-k="lat" value="${E(loc.lat ?? "")}"></label>
        <label>${E(T("cs_lon"))}<input type="text" inputmode="decimal" data-f="sloc" data-k="lon" value="${E(loc.lon ?? "")}"></label></div>
      <div class="cs-grid3"><label>${E(T("cs_road"))}<input type="text" data-f="sloc" data-k="road" value="${E(loc.road || "")}" placeholder="A2"></label>
        <label>${E(T("cs_km"))}<input type="text" inputmode="decimal" data-f="sloc" data-k="km" value="${E(loc.km ?? "")}"></label>
        <label>${E(T("cs_direction"))}<input type="text" data-f="sloc" data-k="direction" value="${E(loc.direction || "")}"></label></div>
      <h4>${E(T("cs_speed_regime"))}</h4>
      <label>${E(T("cs_ztype"))}<select data-f="sztype">${ZTYPES.map((k) => `<option value="${k}" ${z.type === k ? "selected" : ""}>${E(T("cs_z_" + k))}</option>`).join("")}</select></label>
      <div class="cs-grid2"><label>${E(T("cs_posted"))}<input type="text" inputmode="numeric" data-f="sz" data-k="posted" value="${E(z.posted ?? "")}"></label>
        <label>${E(T("cs_posted_heavy"))}<input type="text" inputmode="numeric" data-f="sz" data-k="posted_heavy" value="${E(z.posted_heavy ?? "")}"></label></div>
      <label class="cs-chk"><input type="checkbox" data-f="sseason" ${z.seasonal ? "checked" : ""}> ${E(T("cs_seasonal"))}</label>
      <h4>${E(T("cs_rules"))}</h4>
      <div class="cs-rules">${RULES.map((k) => `<label class="cs-chk"><input type="checkbox" data-f="srule" data-k="${k}" ${sc.rules && sc.rules[k] ? "checked" : ""}> ${E(T("cs_rule_" + k))}</label>`).join("")}</div>`);
  }

  function renderSceneSave() {
    const can = S.isNew || (S.st && S.st.can_scene);
    sec("csSceneSave", can ? `<button type="button" class="btn btn--primary" data-act="scene-save">${E(T("cs_scene_save"))}</button>`
      : `<p class="cs-note">${E(T("cs_scene_admin"))}</p>`);
  }

  // ---------------------------------------------------------------- paneļa notikumi
  function onPanelInput(e) {
    const el = e.target, f = el.dataset.f;
    if (!f) return;
    const i = el.dataset.i !== undefined && el.dataset.i !== "" ? +el.dataset.i : null;
    const val = el.type === "checkbox" ? el.checked : el.value;
    const structural = e.type === "change";
    const pushUndo = (scene) => {
      if (S.pre) { S.undo.push(S.pre); S.pre = null; S.redo = []; }
      if (scene) S.sceneDirty = true; else S.dirty = true;
    };
    const calib = () => { pushUndo(false); changed(false); };
    const scene = () => { pushUndo(true); S.sceneDirty = true; refreshTop(); draw(); };
    const L = S.inp.lanes, V = S.inp.vanishing;
    switch (f) {
      case "pw": S.inp.points[i].world[+el.dataset.k] = num(val); calib(); break;
      case "ps": S.inp.points[i].sigma_m = num(val); calib(); break;
      case "pe": S.inp.points[i].enabled = !!val; el.closest("tr").classList.toggle("cs-off", !val); calib(); break;
      case "qfw": if (structural) { S.qfw = val; const p = presetValue(val); if (p) { S.qfwv = p.value; renderInputs(); } } break;
      case "qfl": if (structural) { S.qfl = val; const p = presetValue(val); if (p) { S.qflv = p.value; renderInputs(); } } break;
      case "qfwv": S.qfwv = num(val); break;
      case "qflv": S.qflv = num(val); break;
      case "lw": L.widths[i] = num(val); calib(); break;
      case "lws": L.width_sigma_m = num(val); calib(); break;
      case "lwp": if (structural) {
        const p = presetValue(val);
        pushUndo(false);
        L.width_preset = val ? val.split(":")[1] : "";
        if (p) { L.widths = Array.from({ length: Math.max(0, L.lines.length - 1) }, () => p.value); L.width_sigma_m = Math.max(0.01, p.sigma || 0.05); }
        renderInputs(); changed(false);
      } break;
      case "lroll": L.roll = val; calib(); break;
      case "rd": L.refs[i].dist_m = num(val); L.refs[i].preset = ""; calib(); break;
      case "rm": L.refs[i].measured = !!val; calib(); break;
      case "rp": if (structural) { const p = presetValue(val); pushUndo(false); L.refs[i].preset = val; if (p) { L.refs[i].dist_m = p.value; L.refs[i].measured = false; if (p.sigma) L.refs[i].sigma_m = p.sigma; else delete L.refs[i].sigma_m; } renderInputs(); changed(false); } break;
      case "vmode": V.scale_mode = val; renderInputs(); calib(); break;
      case "vsd": if (V.scale) { V.scale.dist_m = num(val); V.scale.preset = ""; } calib(); break;
      case "vsp": if (structural && V.scale) { const p = presetValue(val); pushUndo(false); V.scale.preset = val; if (p) V.scale.dist_m = p.value; renderInputs(); changed(false); } break;
      case "vh": V.height_m = val; calib(); break;
      case "vf": V.focal_px = val; calib(); break;
      case "cd": S.checks[i].dist_m = num(val); S.checks[i].preset = ""; calib(); break;
      case "cl": S.checks[i].label = String(val).slice(0, 60); pushUndo(false); break;
      case "cp": if (structural) { const p = presetValue(val); pushUndo(false); S.checks[i].preset = val; if (p) { S.checks[i].dist_m = p.value; if (p.sigma) S.checks[i].sigma_m = p.sigma; } renderChecks(); changed(false); } break;
      case "spd": S.speedRef = num(val); schedule(); break;
      case "com": S.comment = val; break;
      case "ack": S.ack = !!val; break;
      case "vref": S.passes[i].ref = val; if (structural) renderVerify(); break;
      case "vdev": S.vdev = val; break;
      case "vcom": S.vcom = val; break;
      // aina
      case "sid": S.newId = String(val).trim(); break;
      case "sname": S.scene.name = val; scene(); break;
      case "ssrc": S.scene.source = val; scene(); break;
      case "sen": S.scene.enabled = !!val; scene(); break;
      case "sloc": { const k = el.dataset.k; S.scene.location = S.scene.location || {}; S.scene.location[k] = ["lat", "lon", "km"].includes(k) ? num(val) : val; scene(); break; }
      case "sztype": S.scene.zone = { ...(S.scene.zone || {}), type: val }; scene(); break;
      case "sz": { const k = el.dataset.k; S.scene.zone = S.scene.zone || {}; const x = num(val); if (x) S.scene.zone[k] = Math.round(x); else delete S.scene.zone[k]; scene(); break; }
      case "sseason": S.scene.zone = S.scene.zone || {}; if (val) S.scene.zone.seasonal = { value: 100, from: "03-01", to: "11-30" }; else delete S.scene.zone.seasonal; scene(); break;
      case "srule": S.scene.rules = S.scene.rules || {}; S.scene.rules[el.dataset.k] = !!val; scene(); break;
      case "lk": S.scene.lanes[i].kind = val; scene(); if (structural) renderScene(); break;
      case "lc": case "lpk": {
        const key = f === "lc" ? "allowed_classes" : "allowed_plate_kinds";
        const s = new Set(S.scene.lanes[i][key] || []);
        if (val) s.add(el.dataset.k); else s.delete(el.dataset.k);
        S.scene.lanes[i][key] = [...s]; scene(); break;
      }
      case "lsch": S.scene.lanes[i].schedule = String(val).trim() || undefined; scene(); break;
      case "nzn": S.scene.no_stopping_zones[i].name = val; scene(); break;
      case "nzd": S.scene.no_stopping_zones[i].max_dwell_s = num(val) || 30; scene(); break;
      case "loopd": S.scene.speed_lines = S.scene.speed_lines || {}; S.scene.speed_lines.distance_m = num(val); scene(); break;
      default: break;
    }
  }

  function onPanelClick(e) {
    const b = e.target.closest("[data-act]");
    if (!b || b.disabled) return;
    const a = b.dataset.act, i = b.dataset.i !== undefined && b.dataset.i !== "" ? +b.dataset.i : null;
    const L = S.inp.lanes, V = S.inp.vanishing;
    switch (a) {
      case "tool": setTool(b.dataset.tool === S.tool ? "select" : b.dataset.tool); break;
      case "stab": S.stab = b.dataset.k; S.tool = "select"; renderPanel(); hint(); break;
      case "sel-point": selectOwner({ type: "point", i }, S.inp.points[i].img, true); break;
      case "del-point": mut(); S.inp.points.splice(i, 1); S.sel = null; renderInputs(); changed(); break;
      case "del-line": mut(); L.lines.splice(i, 1); L.widths.splice(Math.min(i, L.widths.length - 1), 1); renderInputs(); changed(); break;
      case "del-ref": mut(); L.refs.splice(i, 1); renderInputs(); changed(); break;
      case "del-road": mut(); V.road_lines.splice(i, 1); renderInputs(); changed(); break;
      case "del-cross": mut(); V.cross_lines.splice(i, 1); renderInputs(); changed(); break;
      case "del-check": mut(); S.checks.splice(i, 1); renderChecks(); changed(); break;
      case "zone-sugg": { const r = curRes(); if (r && r.suggested_zone) { mut(); S.zone = r.suggested_zone.image.map(rnd); renderZone(); changed(); } break; }
      case "zone-clear": mut(S.mode === "scene"); S.zone = null; if (S.mode === "scene") renderScene(); else renderZone(); changed(S.mode === "scene"); break;
      case "qf-apply": quickFill(); break;
      case "auto-run": runAuto(); break;
      case "auto-use": useAuto(); break;
      case "ruler-clear": S.ruler = null; renderTools(); draw(); break;
      case "save": saveCalib(); break;
      case "ver-save": saveVerif(); break;
      case "scene-save": saveScene(); break;
      case "lane-del": mut(true); S.scene.lanes.splice(i, 1); renderScene(); changed(true); break;
      case "nostop-del": mut(true); S.scene.no_stopping_zones.splice(i, 1); renderScene(); changed(true); break;
      case "loop-del": mut(true); delete S.scene.speed_lines; S.loopCalc = null; renderScene(); changed(true); break;
      case "stop-del": mut(true); delete S.scene.stop_line; renderScene(); changed(true); break;
      case "tl-del": mut(true); S.tl = null; renderScene(); changed(true); break;
      case "appr-del": mut(true); delete S.scene.approach_point; renderScene(); changed(true); break;
      case "loop-calc": loopCalc(); break;
      case "hist-v": selectVersion(+b.dataset.v); break;
      case "hist-load": loadVersion(); break;
      case "hist-rollback": rollback(); break;
      case "hist-close": toggleHistory(false); break;
      default: break;
    }
  }

  function quickFill() {
    const w = num(S.qfwv), l = num(S.qflv), P = S.inp.points;
    if (!(w > 0 && l > 0) || P.length < 4) { toast(T("cs_qf_hint")); return; }
    mut();
    const W4 = [[0, 0], [w, 0], [w, l], [0, l]];
    P.slice(-4).forEach((p, k) => { p.world = W4[k].slice(); });
    renderInputs();
    changed();
  }

  async function loopCalc() {
    const sl = S.scene.speed_lines;
    const mid = (s) => [(s[0][0] + s[1][0]) / 2, (s[0][1] + s[1][1]) / 2];
    try {
      S.loopCalc = await call(`/api/calib/${enc(S.cid)}/measure`, { method: "POST", body: JSON.stringify({ a: mid(sl.a), b: mid(sl.b), frame_size: [S.W, S.H] }) });
    } catch (e) { S.loopCalc = { valid: false, reason: errText(e) }; }
    renderScene();
  }

  // ================================================================== automātiskais ieteikums
  async function runAuto() {
    busy(1);
    try {
      S.auto = await call(`/api/calib/${enc(S.cid)}/auto`, { method: "POST", body: JSON.stringify({ zone: S.zone, checks: S.checks.filter(okSeg), opts: { speed_kmh: num(S.speedRef) } }) });
    } catch (e) { S.auto = { ok: false, error: { code: e.code || "net", params: e.params } }; }
    finally { busy(-1); }
    if (!S) return;
    renderInputs(); afterSolve();
  }
  function useAuto() {
    const a = S.auto;
    if (!a || !a.ok) return;
    mut();
    S.inp.points = clone(a.suggestion.inputs.points);
    S.method = "points";
    S.res = null;
    renderAll();
    schedule(20);
    toast(T("cs_auto_used"));
  }

  // ================================================================== saglabāšana
  async function saveCalib() {
    const c = (S.comment || "").trim();
    if (c.length < 5) { toast(T("cs_comment_req")); const ta = q('[data-f="com"]'); if (ta) ta.focus(); return; }
    if (S.method === "auto") { toast(T("cs_auto_no_save")); return; }
    busy(1);
    try {
      const r = await call(`/api/calib/${enc(S.cid)}`, { method: "PUT", body: JSON.stringify({ ...payload(), comment: c, acknowledge: !!S.ack, apply_zone: true }) });
      toast(T("cs_saved_v", { v: r.version }));
      S.comment = ""; S.ack = false;
      await reloadAfterSave();
    } catch (e) { toast(errText(e)); if (e.code === "rating_red_ack_required") renderSave(); } finally { busy(-1); }
  }
  async function reloadAfterSave() {
    const keep = { view: { ...S.view }, userView: S.userView };
    await loadState();
    if (!S) return;
    if (keep.userView) { S.view = keep.view; S.userView = true; }
    renderAll();
    schedule(20);
    if (S.histOpen) loadHistory();
    if (window.RADAR && window.RADAR.loadCameras) window.RADAR.loadCameras();
  }

  async function saveScene() {
    let cid = S.cid;
    if (S.isNew) {
      cid = (S.newId || "").trim();
      if (!CID_RE.test(cid)) { toast(T("cs_bad_id")); const el = q('[data-f="sid"]'); if (el) el.focus(); return; }
    }
    const sc = S.scene, body = {};
    ["name", "source", "enabled", "location", "zone", "rules", "lanes", "no_stopping_zones", "speed_lines", "stop_line", "approach_point"]
      .forEach((k) => { if (sc[k] !== undefined) body[k] = sc[k]; });
    if (!body.speed_lines) body.speed_lines = null;
    if (!body.stop_line) body.stop_line = null;
    if (!body.approach_point) body.approach_point = null;
    body.traffic_light_roi = cornersToRoi(S.tl);
    body.measurement_zone = S.zone || null;
    busy(1);
    try {
      await call(`/api/calib/${enc(cid)}/scene`, { method: "PUT", body: JSON.stringify(body) });
      toast(T("cs_scene_saved"));
      S.sceneDirty = false;
      if (S.isNew) { S.isNew = false; S.cid = cid; await loadState(); startLive(); startWS(); renderAll(); }
      else await reloadAfterSave();
      if (window.RADAR && window.RADAR.loadCameras) window.RADAR.loadCameras();
    } catch (e) { toast(errText(e)); } finally { busy(-1); }
  }

  // ================================================================== kontrolbrauciens
  function startWS() {
    if (!S.cid || S.ws) return;
    try {
      const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
      S.ws = ws;
      ws.onmessage = (m) => {
        if (!S) return;
        let ev;
        try { ev = JSON.parse(m.data); } catch { return; }
        const kind = ev.kind || ev.type, cam = ev.camera_id || ev.camera;
        if (kind !== "passage" || cam !== S.cid || typeof ev.speed !== "number") return;
        S.passes.unshift({ ts: ev.ts || Date.now() / 1000, cls: ev.vclass || ev.cls, speed: ev.speed, sigma: ev.sigma,
          valid: ev.valid, reason: ev.reason, track: ev.track, ref: "" });
        if (S.passes.length > 30) S.passes.length = 30;
        const ae = document.activeElement;
        if (!(ae && ae.dataset && ["vref", "vdev", "vcom"].includes(ae.dataset.f))) renderVerify();
      };
      ws.onclose = () => { if (S && S.ws === ws) S.ws = null; };
    } catch { /* WS nav pieejams */ }
  }
  async function loadVerifs() {
    try { const r = await call(`/api/calib/${enc(S.cid)}/verifications`); if (S) { S.verifs = r.items || []; renderVerify(); } } catch { /* ignore */ }
  }
  async function saveVerif() {
    const passes = S.passes.filter((p) => num(p.ref) > 0).map((p) => ({ ts: p.ts, measured_kmh: p.speed, sigma_kmh: p.sigma ?? null,
      reference_kmh: num(p.ref), track: Number.isInteger(p.track) ? p.track : null }));
    if (!passes.length || (S.vdev || "").trim().length < 2) { toast(T("cs_ver_need")); return; }
    try {
      await call(`/api/calib/${enc(S.cid)}/verifications`, { method: "POST", body: JSON.stringify({ passes, reference: S.vdev.trim(), comment: S.vcom || "" }) });
      toast(T("cs_ver_saved"));
      S.passes = S.passes.filter((p) => !(num(p.ref) > 0));
      await loadVerifs();
    } catch (e) { toast(errText(e)); }
  }

  // ================================================================== vēstures atvilktne
  function toggleHistory(on) {
    S.histOpen = on === undefined ? !S.histOpen : on;
    const d = q("#csDrawer");
    d.classList.toggle("cs-open", S.histOpen);
    d.setAttribute("aria-hidden", String(!S.histOpen));
    if (S.histOpen) loadHistory();
  }
  async function loadHistory() {
    try { S.hist = await call(`/api/calib/${enc(S.cid)}/history`); } catch (e) { toast(errText(e)); return; }
    if (S.histSel) { await selectVersion(S.histSel.record.version); return; }
    renderHistory();
  }
  async function selectVersion(v) {
    // vecākai versijai rāda, kas mainītos, to atgriežot (pret pašreizējo); pašreizējai – pret iepriekšējo
    const cur = S.hist && S.hist.current && S.hist.current.version;
    const ag = cur && cur !== v ? `?against=${cur}` : "";
    try { S.histSel = await call(`/api/calib/${enc(S.cid)}/history/${v}${ag}`); } catch (e) { toast(errText(e)); S.histSel = null; }
    renderHistory();
  }
  function renderHistory() {
    const h = S.hist;
    if (!h) return;
    const ch = h.chain || { ok: true, problems: [] };
    const sel = S.histSel;
    const can = S.st && S.st.can_save;
    const badge = ratingChip;
    const val = (v) => (v === null || v === undefined ? "∅" : typeof v === "number" ? String(+v.toPrecision(8)) : JSON.stringify(v));
    let detail = "";
    if (sel) {
      const r = sel.record, qd = r.quality || {}, sp = qd.speed || {};
      detail = `<section class="cs-sec cs-hsel"><h4><span>v${r.version}, ${E(T("cs_m_" + r.method))}</span> ${badge(qd.rating)}</h4>
        <dl class="cs-kv"><dt>${E(T("cs_by"))}</dt><dd>${E(r.saved_by)}, ${E(r.saved_at)}</dd>
          <dt>${E(T("cs_rms"))}</dt><dd>${fx(qd.rms_m, 3)} m</dd><dt>U95</dt><dd>${fx(sp.u95_pct, 2)} %</dd>
          <dt>SHA-256</dt><dd><span class="hash">${E(r.hash)}</span>
            ${sel.hash_ok ? `<span class="chip chip--ok">${shp("circ-check", "ok", { filled: false })}${E(T("cs_hash_ok"))}</span>`
              : `<span class="chip chip--crit">${shp("oct", "crit")}${E(T("cs_c_record_hash"))}</span>`}</dd></dl>
        <p class="cs-note">${E(r.comment || "")}</p>
        ${sel.diff_against ? `<h4>${E(T("cs_diff", { v: sel.diff_against }))}</h4>` : ""}
        ${sel.diff && sel.diff.length ? `<div class="cs-scroll"><table class="cs-table cs-diff"><thead><tr><th>${E(T("cs_field"))}</th><th>${E(T("cs_old"))}</th><th>${E(T("cs_new"))}</th></tr></thead><tbody>${sel.diff.slice(0, 200).map((d) =>
          `<tr><td class="cs-path">${E(d.path)}</td><td class="cs-old">${E(val(d.old))}</td><td class="cs-new">${E(val(d.new))}</td></tr>`).join("")}</tbody></table></div>`
          : sel.diff_against ? `<p class="cs-note">${E(T("cs_no_diff"))}</p>` : ""}
        <div class="cs-row"><button type="button" class="btn btn--sm" data-act="hist-load">${E(T("cs_load_editor"))}</button></div>
        ${can ? `<div class="cs-row"><label>${E(T("cs_rollback_c"))}<input type="text" id="csRbc" maxlength="2000"></label>
          <button type="button" class="btn btn--sm" data-act="hist-rollback">${E(T("cs_rollback"))}</button></div>` : ""}</section>`;
    }
    q("#csDrawer").innerHTML = `<header><h3>${E(T("cs_hist_title"))}</h3>
        <button type="button" class="btn btn--sm btn--ghost" data-act="hist-close">${ico("x")}<span>${E(T("cs_close"))}</span></button>
        <div class="cs-chain">${ch.ok ? `<span class="chip chip--ok">${shp("circ-check", "ok", { filled: false })}${E(T("cs_chain_ok"))}</span>`
          : `<span class="chip chip--crit cs-wrap">${shp("oct", "crit")}${E(T("cs_chain_bad", { p: ch.problems.map((x) => codeText("cs_c_", x.code)).join(", ") }))}</span>`}</div></header>
      <div class="cs-body">${detail}
        ${(h.items || []).map((it) => `<button type="button" class="cs-ver ${sel && sel.record.version === it.version ? "cs-sel" : ""}" data-act="hist-v" data-v="${it.version}">
          <span class="cs-vh"><span class="num">v${it.version}</span> ${badge(it.rating)} <span>${E(it.method ? T("cs_m_" + it.method) : "")}</span>
            ${h.current && h.current.version === it.version ? `<span class="chip">${E(T("cs_current"))}</span>` : ""}
            ${it.rollback_of ? `<span class="cs-note">${E(T("cs_rollback_of", { v: it.rollback_of }))}</span>` : ""}
            ${it.hash_ok && it.chain_ok ? "" : `<span class="chip chip--crit">${shp("oct", "crit")}${E(T("cs_integrity_bad"))}</span>`}</span>
          <span class="cs-note">${E(it.saved_at || "")}, ${E(it.saved_by || "")}, RMS ${fx(it.rms_m, 3)} m, U95 ${fx(it.u95_pct, 2)} %</span>
          <span>${E(it.comment || "")}</span><span class="hash cs-note">${E(String(it.hash || "").slice(0, 16))}…</span></button>`).join("")
          || `<p class="cs-note">${E(T("cs_hist_empty"))}</p>`}</div>`;
  }
  function loadVersion() {
    const r = S.histSel && S.histSel.record;
    if (!r) return;
    mut();
    S.method = r.method;
    loadInputs(r.method, r.inputs);
    S.checks = clone(r.checks || []);
    S.zone = r.measurement_zone ? clone(r.measurement_zone) : S.zone;
    S.mode = "calib";
    renderAll();
    schedule(20);
  }
  async function rollback() {
    const r = S.histSel && S.histSel.record;
    const c = ((q("#csRbc") || {}).value || "").trim();
    if (!r) return;
    if (c.length < 5) { toast(T("cs_comment_req")); return; }
    try {
      const out = await call(`/api/calib/${enc(S.cid)}/rollback/${r.version}`, { method: "POST", body: JSON.stringify({ comment: c }) });
      toast(T("cs_rolled", { from: r.version, v: out.version }));
      S.histSel = null;
      await reloadAfterSave();
    } catch (e) { toast(errText(e)); }
  }

  // ================================================================== zīmēšana
  function draw() {
    if (!S || !root) return;
    cancelAnimationFrame(S.raf);
    S.raf = requestAnimationFrame(paint);
  }

  function paint() {
    if (!S || !root) return;
    const c = S.ctx, dpr = window.devicePixelRatio || 1, C = S.cols;
    c.setTransform(dpr, 0, 0, dpr, 0, 0);
    c.clearRect(0, 0, S.sw, S.sh);
    S.handles = [];
    const calib = S.mode === "calib";
    const r = curRes();
    c.lineJoin = "round"; c.lineCap = "round";
    if (calib && r && r.ok) {
      // metriskais režģis / horizonts tikai kadra robežās (ne melnajās malās ap attēlu)
      const [ix0, iy0] = toS([0, 0]), [ix1, iy1] = toS([1, 1]);
      c.save(); c.beginPath(); c.rect(ix0, iy0, ix1 - ix0, iy1 - iy0); c.clip();
      if (r.region && r.region.image) poly(c, r.region.image, { fill: alpha(C.region, 0.10), close: true, width: 0 });
      if (S.grid && r.overlays && r.overlays.grid) {
        const step = S.grid;
        r.overlays.grid.forEach((g) => {
          const major = Math.abs(g.value / (step * 2) - Math.round(g.value / (step * 2))) < 1e-6;
          poly(c, g.pts, { color: major ? C["grid-major"] : C.grid, width: major ? 1.3 : 0.8 });
          if (g.axis === "y" && major && g.pts.length) { const [x, y] = toS(g.pts[0]); label(c, x + 8, y, `${+g.value.toFixed(1)} m`, C["grid-major"]); }
        });
      }
      if (r.horizon && r.horizon.pts) {
        poly(c, r.horizon.pts, { color: C.hor, width: 1.5, dash: [8, 6] });
        const [x, y] = toS(r.horizon.pts[0]);
        label(c, Math.max(6, x + 40), clamp(y - 10, 12, S.sh - 12), T("cs_hor"), C.hor);
      }
      if (r.suggested_zone) poly(c, r.suggested_zone.image, { color: C.sugg, width: 1.5, dash: [6, 5], close: true });
      c.restore();
    }
    if (S.zone) {
      poly(c, S.zone, { color: C.zone, fill: alpha(C.zone, 0.12), close: true, width: 2 });
      S.zone.forEach((p, j) => handle(c, p, C.zone, null, { type: "zone", j }, 4));
    }
    if (!calib || S.showScene) sceneOverlay(c, !calib);
    if (calib) {
      methodOverlay(c, r);
      S.checks.forEach((ck, i) => seg2(c, ck, C.check, { type: "check", i }, checkLabel(i)));
      if (S.method === "auto" && S.auto && S.auto.ok) {
        (S.auto.auto.trajectories || []).forEach((tr) => poly(c, tr, { color: alpha(C.traj, 0.55), width: 1 }));
        const vp = S.auto.auto.vp1;
        if (vp) cross(c, toS(vp), C.hor);
      }
      if (S.ruler) {
        const rr = S.ruler.res;
        seg2(c, S.ruler, C.ruler, { type: "ruler" }, rr ? (rr.valid ? `${fx(rr.distance_m, 3)} ± ${fx(rr.sigma_m, 3)} m` : "—") : "…");
      }
    }
    drawDraft(c);
    hud(r);
    loupe();
  }

  // serveris saņem tikai pilnās kontroles (okSeg), tā "i" ir indekss šajā filtrētajā sarakstā
  function checkRes(r, i) {
    if (!r || !r.ok || !okSeg(S.checks[i])) return null;
    let k = -1;
    for (let j = 0; j <= i; j++) if (okSeg(S.checks[j])) k++;
    return (r.checks || []).find((e) => e.i === k) || null;
  }
  function checkLabel(i) {
    const ck = S.checks[i], r = curRes();
    const e = checkRes(r, i);
    const name = ck.label || `K${i + 1}`;
    if (!e) return `${name}: ${ck.dist_m ? fx(ck.dist_m, 2) + " m" : "?"}`;
    if (!e.valid) return `${name}: ∞`;
    return `${name}: ${fx(e.measured_m, 2)} / ${fx(e.dist_m, 2)} m (${e.err_pct >= 0 ? "+" : ""}${fx(e.err_pct, 2)} %)`;
  }

  function methodOverlay(c, r) {
    const C = S.cols;
    if (S.method === "points") {
      const diag = (r && r.ok && r.diagnostics && r.diagnostics.points) || [];
      const byI = {};
      diag.forEach((p) => { byI[p.i] = p; });
      if (S.showRes && r && r.ok && r.overlays) (r.overlays.residuals || []).forEach((v) => {
        const a = toS(v.from), b = toS(v.to);
        const k = S.resK;
        arrow(c, a, [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k], C.res, v.outlier ? 2.5 : 1.5);   // izlēcējs – biezāka bulta
      });
      S.inp.points.forEach((p, i) => {
        if (!p.img) return;
        const d = byI[i];
        const col = p.enabled === false ? C["grid-major"] : d && d.outlier ? C.res : C.pt;
        handle(c, p.img, col, p.label && p.label !== String(i + 1) ? `${i + 1} ${p.label}` : String(i + 1), { type: "point", i }, 5);
      });
    } else if (S.method === "lanes") {
      const L = S.inp.lanes;
      L.lines.forEach((ln, i) => {
        extLine(c, ln.pts, C.road);
        poly(c, ln.pts, { color: C.road, width: 2 });
        ln.pts.forEach((p, j) => handle(c, p, C.road, j === 0 ? String(i + 1) : null, { type: "lline", i, j }, 4));
      });
      L.refs.forEach((rf, i) => seg2(c, rf, C.ref, { type: "lref", i }, `${rf.dist_m ? fx(rf.dist_m, 2) + " m" : "?"}`));
      vpMark(c, r);
    } else if (S.method === "vanishing") {
      const V = S.inp.vanishing;
      V.road_lines.forEach((ln, i) => { extLine(c, ln.pts, C.road); poly(c, ln.pts, { color: C.road, width: 2 }); ln.pts.forEach((p, j) => handle(c, p, C.road, null, { type: "road", i, j }, 4)); });
      V.cross_lines.forEach((ln, i) => { extLine(c, ln.pts, C.cross); poly(c, ln.pts, { color: C.cross, width: 2 }); ln.pts.forEach((p, j) => handle(c, p, C.cross, null, { type: "cross", i, j }, 4)); });
      if (V.scale && V.scale.a) seg2(c, V.scale, C.ref, { type: "scale" }, V.scale.dist_m ? `${fx(V.scale.dist_m, 2)} m` : "?");
      vpMark(c, r);
    }
  }
  function vpMark(c, r) {
    if (!r || !r.ok || !r.diagnostics || !r.diagnostics.vp) return;
    const [x, y] = r.diagnostics.vp;
    cross(c, toS([x / S.W, y / S.H]), S.cols.hor);
  }

  function sceneOverlay(c, interactive) {
    const C = S.cols, sc = S.scene;
    const H = (p, col, o, r = 4) => { if (interactive) handle(c, p, col, null, o, r); };
    c.globalAlpha = interactive ? 1 : 0.55;
    (sc.lanes || []).forEach((l, i) => {
      const col = l.kind === "bus" ? C.bus : C.lane;
      poly(c, l.polygon, { color: col, fill: alpha(C.lane, 0.06), close: true, width: 2 });
      if (l.polygon && l.polygon[0]) { const [x, y] = toS(l.polygon[0]); label(c, x + 6, y - 6, T("cs_lane_n", { n: l.id || i + 1 }), col); }
      (l.polygon || []).forEach((p, j) => H(p, col, { type: "lane", i, j }));
      if (l.direction && l.direction.length === 2) {
        arrow(c, toS(l.direction[0]), toS(l.direction[1]), C.dir, 2.5);
        l.direction.forEach((p, j) => H(p, C.dir, { type: "ldir", i, j }));
      }
    });
    (sc.no_stopping_zones || []).forEach((z, i) => {
      poly(c, z.polygon, { color: C.nostop, fill: alpha(C.nostop, 0.16), close: true, width: 2 });
      (z.polygon || []).forEach((p, j) => H(p, C.nostop, { type: "nostop", i, j }));
    });
    if (sc.speed_lines) ["a", "b"].forEach((k) => {
      const s = sc.speed_lines[k];
      if (!s) return;
      poly(c, s, { color: C.loop, width: 2.5 });
      const [x, y] = toS(s[0]);
      label(c, x - 14, y, k.toUpperCase(), C.loop);
      s.forEach((p, j) => H(p, C.loop, { type: "loop", k, j }));
    });
    if (sc.stop_line) { poly(c, sc.stop_line, { color: C.stop, width: 3 }); sc.stop_line.forEach((p, j) => H(p, C.stop, { type: "stop", j })); }
    if (S.tl) {
      const a = toS(S.tl[0]), b = toS(S.tl[1]);
      c.strokeStyle = C.tl; c.lineWidth = 2; c.setLineDash([]);
      c.strokeRect(Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.abs(b[0] - a[0]), Math.abs(b[1] - a[1]));
      S.tl.forEach((p, j) => H(p, C.tl, { type: "tl", j }));
    }
    if (sc.approach_point) {
      const [x, y] = toS(sc.approach_point);
      c.fillStyle = C.dir; c.beginPath(); c.arc(x, y, 7, 0, 7); c.fill();
      H(sc.approach_point, C.dir, { type: "approach" }, 7);
    }
    c.globalAlpha = 1;
  }

  function drawDraft(c) {
    const d = S.draft;
    if (!d) return;
    const col = { line: S.cols.road, road: S.cols.road, cross: S.cols.cross, zone: S.cols.zone, nostop: S.cols.nostop, lane: S.cols.lane,
      check: S.cols.check, ref: S.cols.ref, scale: S.cols.ref, ruler: S.cols.ruler, loopA: S.cols.loop, loopB: S.cols.loop,
      stop: S.cols.stop, tl: S.cols.tl }[d.tool] || S.cols.pt;
    const pts = d.stage === 1 ? d.dir : d.pts;
    if (d.stage === 1) poly(c, d.pts, { color: col, fill: alpha(S.cols.label, 0.08), close: true, width: 2 });
    const all = S.mouse ? [...pts, S.mouse.n] : pts;
    poly(c, all, { color: d.stage === 1 ? S.cols.dir : col, width: 2, dash: [5, 4] });
    pts.forEach((p) => { const [x, y] = toS(p); c.fillStyle = col; c.beginPath(); c.arc(x, y, 4, 0, 7); c.fill(); });
  }

  // primitīvi
  function poly(c, pts, o) {
    if (!pts || pts.length < 2) return;
    c.beginPath();
    pts.forEach((p, i) => { const [x, y] = toS(p); if (i) c.lineTo(x, y); else c.moveTo(x, y); });
    if (o.close) c.closePath();
    if (o.fill) { c.fillStyle = o.fill; c.fill(); }
    if (o.width !== 0 && o.color) {
      c.setLineDash(o.dash || []);
      c.strokeStyle = S.cols.shadow; c.lineWidth = (o.width || 2) + 2; c.globalAlpha *= 0.5; c.stroke(); c.globalAlpha /= 0.5;
      c.strokeStyle = o.color; c.lineWidth = o.width || 2; c.stroke();
      c.setLineDash([]);
    }
  }
  // uzraksts: balts teksts uz --ov-label-bg; piederību rāda 3 px krāsaina mala kreisajā pusē
  function label(c, x, y, txt, col) {
    c.font = "600 13px 'Sofia Sans Condensed', 'Sofia Sans', sans-serif";
    const w = c.measureText(txt).width;
    c.fillStyle = S.cols["label-bg"];
    c.fillRect(x - 7, y - 13, w + 12, 18);
    if (col) { c.fillStyle = col; c.fillRect(x - 7, y - 13, 3, 18); }
    c.fillStyle = S.cols.label;
    c.fillText(txt, x, y);
  }
  function handle(c, p, col, txt, owner, r = 5) {
    if (!p) return;
    const [x, y] = toS(p);
    const sel = S.sel && sameOwner(S.sel.o, owner);
    c.beginPath(); c.arc(x, y, sel ? r + 3 : r, 0, 7);
    c.fillStyle = sel ? S.cols["pt-sel"] : col; c.fill();
    c.lineWidth = 1.5; c.strokeStyle = S.cols.shadow; c.stroke();
    if (sel) { c.beginPath(); c.moveTo(x - 12, y); c.lineTo(x + 12, y); c.moveTo(x, y - 12); c.lineTo(x, y + 12); c.strokeStyle = col; c.lineWidth = 1; c.stroke(); }
    if (txt) label(c, x + 8, y - 8, txt, col);
    S.handles.push({ x, y, p, o: owner });
  }
  function seg2(c, s, col, owner, txt) {
    if (!s || !s.a || !s.b) return;
    poly(c, [s.a, s.b], { color: col, width: 2 });
    handle(c, s.a, col, null, { ...owner, end: "a" }, 4);
    handle(c, s.b, col, null, { ...owner, end: "b" }, 4);
    if (txt) { const a = toS(s.a), b = toS(s.b); label(c, (a[0] + b[0]) / 2 + 8, (a[1] + b[1]) / 2, txt, col); }
  }
  function arrow(c, a, b, col, w) {
    const ang = Math.atan2(b[1] - a[1], b[0] - a[0]), L = Math.min(14, Math.hypot(b[0] - a[0], b[1] - a[1]) * 0.5);
    c.strokeStyle = col; c.lineWidth = w; c.setLineDash([]);
    c.beginPath(); c.moveTo(a[0], a[1]); c.lineTo(b[0], b[1]);
    c.moveTo(b[0], b[1]); c.lineTo(b[0] - L * Math.cos(ang - 0.45), b[1] - L * Math.sin(ang - 0.45));
    c.moveTo(b[0], b[1]); c.lineTo(b[0] - L * Math.cos(ang + 0.45), b[1] - L * Math.sin(ang + 0.45));
    c.stroke();
  }
  function cross(c, [x, y], col) {
    c.strokeStyle = col; c.lineWidth = 2; c.setLineDash([]);
    c.beginPath(); c.moveTo(x - 10, y - 10); c.lineTo(x + 10, y + 10); c.moveTo(x + 10, y - 10); c.lineTo(x - 10, y + 10); c.stroke();
  }
  function extLine(c, pts, col) {
    if (!pts || pts.length < 2) return;
    const a = toS(pts[0]), b = toS(pts[pts.length - 1]);
    const dx = b[0] - a[0], dy = b[1] - a[1], L = Math.hypot(dx, dy);
    if (L < 1) return;
    const k = 4 * Math.max(S.sw, S.sh) / L;
    c.setLineDash([3, 6]); c.strokeStyle = col; c.globalAlpha = 0.6; c.lineWidth = 1;
    c.beginPath(); c.moveTo(a[0] - dx * k, a[1] - dy * k); c.lineTo(b[0] + dx * k, b[1] + dy * k); c.stroke();
    c.globalAlpha = 1; c.setLineDash([]);
  }

  function hud(r) {
    const el = q("#csHud");
    if (!el) return;
    const parts = [`${Math.round(S.view.s * 100)}%`];
    if (S.mouse) {
      const [nx, ny] = S.mouse.n;
      parts.push(`x ${fx(nx * S.W, 1)} y ${fx(ny * S.H, 1)} px`);
      if (r && r.ok && r.homography) {
        const Hm = r.homography;
        const w = Hm[2][0] * nx + Hm[2][1] * ny + Hm[2][2];
        if (w > 0) parts.push(`X ${fx((Hm[0][0] * nx + Hm[0][1] * ny + Hm[0][2]) / w, 2)} Y ${fx((Hm[1][0] * nx + Hm[1][1] * ny + Hm[1][2]) / w, 2)} m`);
      }
    }
    if (S.mode === "calib" && S.showRes && S.method === "points") parts.push(T("cs_res_x", { k: S.resK }));
    el.innerHTML = parts.map((x) => `<span>${E(x)}</span>`).join("");
  }

  // lupa: 6× palielinājums no pilnas izšķirtspējas avota (iesaldēts kadrs vai tiešraides attēls)
  function loupe() {
    const lc = q("#csLoupe");
    const placing = S.tool !== "select" || S.drag;
    if (!S.loupe || !S.mouse || !placing || S.pan) { lc.hidden = true; return; }
    const src = S.bg !== "live" && S.stillCanvas ? S.stillCanvas : q("#csLive");
    const sw = src.naturalWidth || src.width, sh = src.naturalHeight || src.height;
    if (!sw || !sh) { lc.hidden = true; return; }
    const dpr = window.devicePixelRatio || 1, size = 176, Z = 6;
    if (lc.width !== size * dpr) { lc.width = size * dpr; lc.height = size * dpr; }
    const p = S.drag ? S.drag.h.p : S.mouse.n;
    const kx = sw / S.W, ky = sh / S.H;
    const cx = p[0] * S.W * kx, cy = p[1] * S.H * ky, half = size / Z / 2;
    const g = lc.getContext("2d");
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.imageSmoothingEnabled = false;
    g.fillStyle = S.cols.stage; g.fillRect(0, 0, size, size);
    try { g.drawImage(src, cx - half * kx, cy - half * ky, 2 * half * kx, 2 * half * ky, 0, 0, size, size); } catch { /* attēls vēl nav gatavs */ }
    g.strokeStyle = S.cols.pt; g.lineWidth = 1;
    g.beginPath(); g.moveTo(size / 2, 0); g.lineTo(size / 2, size / 2 - 6); g.moveTo(size / 2, size / 2 + 6); g.lineTo(size / 2, size);
    g.moveTo(0, size / 2); g.lineTo(size / 2 - 6, size / 2); g.moveTo(size / 2 + 6, size / 2); g.lineTo(size, size / 2); g.stroke();
    const [mx, my] = toS(p);
    let lx = mx + 28, ly = my - size - 28;
    if (lx + size > S.sw) lx = mx - size - 28;
    if (ly < 0) ly = my + 28;
    lc.style.left = `${lx}px`; lc.style.top = `${ly}px`;
    lc.hidden = false;
  }

  // ================================================================== piesaiste malām (sub-pikseļu)
  function pixelSource() {
    if (S.bg !== "live" && S.stillCanvas) return S.stillCanvas;
    const im = q("#csLive");
    if (!im.naturalWidth) return null;
    const c = S.tmpCanvas || (S.tmpCanvas = document.createElement("canvas"));
    c.width = im.naturalWidth; c.height = im.naturalHeight;
    try { c.getContext("2d").drawImage(im, 0, 0); } catch { return null; }
    return c;
  }
  function snapPx(n) {
    const src = pixelSource();
    if (!src) return n;
    const k = src.width / S.W, R = 5, size = 2 * R + 5;
    const cx = n[0] * S.W * k, cy = n[1] * S.H * k;
    const x0 = Math.round(cx) - R - 2, y0 = Math.round(cy) - R - 2;
    let data;
    try { data = src.getContext("2d").getImageData(x0, y0, size, size).data; } catch { return n; }
    const g = (x, y) => { const i = (y * size + x) * 4; return 0.299 * data[i] + 0.587 * data[i + 1] + 0.114 * data[i + 2]; };
    const M = new Float32Array(size * size);
    let best = 0, bx = 0, by = 0;
    for (let y = 1; y < size - 1; y++) for (let x = 1; x < size - 1; x++) {
      const gx = g(x + 1, y - 1) + 2 * g(x + 1, y) + g(x + 1, y + 1) - g(x - 1, y - 1) - 2 * g(x - 1, y) - g(x - 1, y + 1);
      const gy = g(x - 1, y + 1) + 2 * g(x, y + 1) + g(x + 1, y + 1) - g(x - 1, y - 1) - 2 * g(x, y - 1) - g(x + 1, y - 1);
      const m = Math.hypot(gx, gy);
      M[y * size + x] = m;
      const dx = x0 + x - cx, dy = y0 + y - cy;
      if (dx * dx + dy * dy <= R * R && m > best) { best = m; bx = x; by = y; }
    }
    if (best < 60 || bx < 2 || by < 2 || bx > size - 3 || by > size - 3) return n;
    const sub = (a, b, c2) => { const den = a - 2 * b + c2; return den < 0 ? clamp(0.5 * (a - c2) / den, -0.5, 0.5) : 0; };
    const ox = sub(M[by * size + bx - 1], M[by * size + bx], M[by * size + bx + 1]);
    const oy = sub(M[(by - 1) * size + bx], M[by * size + bx], M[(by + 1) * size + bx]);
    return rnd([(x0 + bx + ox) / k / S.W, (y0 + by + oy) / k / S.H]);
  }

  // ================================================================== peles un tastatūras notikumi
  const sameOwner = (a, b) => a && b && a.type === b.type && a.i === b.i && a.j === b.j && a.end === b.end && a.k === b.k;
  function hit(x, y) {
    let best = null, bd = 11;
    for (const h of S.handles) {
      const d = Math.hypot(h.x - x, h.y - y);
      if (d < bd || (d <= bd + 0.01 && S.sel && sameOwner(S.sel.o, h.o))) { bd = d; best = h; }
    }
    return best;
  }
  function selectOwner(o, p, center) {
    S.sel = { o, p };
    if (center && p) {
      const [x, y] = toS(p);
      if (x < 0 || y < 0 || x > S.sw || y > S.sh) { S.view.ox += S.sw / 2 - x; S.view.oy += S.sh / 2 - y; applyView(); }
    }
    qa('[data-row="point"]').forEach((tr) => tr.classList.toggle("cs-sel", o.type === "point" && +tr.dataset.i === o.i));
    draw();
  }
  const isScene = (o) => ["lane", "ldir", "nostop", "loop", "stop", "tl", "approach"].includes(o.type) || (o.type === "zone" && S.mode === "scene");

  function onDown(e) {
    const st = q("#csStage");
    st.focus({ preventScroll: true });
    const r = st.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
    S.down = { x, y, b: e.button, moved: false };
    if (e.button === 1 || e.button === 2 || (e.button === 0 && S.space)) {
      S.pan = { x, y, ox: S.view.ox, oy: S.view.oy };
      st.classList.add("cs-panning");
      st.setPointerCapture(e.pointerId);
      return;
    }
    if (e.button !== 0) return;
    const h = hit(x, y);
    if (h && S.tool === "select") {
      S.sel = { o: h.o, p: h.p };
      S.drag = { h, pre: snap(), moved: false };
      st.setPointerCapture(e.pointerId);
      selectOwner(h.o, h.p);
      return;
    }
    if (h && !S.draft) {
      // novietošanas rīkā: klikšķis novieto jaunu punktu, vilkšana (>3 px) pārvieto esošo
      S.maybe = { h, n: rnd(toN(x, y)) };
      st.setPointerCapture(e.pointerId);
      return;
    }
    if (S.tool === "select") {
      S.sel = null;
      S.pan = { x, y, ox: S.view.ox, oy: S.view.oy };
      st.classList.add("cs-panning");
      st.setPointerCapture(e.pointerId);
      draw();
      return;
    }
    place(rnd(toN(x, y)));
  }
  function onMove(e) {
    const r = q("#csStage").getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
    S.mouse = { x, y, n: toN(x, y) };
    if (S.down && Math.hypot(x - S.down.x, y - S.down.y) > 3) S.down.moved = true;
    if (S.pan) { S.view.ox = S.pan.ox + x - S.pan.x; S.view.oy = S.pan.oy + y - S.pan.y; S.userView = true; applyView(); return; }
    if (S.maybe && S.down && S.down.moved) {
      const h = S.maybe.h;
      S.maybe = null;
      S.drag = { h, pre: snap(), moved: false };
      selectOwner(h.o, h.p);
    }
    if (S.drag) {
      const n = toN(x, y);
      S.drag.h.p[0] = clamp(n[0], -0.5, 1.5);
      S.drag.h.p[1] = clamp(n[1], -0.5, 1.5);
      S.drag.moved = true;
    }
    draw();
  }
  function onUp(e) {
    const st = q("#csStage");
    try { st.releasePointerCapture(e.pointerId); } catch { /* ignore */ }
    if (S.pan) {
      S.pan = null; st.classList.remove("cs-panning");
      if (S.down && S.down.b === 2 && !S.down.moved && S.draft) { S.draft.pts.pop(); if (!S.draft.pts.length && S.draft.stage !== 1) S.draft = null; }
      S.down = null; draw(); return;
    }
    if (S.maybe) { const n = S.maybe.n; S.maybe = null; S.down = null; place(n); return; }
    if (S.drag) {
      const d = S.drag;
      S.drag = null;
      if (d.moved) {
        if (S.snap) { const s = snapPx(d.h.p); d.h.p[0] = s[0]; d.h.p[1] = s[1]; }
        d.h.p[0] = rnd(d.h.p)[0]; d.h.p[1] = rnd(d.h.p)[1];
        S.undo.push(d.pre); S.redo = [];
        if (d.h.o.type === "lline") sortLines();
        if (d.h.o.type === "ruler") { measureRuler(); draw(); }
        else changed(isScene(d.h.o));
      }
    }
    S.down = null;
    draw();
  }
  function onWheel(e) {
    e.preventDefault();
    const r = q("#csStage").getBoundingClientRect();
    zoomAt(Math.exp(-e.deltaY * (e.deltaMode === 1 ? 0.05 : 0.0015)), e.clientX - r.left, e.clientY - r.top);
  }

  function place(n) {
    const t = S.tool;
    if (S.snap && ["point", "check", "ref", "scale", "line", "road", "cross", "ruler"].includes(t)) n = snapPx(n);
    if (t === "point") {
      mut();
      S.inp.points.push({ img: n, world: [null, null], label: String(S.inp.points.length + 1) });
      const i = S.inp.points.length - 1;
      S.sel = { o: { type: "point", i }, p: S.inp.points[i].img };
      renderInputs();
      const el = q(`[data-f="pw"][data-i="${i}"][data-k="0"]`);
      if (el) el.focus();
      changed();
      return;
    }
    if (t === "approach") { mut(true); S.scene.approach_point = n; renderScene(); changed(true); return; }
    if (!S.draft) S.draft = { tool: t, pts: [], stage: 0 };
    if (S.draft.stage === 1) {
      S.draft.dir.push(n);
      if (S.draft.dir.length === 2) finishLane();
      draw();
      return;
    }
    S.draft.pts.push(n);
    if (NCLICK[t] && S.draft.pts.length >= NCLICK[t]) finishDraft();
    draw();
  }

  function finishDraft() {
    const d = S.draft;
    if (!d || d.stage === 1) return;
    const t = d.tool, pts = d.pts;
    if (POLY[t] && pts.length < POLY[t]) { toast(T("cs_need_pts", { n: POLY[t] })); return; }
    if (NCLICK[t] && pts.length < NCLICK[t]) return;
    S.draft = null;
    const sceneT = ["nostop", "lane", "loopA", "loopB", "stop", "tl"].includes(t) || (t === "zone" && S.mode === "scene");
    if (t === "ruler") { S.ruler = { a: pts[0], b: pts[1], res: null }; measureRuler(); renderTools(); draw(); return; }
    if (t === "lane") { S.draft = { tool: "lane", pts, stage: 1, dir: [] }; hint(); draw(); return; }
    mut(sceneT);
    const L = S.inp.lanes, V = S.inp.vanishing;
    let focus = null;
    switch (t) {
      case "check": S.checks.push({ a: pts[0], b: pts[1], dist_m: null, label: `K${S.checks.length + 1}` }); renderChecks(); focus = `[data-f="cd"][data-i="${S.checks.length - 1}"]`; break;
      case "ref": L.refs.push({ a: pts[0], b: pts[1], dist_m: null, measured: true }); renderInputs(); focus = `[data-f="rd"][data-i="${L.refs.length - 1}"]`; break;
      case "scale": V.scale = { a: pts[0], b: pts[1], dist_m: V.scale ? V.scale.dist_m : null }; V.scale_mode = "distance"; renderInputs(); focus = '[data-f="vsd"]'; break;
      case "line": L.lines.push({ pts }); sortLines(); while (L.widths.length < L.lines.length - 1) L.widths.push(L.widths.length ? L.widths[L.widths.length - 1] : null); renderInputs(); break;
      case "road": V.road_lines.push({ pts }); renderInputs(); break;
      case "cross": V.cross_lines.push({ pts }); renderInputs(); break;
      case "zone": S.zone = pts; if (S.mode === "scene") renderScene(); else renderZone(); break;
      case "nostop": S.scene.no_stopping_zones = [...(S.scene.no_stopping_zones || []), { polygon: pts, max_dwell_s: 30, name: T("cs_zone_n", { n: (S.scene.no_stopping_zones || []).length + 1 }) }]; renderScene(); break;
      case "loopA": case "loopB": S.scene.speed_lines = { ...(S.scene.speed_lines || {}), [t === "loopA" ? "a" : "b"]: pts }; renderScene(); break;
      case "stop": S.scene.stop_line = pts; renderScene(); break;
      case "tl": S.tl = pts; renderScene(); break;
      default: break;
    }
    changed(sceneT);
    if (focus) { const el = q(focus); if (el) el.focus(); }
    hint();
  }
  function finishLane() {
    const d = S.draft;
    S.draft = null;
    mut(true);
    const ids = (S.scene.lanes || []).map((l) => +l.id).filter(isFinite);
    S.scene.lanes = [...(S.scene.lanes || []), { id: String((ids.length ? Math.max(...ids) : 0) + 1), polygon: d.pts, direction: d.dir,
      kind: "normal", allowed_classes: ["bus"], allowed_plate_kinds: ["taxi"] }];
    renderScene();
    changed(true);
    hint();
  }
  function sortLines() {
    const L = S.inp.lanes;
    const xb = (ln) => {
      const a = ln.pts[0], b = ln.pts[ln.pts.length - 1];
      const dy = b[1] - a[1];
      return Math.abs(dy) < 1e-9 ? a[0] : a[0] + (1 - a[1]) * (b[0] - a[0]) / dy;
    };
    L.lines.sort((p, q2) => xb(p) - xb(q2));
  }

  function deleteSel() {
    const s = S.sel;
    if (!s) return;
    const o = s.o, sc = S.scene, L = S.inp.lanes, V = S.inp.vanishing;
    const scn = isScene(o);
    if (o.type === "ruler") { S.ruler = null; S.sel = null; renderTools(); draw(); return; }
    mut(scn);
    const rmV = (arr, j, min, removeAll) => { if (arr.length > min) arr.splice(j, 1); else removeAll(); };
    switch (o.type) {
      case "point": S.inp.points.splice(o.i, 1); renderInputs(); break;
      case "lline": rmV(L.lines[o.i].pts, o.j, 2, () => { L.lines.splice(o.i, 1); L.widths.splice(Math.min(o.i, L.widths.length - 1), 1); }); renderInputs(); break;
      case "lref": L.refs.splice(o.i, 1); renderInputs(); break;
      case "road": rmV(V.road_lines[o.i].pts, o.j, 2, () => V.road_lines.splice(o.i, 1)); renderInputs(); break;
      case "cross": rmV(V.cross_lines[o.i].pts, o.j, 2, () => V.cross_lines.splice(o.i, 1)); renderInputs(); break;
      case "scale": V.scale = null; renderInputs(); break;
      case "check": S.checks.splice(o.i, 1); renderChecks(); break;
      case "zone": rmV(S.zone, o.j, 3, () => { S.zone = null; }); renderZone(); break;
      case "lane": rmV(sc.lanes[o.i].polygon, o.j, 3, () => sc.lanes.splice(o.i, 1)); break;
      case "ldir": delete sc.lanes[o.i].direction; break;
      case "nostop": rmV(sc.no_stopping_zones[o.i].polygon, o.j, 3, () => sc.no_stopping_zones.splice(o.i, 1)); break;
      case "loop": delete sc.speed_lines[o.k]; break;
      case "stop": delete sc.stop_line; break;
      case "tl": S.tl = null; break;
      case "approach": delete sc.approach_point; break;
      default: break;
    }
    S.sel = null;
    if (scn && S.mode === "scene" && S.stab === "zones") renderScene();
    changed(scn);
  }

  function nudge(dx, dy) {
    const s = S.sel;
    if (!s || !s.p) return;
    if (!S.nudging) { S.undo.push(snap()); S.redo = []; S.nudging = true; }
    s.p[0] = rnd([s.p[0] + dx / S.W, 0])[0];
    s.p[1] = rnd([0, s.p[1] + dy / S.H])[1];
    clearTimeout(S.nudgeT);
    S.nudgeT = setTimeout(() => { if (!S) return; S.nudging = false; if (s.o.type === "ruler") measureRuler(); else changed(isScene(s.o)); }, 300);
    draw();
  }

  function onKey(e) {
    if (!root) return;
    if (document.querySelector("dialog[open]")) return;   // modālais dialogs (apstiprinājums) pats apstrādā taustiņus
    const tag = (e.target && e.target.tagName) || "";
    const typing = ["INPUT", "TEXTAREA", "SELECT"].includes(tag);
    const mod = e.ctrlKey || e.metaKey;
    if (e.key === "Escape") {
      e.preventDefault();
      if (typing) { e.target.blur(); return; }
      if (S.help) { toggleHelp(); return; }
      if (S.histOpen) { toggleHistory(false); return; }
      if (S.draft) { S.draft = null; hint(); draw(); return; }
      if (S.tool !== "select") { setTool("select"); return; }
      if (S.sel) { S.sel = null; draw(); return; }
      close(false);
      return;
    }
    if (typing) return;
    if (mod && (e.key === "z" || e.key === "Z")) { e.preventDefault(); if (e.shiftKey) redo(); else undo(); return; }
    if (mod && (e.key === "y" || e.key === "Y")) { e.preventDefault(); redo(); return; }
    if (mod) return;
    const step = e.shiftKey ? 10 : e.altKey ? 0.1 : 1;
    switch (e.key) {
      case "ArrowLeft": if (S.sel) { e.preventDefault(); nudge(-step, 0); } break;
      case "ArrowRight": if (S.sel) { e.preventDefault(); nudge(step, 0); } break;
      case "ArrowUp": if (S.sel) { e.preventDefault(); nudge(0, -step); } break;
      case "ArrowDown": if (S.sel) { e.preventDefault(); nudge(0, step); } break;
      case "Delete": case "Backspace": if (S.sel) { e.preventDefault(); deleteSel(); } else if (S.draft) { e.preventDefault(); S.draft.pts.pop(); draw(); } break;
      case "Enter": if (S.draft) { e.preventDefault(); finishDraft(); } break;
      case "f": case "F": fit(); break;
      case "0": oneToOne(); break;
      case "v": case "V": setTool("select"); break;
      case "+": case "=": zoomAt(1.4, S.sw / 2, S.sh / 2); break;
      case "-": case "_": zoomAt(1 / 1.4, S.sw / 2, S.sh / 2); break;
      case "g": case "G": { const seq = [0, 1, 2, 5, 10, 20], i = seq.indexOf(S.grid); S.grid = seq[(i + 1) % seq.length]; renderTop(); schedule(10); break; }
      case "l": case "L": S.loupe = !S.loupe; renderTop(); draw(); break;
      case "s": case "S": S.snap = !S.snap; renderTop(); break;
      case "r": case "R": S.showRes = !S.showRes; renderTop(); draw(); break;
      case "?": toggleHelp(); break;
      case " ": if (e.target === q("#csStage")) { e.preventDefault(); S.space = true; q("#csStage").classList.add("cs-pan"); } break;
      default:
        if (/^[1-9]$/.test(e.key) && !e.altKey) {
          const t = TOOLS[S.mode === "scene" ? "scene" : S.method][+e.key];
          if (t) { e.preventDefault(); setTool(t); }
        }
        break;
    }
  }
  function onKeyUp(e) {
    if (!root) return;
    if (e.key === " ") { S.space = false; q("#csStage").classList.remove("cs-pan"); }
  }

  // ================================================================== publiskā saskarne
  window.CalibStudio = { open: (cid) => { open(cid).catch((e) => toast(errText(e))); }, close: () => close(false) };
})();
