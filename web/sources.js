/* AI RADAR — kameras pievienošanas vednis ("pieslēdz jebkuru kameru minūtes laikā").
   Globālais objekts: SourcesUI = { openWizard(opts), describeSource(cam) }.
   opts: { cid?, cam?, type?, onSaved?(cid) }. Izmanto window.RADAR = { api, toast, t, esc, S, loadCameras }. */
(function () {
  "use strict";

  const TR = {
    lv: {
      src_title_new: "Pievienot kameru", src_title_edit: "Mainīt kameras avotu",
      src_step1: "Avots", src_step2: "Pieslēgšana", src_step3: "Pārbaude", src_step4: "Novietojums",
      src_back: "Atpakaļ", src_next: "Turpināt", src_save: "Saglabāt kameru", src_skip: "Saglabāt bez pārbaudes", src_close: "Aizvērt", src_steps: "Vedņa soļi", src_step_done: "pabeigts", src_primary: "galvenais", src_nest_saved: "Iestatījumi saglabāti",
      src_t_usb: "USB kamera", src_d_usb: "Tīmekļa kamera vai uztveršanas karte, kas pieslēgta šim datoram.",
      src_t_rtsp: "IP kamera (RTSP)", src_d_rtsp: "Hikvision, Dahua, Axis, Reolink u.c. – pēc ražotāja veidnes vai URL.",
      src_t_onvif: "ONVIF", src_d_onvif: "Automātiska kameru meklēšana tīklā un straumes profila izvēle.",
      src_t_nest: "Google Nest", src_d_nest: "Nest kameras caur Google Device Access (vai pārlūka loga uztveršanu).",
      src_t_phone: "Telefons", src_d_phone: "Viedtālruņa kamera – noskenējiet QR kodu, lietotne nav vajadzīga.",
      src_t_screen: "Ekrāns / logs", src_d_screen: "Jebkura programma vai pārlūka cilne uz šī datora.",
      src_t_file: "Video fails", src_d_file: "Ieraksts testēšanai, demonstrācijai vai pēcapstrādei.",
      src_t_other: "Cits / go2rtc", src_d_other: "MJPEG, JPEG momentuzņēmums, HLS, RTMP/SRT, go2rtc straume.",
      src_grade_ok: "Derīga pierādījumiem", src_grade_no: "Tikai statistikai",
      src_refresh: "Atjaunot", src_camera: "Kamera", src_resolution: "Izšķirtspēja", src_fps: "Kadri/s", src_auto: "automātiski",
      src_no_usb: "USB kameras netika atrastas. Pieslēdziet kameru un nospiediet “Atjaunot”.",
      src_brand: "Ražotājs", src_variant: "Straume", src_host: "IP adrese vai nosaukums", src_port: "Ports", src_channel: "Kanāls",
      src_user: "Lietotājs", src_pass: "Parole", src_token: "Straumes token", src_camid: "Kameras ID (GUID)",
      src_transport: "Transports", src_manual_url: "Vai ievadiet URL pats", src_url: "URL",
      src_v_main: "galvenā (pilna izšķirtspēja)", src_v_sub: "papildu (zema izšķirtspēja)",
      src_onvif_search: "Meklēt tīklā", src_onvif_connect: "Pieslēgties", src_onvif_found: "Atrastās ierīces",
      src_onvif_none: "ONVIF ierīces netika atrastas (multicast var būt bloķēts) – ievadiet adresi pats.",
      src_profile: "Profils", src_encoding: "Kodeks", src_pick_profile: "Izvēlieties straumes profilu.",
      src_nest_intro: "Google Nest kameras pieslēdz caur oficiālo Device Access API. Visas darbības Google kontā veicat jūs pats savā pārlūkā – AI RADAR saņem tikai atļauju skatīt kameru straumes.",
      src_nest_s1: "Reģistrējieties Google Device Access konsolē (vienreizēja maksa 5 USD).",
      src_nest_s2: "Google Cloud projektā ieslēdziet Smart Device Management API.",
      src_nest_s3: "Izveidojiet OAuth klientu (Web application) ar novirzīšanas URI:",
      src_nest_s4: "Device Access konsolē izveidojiet projektu ar šo OAuth client ID un nokopējiet Project ID.",
      src_nest_s5: "Ievadiet datus zemāk, saglabājiet un nospiediet “Savienot ar Google”.",
      src_nest_open: "Atvērt", src_client_id: "OAuth client ID", src_client_secret: "OAuth client secret",
      src_secret_saved: "saglabāts – atstājiet tukšu, lai nemainītu", src_project_id: "Device Access Project ID",
      src_nest_save: "Saglabāt datus", src_nest_connect: "Savienot ar Google", src_nest_paste: "Pēc piekrišanas pārlūks atvērs google.com adresi ar “code=”. Ielīmējiet visu adresi šeit:",
      src_nest_confirm: "Apstiprināt", src_nest_authorized: "Google konts savienots", src_nest_devices: "Ielādēt kameras",
      src_nest_none: "Kameras nav atrastas. Pārbaudiet, vai piekrišanas logā atzīmējāt kameras.",
      src_nest_webrtc: "Šī kamera straumē tikai WebRTC – nepieciešams go2rtc (bezmaksas, darbojas lokāli).",
      src_nest_alt: "Nav Device Access? Uztveriet Google Home logu pārlūkā", src_nest_forget: "Atvienot Google", src_nest_mode: "Atļaujas saņemšana", src_nest_mode_cb: "Automātiski uz šo datoru (localhost)", src_nest_mode_paste: "Ielīmēt kodu no google.com", src_nest_s3b: "Automātiskajam režīmam pievienojiet arī:", src_nest_waiting: "Gaida Google piekrišanu…",
      src_go2rtc: "go2rtc", src_go2rtc_install: "Lejupielādēt go2rtc", src_go2rtc_start: "Palaist", src_go2rtc_stop: "Apturēt",
      src_go2rtc_running: "darbojas", src_go2rtc_stopped: "apturēts", src_go2rtc_missing: "nav uzstādīts",
      src_phone_steps: "1. Pieslēdziet telefonu tam pašam Wi-Fi tīklam. 2. Noskenējiet QR kodu ar kameras lietotni. 3. Brīdinājumā par sertifikātu izvēlieties “Turpināt” (pašparakstīts sertifikāts). 4. Nospiediet “Sākt translāciju”.",
      src_phone_wait: "Gaida telefona pieslēgšanos…", src_phone_ok: "Telefons pieslēgts", src_phone_other: "Citas adreses",
      src_phone_fp: "Sertifikāta SHA-256", src_phone_nohttps: "HTTPS serveris (ports {p}) nedarbojas – telefona kamera bez HTTPS nav pieejama. Skatiet integrācijas piezīmi (run.py).",
      src_phone_tripod: "Ātruma mērīšanai telefonam jābūt nekustīgi nostiprinātam (statīvs vai turētājs).",
      src_copy: "Kopēt", src_copied: "Nokopēts",
      src_tab_window: "Programmas logs", src_tab_screen: "Viss ekrāns", src_filter: "Meklēt logu",
      src_window_title: "Loga virsraksta fragments", src_process: "Process", src_client_only: "Tikai loga saturs (bez rāmja)",
      src_monitor: "Monitors", src_all_monitors: "visi monitori", src_minimized: "minimizēts", src_private: "privāts – sīktēls netiek rādīts",
      src_screen_warn: "Ekrāna/loga uztveršana dod attēlošanas laiku, nevis kameras laiku – piemērota uzraudzībai un apmācībai, bet ne sodu ātruma mērījumiem.",
      src_chrome_tip: "Pārlūka logu neminimizējiet. Ja Chrome aizsegtā logā pārstāj zīmēt, palaidiet to ar --disable-backgrounding-occluded-windows --disable-features=CalculateNativeWinOcclusion",
      src_path: "Faila ceļš serverī", src_loop: "Atkārtot", src_realtime: "Reālā laika ātrumā",
      src_kind: "Veids", src_k_mjpeg: "MJPEG straume (HTTP)", src_k_http_snapshot: "JPEG momentuzņēmums (HTTP)", src_k_hls: "HLS (.m3u8)",
      src_k_http: "HTTP / RTMP / SRT video straume", src_k_go2rtc: "go2rtc straume", src_auth: "Autentifikācija",
      src_g_name: "Straumes nosaukums", src_g_src: "go2rtc avots (piem. rtsp://…, onvif://…, tapo://…, homekit://…)",
      src_testing: "Pārbauda savienojumu…", src_retest: "Pārbaudīt vēlreiz", src_first_frame: "Pirmais kadrs",
      src_backend: "Dzinējs", src_timing: "Laika zīmes", src_ok: "Savienojums darbojas",
      src_timing_media: "faila laiks", src_timing_pts: "straumes PTS", src_timing_capture: "uzņemšanas brīdis",
      src_timing_sender_clock: "telefona pulkstenis", src_timing_display: "ekrāna attēlošana", src_timing_arrival: "saņemšanas brīdis",
      src_crop_hint: "Velciet ar peli pār attēlu, lai izgrieztu daļu (piem. tikai video laukumu).", src_crop_reset: "Atcelt izgriešanu",
      src_name: "Nosaukums", src_id: "ID", src_lat: "Platums", src_lon: "Garums", src_road: "Ceļš / iela", src_km: "km",
      src_dir: "Virziens", src_zone: "Zona", src_posted: "Atļautais ātrums (zīme), km/h", src_rules: "Kontrolējamie pārkāpumi",
      src_enabled: "Ieslēgta", src_z_urban: "Apdzīvota vieta (50)", src_z_residential_zone: "Dzīvojamā zona (20)",
      src_z_rural_paved: "Ārpus apdzīvotām vietām, asfalts (90)", src_z_rural_gravel: "Grants ceļš (80)", src_z_motorway: "Automaģistrāle (120/110)",
      src_r_speeding: "Ātruma pārsniegšana", src_r_wrong_way: "Braukšana pretējā virzienā", src_r_stopped_vehicle: "Apstājies transportlīdzeklis",
      src_r_red_light: "Sarkanā gaisma", src_r_bus_lane: "Sabiedriskā transporta josla", src_r_registry_checks: "Reģistra pārbaudes (OCTA/TA)",
      src_grade_warn: "Šis avots nav piemērots sodu ātruma mērījumiem – ātruma kontrole pēc noklusējuma izslēgta.",
      src_saved: "Kamera saglabāta", src_err_id: "ID drīkst saturēt tikai burtus, ciparus, “_” un “-”.", src_err_exists: "Kamera ar šo ID jau eksistē.",
      src_err_required: "Aizpildiet obligātos laukus.", src_calib_next: "Pēc saglabāšanas kalibrējiet kameru (4 punkti uz ceļa).",
      src_qs_next: "Pēc saglabāšanas atvērsies ātrā iestatīšana: vieta, ātruma zona un automātiskā kalibrācija.",
      src_lbl_file: "Fails", src_lbl_phone: "Telefons", src_lbl_screen: "Ekrāns", src_lbl_window: "Logs"
    },
    ru: {
      src_title_new: "Добавить камеру", src_title_edit: "Изменить источник камеры",
      src_step1: "Источник", src_step2: "Подключение", src_step3: "Проверка", src_step4: "Размещение",
      src_back: "Назад", src_next: "Далее", src_save: "Сохранить камеру", src_skip: "Сохранить без проверки", src_close: "Закрыть", src_steps: "Шаги мастера", src_step_done: "пройден", src_primary: "основной", src_nest_saved: "Настройки сохранены",
      src_t_usb: "USB-камера", src_d_usb: "Веб-камера или карта захвата, подключённая к этому компьютеру.",
      src_t_rtsp: "IP-камера (RTSP)", src_d_rtsp: "Hikvision, Dahua, Axis, Reolink и др. – по шаблону производителя или URL.",
      src_t_onvif: "ONVIF", src_d_onvif: "Автоматический поиск камер в сети и выбор профиля потока.",
      src_t_nest: "Google Nest", src_d_nest: "Камеры Nest через Google Device Access (или захват окна браузера).",
      src_t_phone: "Телефон", src_d_phone: "Камера смартфона – отсканируйте QR-код, приложение не нужно.",
      src_t_screen: "Экран / окно", src_d_screen: "Любая программа или вкладка браузера на этом компьютере.",
      src_t_file: "Видеофайл", src_d_file: "Запись для тестирования, демонстрации или постобработки.",
      src_t_other: "Другое / go2rtc", src_d_other: "MJPEG, JPEG-снимок, HLS, RTMP/SRT, поток go2rtc.",
      src_grade_ok: "Пригодна для доказательств", src_grade_no: "Только статистика",
      src_refresh: "Обновить", src_camera: "Камера", src_resolution: "Разрешение", src_fps: "Кадр/с", src_auto: "авто",
      src_no_usb: "USB-камеры не найдены. Подключите камеру и нажмите «Обновить».",
      src_brand: "Производитель", src_variant: "Поток", src_host: "IP-адрес или имя", src_port: "Порт", src_channel: "Канал",
      src_user: "Пользователь", src_pass: "Пароль", src_token: "Токен потока", src_camid: "ID камеры (GUID)",
      src_transport: "Транспорт", src_manual_url: "Или введите URL вручную", src_url: "URL",
      src_v_main: "основной (полное разрешение)", src_v_sub: "дополнительный (низкое разрешение)",
      src_onvif_search: "Искать в сети", src_onvif_connect: "Подключиться", src_onvif_found: "Найденные устройства",
      src_onvif_none: "Устройства ONVIF не найдены (multicast может быть заблокирован) – введите адрес вручную.",
      src_profile: "Профиль", src_encoding: "Кодек", src_pick_profile: "Выберите профиль потока.",
      src_nest_intro: "Камеры Google Nest подключаются через официальный API Device Access. Все действия в аккаунте Google вы выполняете сами в своём браузере – AI RADAR получает только разрешение на просмотр потоков камер.",
      src_nest_s1: "Зарегистрируйтесь в консоли Google Device Access (единоразово 5 USD).",
      src_nest_s2: "В проекте Google Cloud включите Smart Device Management API.",
      src_nest_s3: "Создайте OAuth-клиент (Web application) с URI перенаправления:",
      src_nest_s4: "В консоли Device Access создайте проект с этим OAuth client ID и скопируйте Project ID.",
      src_nest_s5: "Введите данные ниже, сохраните и нажмите «Подключить Google».",
      src_nest_open: "Открыть", src_client_id: "OAuth client ID", src_client_secret: "OAuth client secret",
      src_secret_saved: "сохранён – оставьте пустым, чтобы не менять", src_project_id: "Device Access Project ID",
      src_nest_save: "Сохранить данные", src_nest_connect: "Подключить Google", src_nest_paste: "После согласия браузер откроет адрес google.com с «code=». Вставьте весь адрес сюда:",
      src_nest_confirm: "Подтвердить", src_nest_authorized: "Аккаунт Google подключён", src_nest_devices: "Загрузить камеры",
      src_nest_none: "Камеры не найдены. Проверьте, отметили ли вы камеры в окне согласия.",
      src_nest_webrtc: "Эта камера передаёт только WebRTC – нужен go2rtc (бесплатный, работает локально).",
      src_nest_alt: "Нет Device Access? Захватите окно Google Home в браузере", src_nest_forget: "Отключить Google", src_nest_mode: "Получение разрешения", src_nest_mode_cb: "Автоматически на этот компьютер (localhost)", src_nest_mode_paste: "Вставить код с google.com", src_nest_s3b: "Для автоматического режима добавьте также:", src_nest_waiting: "Ожидание согласия Google…",
      src_go2rtc: "go2rtc", src_go2rtc_install: "Скачать go2rtc", src_go2rtc_start: "Запустить", src_go2rtc_stop: "Остановить",
      src_go2rtc_running: "работает", src_go2rtc_stopped: "остановлен", src_go2rtc_missing: "не установлен",
      src_phone_steps: "1. Подключите телефон к той же сети Wi-Fi. 2. Отсканируйте QR-код камерой. 3. В предупреждении о сертификате выберите «Продолжить» (самоподписанный сертификат). 4. Нажмите «Начать трансляцию».",
      src_phone_wait: "Ожидание подключения телефона…", src_phone_ok: "Телефон подключён", src_phone_other: "Другие адреса",
      src_phone_fp: "SHA-256 сертификата", src_phone_nohttps: "HTTPS-сервер (порт {p}) не работает – камера телефона без HTTPS недоступна. См. заметку по интеграции (run.py).",
      src_phone_tripod: "Для измерения скорости телефон должен быть неподвижно закреплён (штатив или держатель).",
      src_copy: "Копировать", src_copied: "Скопировано",
      src_tab_window: "Окно программы", src_tab_screen: "Весь экран", src_filter: "Поиск окна",
      src_window_title: "Фрагмент заголовка окна", src_process: "Процесс", src_client_only: "Только содержимое окна (без рамки)",
      src_monitor: "Монитор", src_all_monitors: "все мониторы", src_minimized: "свёрнуто", src_private: "приватное – миниатюра не показывается",
      src_screen_warn: "Захват экрана/окна даёт время отображения, а не время камеры – подходит для наблюдения и обучения, но не для штрафных измерений скорости.",
      src_chrome_tip: "Не сворачивайте окно браузера. Если Chrome перестаёт рисовать перекрытое окно, запустите его с --disable-backgrounding-occluded-windows --disable-features=CalculateNativeWinOcclusion",
      src_path: "Путь к файлу на сервере", src_loop: "Повторять", src_realtime: "В реальном времени",
      src_kind: "Тип", src_k_mjpeg: "Поток MJPEG (HTTP)", src_k_http_snapshot: "JPEG-снимок (HTTP)", src_k_hls: "HLS (.m3u8)",
      src_k_http: "Видеопоток HTTP / RTMP / SRT", src_k_go2rtc: "Поток go2rtc", src_auth: "Аутентификация",
      src_g_name: "Имя потока", src_g_src: "Источник go2rtc (напр. rtsp://…, onvif://…, tapo://…, homekit://…)",
      src_testing: "Проверка соединения…", src_retest: "Проверить снова", src_first_frame: "Первый кадр",
      src_backend: "Движок", src_timing: "Метки времени", src_ok: "Соединение работает",
      src_timing_media: "время файла", src_timing_pts: "PTS потока", src_timing_capture: "момент съёмки",
      src_timing_sender_clock: "часы телефона", src_timing_display: "отображение экрана", src_timing_arrival: "момент получения",
      src_crop_hint: "Проведите мышью по изображению, чтобы вырезать часть (например, только область видео).", src_crop_reset: "Отменить обрезку",
      src_name: "Название", src_id: "ID", src_lat: "Широта", src_lon: "Долгота", src_road: "Дорога / улица", src_km: "км",
      src_dir: "Направление", src_zone: "Зона", src_posted: "Разрешённая скорость (знак), км/ч", src_rules: "Контролируемые нарушения",
      src_enabled: "Включена", src_z_urban: "Населённый пункт (50)", src_z_residential_zone: "Жилая зона (20)",
      src_z_rural_paved: "Вне населённых пунктов, асфальт (90)", src_z_rural_gravel: "Гравийная дорога (80)", src_z_motorway: "Автомагистраль (120/110)",
      src_r_speeding: "Превышение скорости", src_r_wrong_way: "Движение во встречном направлении", src_r_stopped_vehicle: "Остановившееся ТС",
      src_r_red_light: "Красный свет", src_r_bus_lane: "Полоса общественного транспорта", src_r_registry_checks: "Проверки по реестрам (ОСАГО/ТО)",
      src_grade_warn: "Этот источник не подходит для штрафных измерений скорости – контроль скорости по умолчанию выключен.",
      src_saved: "Камера сохранена", src_err_id: "ID может содержать только буквы, цифры, «_» и «-».", src_err_exists: "Камера с таким ID уже существует.",
      src_err_required: "Заполните обязательные поля.", src_calib_next: "После сохранения откалибруйте камеру (4 точки на дороге).",
      src_qs_next: "После сохранения откроется быстрая настройка: место, скоростная зона и автоматическая калибровка.",
      src_lbl_file: "Файл", src_lbl_phone: "Телефон", src_lbl_screen: "Экран", src_lbl_window: "Окно"
    },
    en: {
      src_title_new: "Add camera", src_title_edit: "Change camera source",
      src_step1: "Source", src_step2: "Connect", src_step3: "Test", src_step4: "Placement",
      src_back: "Back", src_next: "Next", src_save: "Save camera", src_skip: "Save without testing", src_close: "Close", src_steps: "Wizard steps", src_step_done: "done", src_primary: "primary", src_nest_saved: "Settings saved",
      src_t_usb: "USB camera", src_d_usb: "Webcam or capture card connected to this computer.",
      src_t_rtsp: "IP camera (RTSP)", src_d_rtsp: "Hikvision, Dahua, Axis, Reolink and more – by vendor template or URL.",
      src_t_onvif: "ONVIF", src_d_onvif: "Automatic network discovery and stream profile selection.",
      src_t_nest: "Google Nest", src_d_nest: "Nest cameras via Google Device Access (or browser window capture).",
      src_t_phone: "Phone", src_d_phone: "Smartphone camera – scan a QR code, no app needed.",
      src_t_screen: "Screen / window", src_d_screen: "Any application or browser tab on this computer.",
      src_t_file: "Video file", src_d_file: "A recording for testing, demos or post-processing.",
      src_t_other: "Other / go2rtc", src_d_other: "MJPEG, JPEG snapshot, HLS, RTMP/SRT, go2rtc stream.",
      src_grade_ok: "Evidence-grade", src_grade_no: "Statistics only",
      src_refresh: "Refresh", src_camera: "Camera", src_resolution: "Resolution", src_fps: "Frames/s", src_auto: "auto",
      src_no_usb: "No USB cameras found. Connect a camera and press “Refresh”.",
      src_brand: "Vendor", src_variant: "Stream", src_host: "IP address or hostname", src_port: "Port", src_channel: "Channel",
      src_user: "Username", src_pass: "Password", src_token: "Stream token", src_camid: "Camera ID (GUID)",
      src_transport: "Transport", src_manual_url: "Or enter the URL yourself", src_url: "URL",
      src_v_main: "main (full resolution)", src_v_sub: "sub (low resolution)",
      src_onvif_search: "Search network", src_onvif_connect: "Connect", src_onvif_found: "Devices found",
      src_onvif_none: "No ONVIF devices found (multicast may be blocked) – enter the address yourself.",
      src_profile: "Profile", src_encoding: "Codec", src_pick_profile: "Choose a stream profile.",
      src_nest_intro: "Google Nest cameras connect through the official Device Access API. You do every Google account step yourself in your browser – AI RADAR only receives permission to view camera streams.",
      src_nest_s1: "Register in the Google Device Access console (one-time USD 5 fee).",
      src_nest_s2: "Enable the Smart Device Management API in a Google Cloud project.",
      src_nest_s3: "Create an OAuth client (Web application) with the redirect URI:",
      src_nest_s4: "In the Device Access console create a project with this OAuth client ID and copy the Project ID.",
      src_nest_s5: "Enter the details below, save and press “Connect Google”.",
      src_nest_open: "Open", src_client_id: "OAuth client ID", src_client_secret: "OAuth client secret",
      src_secret_saved: "saved – leave empty to keep", src_project_id: "Device Access Project ID",
      src_nest_save: "Save details", src_nest_connect: "Connect Google", src_nest_paste: "After consent the browser opens a google.com address with “code=”. Paste the whole address here:",
      src_nest_confirm: "Confirm", src_nest_authorized: "Google account connected", src_nest_devices: "Load cameras",
      src_nest_none: "No cameras found. Check that you selected the cameras in the consent screen.",
      src_nest_webrtc: "This camera streams WebRTC only – go2rtc is required (free, runs locally).",
      src_nest_alt: "No Device Access? Capture the Google Home window in a browser", src_nest_forget: "Disconnect Google", src_nest_mode: "Authorization", src_nest_mode_cb: "Automatically to this computer (localhost)", src_nest_mode_paste: "Paste the code from google.com", src_nest_s3b: "For the automatic mode also add:", src_nest_waiting: "Waiting for Google consent…",
      src_go2rtc: "go2rtc", src_go2rtc_install: "Download go2rtc", src_go2rtc_start: "Start", src_go2rtc_stop: "Stop",
      src_go2rtc_running: "running", src_go2rtc_stopped: "stopped", src_go2rtc_missing: "not installed",
      src_phone_steps: "1. Connect the phone to the same Wi-Fi. 2. Scan the QR code with the camera app. 3. In the certificate warning choose “Continue” (self-signed certificate). 4. Press “Start streaming”.",
      src_phone_wait: "Waiting for the phone…", src_phone_ok: "Phone connected", src_phone_other: "Other addresses",
      src_phone_fp: "Certificate SHA-256", src_phone_nohttps: "The HTTPS server (port {p}) is not running – the phone camera needs HTTPS. See the integration note (run.py).",
      src_phone_tripod: "For speed measurement the phone must be mounted rigidly (tripod or holder).",
      src_copy: "Copy", src_copied: "Copied",
      src_tab_window: "Application window", src_tab_screen: "Whole screen", src_filter: "Find window",
      src_window_title: "Window title fragment", src_process: "Process", src_client_only: "Window content only (no frame)",
      src_monitor: "Monitor", src_all_monitors: "all monitors", src_minimized: "minimized", src_private: "private – no thumbnail",
      src_screen_warn: "Screen/window capture gives display time, not camera time – fine for monitoring and training, not for enforcement speed measurement.",
      src_chrome_tip: "Do not minimize the browser window. If Chrome stops painting an occluded window, start it with --disable-backgrounding-occluded-windows --disable-features=CalculateNativeWinOcclusion",
      src_path: "File path on the server", src_loop: "Loop", src_realtime: "Real-time speed",
      src_kind: "Kind", src_k_mjpeg: "MJPEG stream (HTTP)", src_k_http_snapshot: "JPEG snapshot (HTTP)", src_k_hls: "HLS (.m3u8)",
      src_k_http: "HTTP / RTMP / SRT video stream", src_k_go2rtc: "go2rtc stream", src_auth: "Authentication",
      src_g_name: "Stream name", src_g_src: "go2rtc source (e.g. rtsp://…, onvif://…, tapo://…, homekit://…)",
      src_testing: "Testing connection…", src_retest: "Test again", src_first_frame: "First frame",
      src_backend: "Backend", src_timing: "Timestamps", src_ok: "Connection works",
      src_timing_media: "file time", src_timing_pts: "stream PTS", src_timing_capture: "capture moment",
      src_timing_sender_clock: "phone clock", src_timing_display: "screen display", src_timing_arrival: "arrival time",
      src_crop_hint: "Drag over the image to crop a part of it (e.g. only the video area).", src_crop_reset: "Reset crop",
      src_name: "Name", src_id: "ID", src_lat: "Latitude", src_lon: "Longitude", src_road: "Road / street", src_km: "km",
      src_dir: "Direction", src_zone: "Zone", src_posted: "Posted limit (sign), km/h", src_rules: "Violations to detect",
      src_enabled: "Enabled", src_z_urban: "Built-up area (50)", src_z_residential_zone: "Residential zone (20)",
      src_z_rural_paved: "Outside built-up areas, paved (90)", src_z_rural_gravel: "Gravel road (80)", src_z_motorway: "Motorway (120/110)",
      src_r_speeding: "Speeding", src_r_wrong_way: "Wrong-way driving", src_r_stopped_vehicle: "Stopped vehicle",
      src_r_red_light: "Red light", src_r_bus_lane: "Public transport lane", src_r_registry_checks: "Registry checks (MTPL/inspection)",
      src_grade_warn: "This source is not suitable for enforcement speed measurement – speed enforcement is off by default.",
      src_saved: "Camera saved", src_err_id: "ID may contain only letters, digits, “_” and “-”.", src_err_exists: "A camera with this ID already exists.",
      src_err_required: "Fill in the required fields.", src_calib_next: "After saving, calibrate the camera (4 points on the road).",
      src_qs_next: "After saving, Quick setup opens: location, speed zone and automatic calibration.",
      src_lbl_file: "File", src_lbl_phone: "Phone", src_lbl_screen: "Screen", src_lbl_window: "Window"
    }
  };
  const I = window.I18N || (window.I18N = { lv: {}, ru: {}, en: {} });
  ["lv", "ru", "en"].forEach((l) => { I[l] = I[l] || {}; Object.assign(I[l], TR[l]); });

  const R = () => window.RADAR || {};
  const t = (k) => (R().t ? R().t(k) : (I.lv[k] || k));
  const esc = (s) => (R().esc ? R().esc(s) : String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])));
  const api = (p, o) => R().api(p, o);
  const send = (method, body) => ({ method, body: JSON.stringify(body) });
  const enc = encodeURIComponent;
  // jaunai kamerai app.js pēc saglabāšanas atver ātro iestatīšanu, ja modulis un /api/autosetup/ ir pieejami
  const qsNext = () => !!window.QuickSetupUI && [...((R().S || {}).caps || [])].some((x) => String(x).startsWith("/api/autosetup/"));
  const CID_RE = /^[A-Za-z0-9_-]{1,64}$/;
  const maskUrl = (u) => String(u || "").replace(/(\/\/[^\/@:\s]*):[^\s\/?#]*@/, "$1:***@").replace(/([?&](?:auth|token|key|password|sig)=)[^&#\s]+/gi, "$1***");

  const ICON = {
    usb: '<path d="M9 2h6v5h1.5a1.5 1.5 0 0 1 1.5 1.5V15a6 6 0 0 1-12 0V8.5A1.5 1.5 0 0 1 7.5 7H9zm1.5 1.5v3.5h3V3.5zM11 12h2v6h-2z"/>',
    rtsp: '<path d="M3 7a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1.5l4-2.5v12l-4-2.5V17a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zm5 2.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5z"/>',
    onvif: '<path d="M12 3a9 9 0 0 1 9 9h-2a7 7 0 0 0-7-7zm0 4a5 5 0 0 1 5 5h-2a3 3 0 0 0-3-3zM5 12a3 3 0 1 1 0 .01zM12 13a1.5 1.5 0 1 1 0 .01zM3 19h18v2H3z"/>',
    nest: '<path d="M12 3l9 7.5-1.3 1.5L18 10.6V20H6v-9.4L4.3 12 3 10.5zm0 6a3 3 0 1 0 0 6 3 3 0 0 0 0-6z"/>',
    phone: '<path d="M7 2h10a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2zm0 3v13h10V5zm4 14.5h2v1h-2z"/>',
    screen: '<path d="M3 4h18a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1h-7v2h3v2H7v-2h3v-2H3a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1zm1 2v9h16V6z"/>',
    file: '<path d="M6 2h8l5 5v14a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1zm7 1.5V8h4.5zM9 12v6l5-3z"/>',
    other: '<path d="M4 5h16v2H4zm0 6h16v2H4zm0 6h10v2H4zm13 0h3v2h-3z"/>'
  };
  const TYPES = [
    { id: "usb", grade: true }, { id: "rtsp", grade: true }, { id: "onvif", grade: true }, { id: "nest", grade: true },
    { id: "phone", grade: true }, { id: "screen", grade: false }, { id: "file", grade: true }, { id: "other", grade: null }
  ];
  const ZONES = { urban: 50, residential_zone: 20, rural_paved: 90, rural_gravel: 80, motorway: 120 };
  const RULES = ["speeding", "wrong_way", "stopped_vehicle", "red_light", "bus_lane", "registry_checks"];
  const NEST_LINKS = ["https://console.nest.google.com/device-access",
    "https://console.cloud.google.com/apis/library/smartdevicemanagement.googleapis.com",
    "https://console.cloud.google.com/apis/credentials", "https://console.nest.google.com/device-access/project-list"];

  let W = null;   // aktīvā vedņa stāvoklis

  /* ---------------------------------------------------------------- palīgi */
  function el(html) { const d = document.createElement("div"); d.innerHTML = html.trim(); return d.firstElementChild; }
  function q(s) { return W && W.root.querySelector(s); }
  function qa(s) { return W ? [...W.root.querySelectorAll(s)] : []; }
  function val(s) { const e = q(s); return e ? String(e.value || "").trim() : ""; }
  function svg(name) { return `<svg viewBox="0 0 24 24" aria-hidden="true">${ICON[name] || ICON.other}</svg>`; }
  function ico(name, cls) { return `<svg class="i ${cls || ""}" aria-hidden="true"><use href="/static/icons.svg#i-${name}"/></svg>`; }
  function shp(kind, tone, o) { return R().shape ? R().shape(kind, tone, o || {}) : ""; }
  // ziņa kājenē: kļūda = trijstūris, veiksme = aplis ar ķeksīti (statuss nekad tikai ar krāsu)
  function setMsg(m, bad, ok) {
    const e = q(".srcw-msg");
    if (!e) return;
    e.classList.toggle("srcw-bad", !!bad);
    e.classList.toggle("srcw-good", !bad && !!ok);
    e.innerHTML = m ? `${bad ? shp("tri", "high") : ok ? shp("circ-check", "ok", { filled: false }) : ""}<span>${esc(m)}</span>` : "";
  }
  function every(fn, ms) { const id = setInterval(fn, ms); W.timers.push(id); return id; }
  function stopTimers() { if (W) { W.timers.forEach(clearInterval); W.timers = []; } }
  function field(label, inner, cls) { return `<label class="srcw-field ${cls || ""}"><span>${esc(label)}</span>${inner}</label>`; }
  function input(id, value, attrs) { return `<input id="${id}" value="${esc(value ?? "")}" ${attrs || ""}>`; }
  function gradeBadge(g) {
    if (g === null || g === undefined) return "";
    return `<span class="chip ${g ? "chip--ok" : "chip--off"} srcw-grade">${g ? shp("circ-check", "ok") : shp("circ-slash", "off")}${esc(t(g ? "src_grade_ok" : "src_grade_no"))}</span>`;
  }
  function copyBtn(text) { return `<button type="button" class="btn small srcw-copy" data-copy="${esc(text)}">${esc(t("src_copy"))}</button>`; }
  function bindCopy(root) {
    root.querySelectorAll("[data-copy]").forEach((b) => b.onclick = async () => {
      try { await navigator.clipboard.writeText(b.dataset.copy); b.textContent = t("src_copied"); } catch { /* nav atļauts */ }
    });
  }

  function typeOfSource(src) {
    if (src && typeof src === "object") {
      const m = { rtsp: "rtsp", onvif: "onvif", nest: "nest", phone: "phone", usb: "usb", file: "file", screen: "screen", window: "screen" };
      return m[src.type] || "other";
    }
    const s = String(src ?? "");
    if (/^\d+$/.test(s)) return "usb";
    if (/^rtsps?:\/\//i.test(s)) return "rtsp";
    if (/^(https?|rtmps?|srt):\/\//i.test(s)) return "other";
    return s ? "file" : null;
  }
  function specFromLegacy(src) {
    if (src && typeof src === "object") return { ...src };
    const s = String(src ?? "");
    if (/^\d+$/.test(s)) return { type: "usb", index: Number(s) };
    if (/^rtsps?:\/\//i.test(s)) return { type: "rtsp", url: s };
    if (/\.m3u8(\?|$)/i.test(s)) return { type: "hls", url: s };
    if (/^(https?|rtmps?|srt):\/\//i.test(s)) return { type: /mjpe?g|video\.cgi|faststream/i.test(s) ? "mjpeg" : "http", url: s };
    return s ? { type: "file", path: s } : {};
  }

  /* ---------------------------------------------------------------- publiskais: apraksts tabulai */
  function describeSource(cam) {
    const src = cam && cam.source !== undefined ? cam.source : cam;
    const s = specFromLegacy(src);
    const host = (u) => { try { const x = new URL(String(u).replace(/^rtsps?:/i, "http:").replace(/^(rtmps?|srt):/i, "http:")); return x.hostname + (x.port ? ":" + x.port : ""); } catch { return maskUrl(u).slice(0, 40); } };
    switch (s.type) {
      case "usb": return `USB: ${s.name || "#" + (s.index ?? 0)}`;
      case "rtsp": return `RTSP: ${host(s.url)}`;
      case "onvif": return `ONVIF: ${s.host || ""}`;
      case "nest": return `Google Nest: ${s.name || String(s.device || "").split("/").pop().slice(0, 10)}`;
      case "phone": return `${t("src_lbl_phone")}: ${s.channel || cam.id || ""}`;
      case "screen": return `${t("src_lbl_screen")} ${s.monitor ?? 1}`;
      case "window": return `${t("src_lbl_window")}: ${s.title || ""}`;
      case "file": return `${t("src_lbl_file")}: ${String(s.path || "").split(/[\\/]/).pop()}`;
      case "go2rtc": return `go2rtc: ${s.stream || ""}`;
      case "mjpeg": case "http_snapshot": case "hls": case "http": return `${s.type.toUpperCase()}: ${host(s.url)}`;
      default: return maskUrl(String(src ?? ""));
    }
  }

  /* ---------------------------------------------------------------- karkass */
  async function openWizard(opts) {
    opts = opts || {};
    closeWizard();
    let cam = opts.cam || null;
    if (!cam && opts.cid) { try { cam = await api(`/api/cameras/${enc(opts.cid)}/config`); } catch { cam = null; } }
    const isNew = !cam;
    const cid = (cam && cam.id) || opts.cid || ("cam_" + Math.random().toString(36).slice(2, 8));
    const spec = cam ? specFromLegacy(cam.source) : {};
    const type = opts.type || (cam ? typeOfSource(cam.source) : null);
    // Dabiskais <dialog> (showModal): fokusa slazds, fons inerts, Esc = "cancel", fokuss atgriežas pie atvērēja.
    const root = el(`<dialog class="srcw" aria-labelledby="srcwTitle">
        <header class="srcw-head">
          <h2 id="srcwTitle">${esc(t(isNew ? "src_title_new" : "src_title_edit"))}</h2>
          <button type="button" class="btn btn--ghost srcw-x">${ico("x")}<span>${esc(t("src_close"))}</span></button>
        </header>
        <div class="srcw-main">
          <nav class="srcw-steps" aria-label="${esc(t("src_steps"))}"><ol>${[1, 2, 3, 4].map((n) => `<li>
            <button type="button" class="srcw-step" data-n="${n}"><span class="srcw-step__mark" aria-hidden="true">${n}</span><span class="srcw-step__label step__label">${esc(t("src_step" + n))}</span><span class="sr-only srcw-step__st"></span></button></li>`).join("")}</ol></nav>
          <section class="srcw-pane" aria-labelledby="srcwStep">
            <h3 class="srcw-stepname" id="srcwStep" tabindex="-1"></h3>
            <div class="srcw-body"></div>
            <footer class="srcw-foot">
              <span class="srcw-msg" role="status"></span>
              <button type="button" class="btn srcw-skip" hidden>${esc(t("src_skip"))}</button>
              <button type="button" class="btn srcw-back">${esc(t("src_back"))}</button>
              <button type="button" class="btn btn--primary srcw-next">${esc(t("src_next"))}</button>
            </footer>
          </section>
        </div>
      </dialog>`);
    document.body.appendChild(root);
    W = { opts, root, cam, isNew, cid, spec, type, step: 1, timers: [], probe: null, pair: null, collect: null, onvif: null,
      opener: document.activeElement };
    root.querySelector(".srcw-x").onclick = closeWizard;
    root.addEventListener("cancel", (e) => { e.preventDefault(); closeWizard(); });
    root.querySelector(".srcw-back").onclick = () => go(W.step - 1);
    root.querySelector(".srcw-next").onclick = next;
    root.querySelector(".srcw-skip").onclick = () => go(4);
    root.querySelectorAll(".srcw-step").forEach((b) => b.onclick = () => { const n = Number(b.dataset.n); if (W && n < W.step) go(n); });
    try { root.showModal(); } catch { root.setAttribute("open", ""); }
    go(type ? 2 : 1);
  }
  function closeWizard() {
    if (!W) return;
    stopTimers();
    const { root, opener } = W;
    W = null;
    try { if (root.open) root.close(); } catch { /* jau aizvērts */ }
    root.remove();
    if (opener && opener.isConnected && typeof opener.focus === "function") opener.focus();
  }

  function go(step) {
    if (!W) return;
    step = Math.max(1, Math.min(4, step));
    stopTimers();
    W.step = step;
    setMsg("");
    qa(".srcw-step").forEach((b) => {
      const n = Number(b.dataset.n), done = n < step;
      b.disabled = n > step;
      if (n === step) b.setAttribute("aria-current", "step"); else b.removeAttribute("aria-current");
      b.classList.toggle("is-done", done);
      b.querySelector(".srcw-step__mark").innerHTML = done ? shp("circ-check", "ok", { size: 20 }) : String(n);
      b.querySelector(".srcw-step__st").textContent = done ? `, ${t("src_step_done")}` : "";
    });
    const head = q("#srcwStep");
    head.textContent = `${step}. ${t("src_step" + step)}`;
    q(".srcw-foot").hidden = step === 1;   // 1. solī izvēle notiek ar kartīti, kājene nav vajadzīga
    q(".srcw-back").hidden = step === 1;
    q(".srcw-skip").hidden = step !== 3;
    const nx = q(".srcw-next");
    nx.hidden = step === 1;
    nx.disabled = false;
    nx.textContent = t(step === 4 ? (W.isNew ? "src_title_new" : "src_save") : "src_next");
    const body = q(".srcw-body");
    body.innerHTML = "";
    body.scrollTop = 0;
    ({ 1: step1, 2: step2, 3: step3, 4: step4 }[step])(body);
    // fokuss uz soļa virsrakstu: ekrāna lasītājs nolasa jauno soli, Tab turpina no satura sākuma
    head.focus({ preventScroll: true });
  }

  async function next() {
    if (!W) return;
    const nx = q(".srcw-next");
    nx.disabled = true;
    try {
      if (W.step === 2) {
        const spec = await W.collect();
        if (!spec) { nx.disabled = false; return; }
        W.spec = spec;
        go(3);
      } else if (W.step === 3) {
        go(4);
      } else if (W.step === 4) {
        await save();
      }
    } catch (e) {
      setMsg(e.message || String(e), true);
      if (W) nx.disabled = false;
    }
  }

  /* ---------------------------------------------------------------- 1. solis: tips */
  function step1(body) {
    body.appendChild(el(`<div class="srcw-types">${TYPES.map((x) => `
      <button type="button" class="srcw-type ${W.type === x.id ? "srcw-sel" : ""}" data-type="${x.id}" aria-pressed="${W.type === x.id}">
        <span class="srcw-ico">${svg(x.id)}</span>
        <span class="srcw-tt">${esc(t("src_t_" + x.id))}</span>
        <span class="srcw-td">${esc(t("src_d_" + x.id))}</span>
        ${gradeBadge(x.grade)}
      </button>`).join("")}</div>`));
    qa("[data-type]").forEach((b) => b.onclick = () => {
      if (W.type !== b.dataset.type) { W.spec = W.cam && typeOfSource(W.cam.source) === b.dataset.type ? specFromLegacy(W.cam.source) : {}; }
      W.type = b.dataset.type;
      go(2);
    });
  }

  /* ---------------------------------------------------------------- 2. solis: formas */
  function step2(body) {
    const f = { usb: formUsb, rtsp: formRtsp, onvif: formOnvif, nest: formNest, phone: formPhone, screen: formScreen,
      file: formFile, other: formOther }[W.type] || formOther;
    W.collect = async () => { throw new Error(t("src_err_required")); };
    f(body, W.spec || {});
  }

  // ---- USB
  function formUsb(body, s) {
    const res = s.width ? `${s.width}x${s.height}` : "1920x1080";
    body.appendChild(el(`<div class="srcw-form">
      <div class="srcw-row">${field(t("src_camera"), `<select id="usbSel"></select>`, "srcw-grow")}
        <button type="button" class="btn" id="usbRefresh">${esc(t("src_refresh"))}</button></div>
      <p class="srcw-note" id="usbNone" hidden>${esc(t("src_no_usb"))}</p>
      <div class="srcw-row">
        ${field(t("src_resolution"), `<select id="usbRes"><option value="">${esc(t("src_auto"))}</option>${["1280x720", "1920x1080", "2560x1440", "3840x2160"].map((r) => `<option ${r === res ? "selected" : ""}>${r}</option>`).join("")}</select>`)}
        ${field(t("src_fps"), `<select id="usbFps">${[15, 25, 30, 60].map((v) => `<option ${v === Number(s.fps || 30) ? "selected" : ""}>${v}</option>`).join("")}</select>`)}
        <label class="srcw-chk"><input type="checkbox" id="usbMjpg" ${s.fourcc === "" ? "" : "checked"}> MJPG</label>
      </div></div>`));
    const load = async () => {
      const sel = q("#usbSel");
      sel.innerHTML = `<option>…</option>`;
      let list = [];
      try { list = await api("/api/sources/usb"); } catch (e) { setMsg(e.message, true); }
      if (!W) return;
      sel.innerHTML = list.map((c) => `<option value="${c.index}" data-name="${esc(c.name)}" ${(s.name ? s.name === c.name : s.index === c.index) ? "selected" : ""}>#${c.index}: ${esc(c.name)}</option>`).join("");
      q("#usbNone").hidden = list.length > 0;
    };
    q("#usbRefresh").onclick = load;
    load();
    W.collect = async () => {
      const sel = q("#usbSel");
      const o = sel.selectedOptions[0];
      if (!o || o.value === "…") throw new Error(t("src_no_usb"));
      const out = { type: "usb", index: Number(o.value), name: o.dataset.name || "", fps: Number(val("#usbFps")) || 30,
        fourcc: q("#usbMjpg").checked ? "MJPG" : "" };
      const r = val("#usbRes");
      if (r) { const [w, h] = r.split("x").map(Number); out.width = w; out.height = h; }
      return out;
    };
  }

  // ---- RTSP pēc veidnes vai URL
  async function formRtsp(body, s) {
    let tpls = [];
    try { tpls = await api("/api/sources/templates"); } catch (e) { setMsg(e.message, true); }
    if (!W) return;
    let host = "", port = "";
    try { if (s.url) { const u = new URL(s.url.replace(/^rtsps?:/i, "http:")); host = u.hostname; port = u.port; } } catch {}
    body.appendChild(el(`<div class="srcw-form">
      <div class="srcw-row">
        ${field(t("src_brand"), `<select id="rtBrand">${tpls.map((x) => `<option value="${esc(x.id)}">${esc(x.brand)}</option>`).join("")}</select>`, "srcw-grow")}
        ${field(t("src_variant"), `<select id="rtVar"></select>`)}
      </div>
      <p class="srcw-note" id="rtNotes"></p>
      <div class="srcw-row">
        ${field(t("src_host"), input("rtHost", host, 'placeholder="192.168.1.64" autocomplete="off"'), "srcw-grow")}
        ${field(t("src_port"), input("rtPort", port, 'inputmode="numeric" class="srcw-num"'))}
        ${field(t("src_channel"), input("rtCh", "1", 'inputmode="numeric" class="srcw-num"'))}
      </div>
      <div class="srcw-row" id="rtExtra"></div>
      <div class="srcw-row">
        ${field(t("src_user"), input("rtUser", s.username || "", 'autocomplete="off"'))}
        ${field(t("src_pass"), `<input id="rtPass" type="password" autocomplete="new-password" value="${esc(s.password || "")}">`)}
        ${field(t("src_transport"), `<select id="rtTr">${["tcp", "udp"].map((v) => `<option ${v === (s.transport || "tcp") ? "selected" : ""}>${v}</option>`).join("")}</select>`)}
      </div>
      <details class="srcw-details" ${s.url ? "open" : ""}><summary>${esc(t("src_manual_url"))}</summary>
        ${field(t("src_url"), input("rtUrl", s.url || "", 'placeholder="rtsp://192.168.1.64:554/…" autocomplete="off" spellcheck="false"'))}
      </details></div>`));
    const brand = q("#rtBrand");
    const sync = () => {
      const tp = tpls.find((x) => x.id === brand.value);
      if (!tp) return;
      q("#rtVar").innerHTML = tp.variants.map((v) => `<option value="${esc(v.id)}">${esc(v.id === "main" ? t("src_v_main") : v.id === "sub" ? t("src_v_sub") : v.id)}</option>`).join("");
      q("#rtNotes").textContent = tp.notes || "";
      q("#rtPort").placeholder = String(tp.port);
      if (!val("#rtUser") && tp.user) q("#rtUser").placeholder = tp.user;
      const ex = [];
      if (tp.id === "unifi") ex.push(field(t("src_token"), input("rtToken", "", 'autocomplete="off"'), "srcw-grow"));
      if (tp.id === "milestone" || tp.id === "genetec") ex.push(field(t("src_camid"), input("rtCamId", "", 'autocomplete="off"'), "srcw-grow"));
      q("#rtExtra").innerHTML = ex.join("");
    };
    brand.onchange = sync;
    sync();
    W.collect = async () => {
      const user = val("#rtUser"), pass = q("#rtPass").value;
      const manual = val("#rtUrl");
      let url, type = "rtsp";
      if (manual) {
        if (!/^(rtsps?|https?|rtmps?|srt):\/\//i.test(manual)) throw new Error(t("src_err_required"));
        url = manual;
        type = /^rtsps?:/i.test(manual) ? "rtsp" : /\.m3u8/i.test(manual) ? "hls" : /mjpe?g|video\.cgi|faststream|\/video$/i.test(manual) ? "mjpeg" : "http";
      } else {
        if (!val("#rtHost")) throw new Error(t("src_err_required"));
        const r = await api("/api/sources/template", send("POST", { id: brand.value, variant: val("#rtVar"), host: val("#rtHost"),
          port: val("#rtPort") || null, channel: Number(val("#rtCh")) || 1, token: val("#rtToken"), camera_id: val("#rtCamId") }));
        url = r.url; type = r.type;
      }
      const out = { type, url };
      if (user) { out.username = user; out.password = pass; }
      if (type === "rtsp") out.transport = val("#rtTr") || "tcp";
      if (type === "mjpeg") out.auth = "auto";
      return out;
    };
  }

  // ---- ONVIF
  function formOnvif(body, s) {
    body.appendChild(el(`<div class="srcw-form">
      <div class="srcw-row"><button type="button" class="btn" id="ovSearch">${esc(t("src_onvif_search"))}</button><span class="srcw-note" id="ovFoundMsg"></span></div>
      <div class="srcw-chips" id="ovFound"></div>
      <div class="srcw-row">
        ${field(t("src_host"), input("ovHost", s.host || "", 'placeholder="192.168.1.64" autocomplete="off"'), "srcw-grow")}
        ${field(t("src_port"), input("ovPort", s.port || 80, 'inputmode="numeric" class="srcw-num"'))}
      </div>
      <div class="srcw-row">
        ${field(t("src_user"), input("ovUser", s.username || "", 'autocomplete="off"'))}
        ${field(t("src_pass"), `<input id="ovPass" type="password" autocomplete="new-password" value="${esc(s.password || "")}">`)}
        <button type="button" class="btn primary" id="ovConnect">${esc(t("src_onvif_connect"))}</button>
      </div>
      <div id="ovOut"></div></div>`));
    q("#ovSearch").onclick = async () => {
      const b = q("#ovSearch"); b.disabled = true;
      q("#ovFoundMsg").textContent = "…";
      try {
        const r = await api("/api/discover");
        if (!W) return;
        q("#ovFoundMsg").textContent = r.length ? t("src_onvif_found") + ":" : t("src_onvif_none");
        q("#ovFound").innerHTML = r.map((d) => {
          let port = 80; try { port = Number(new URL(String(d.xaddrs).split(/\s+/)[0]).port) || 80; } catch {}
          return `<button type="button" class="srcw-chip" data-ip="${esc(d.ip)}" data-port="${port}">${esc(d.ip)}${port !== 80 ? ":" + port : ""}</button>`;
        }).join("");
        qa("#ovFound [data-ip]").forEach((c) => c.onclick = () => { q("#ovHost").value = c.dataset.ip; q("#ovPort").value = c.dataset.port; q("#ovUser").focus(); });
      } catch (e) { q("#ovFoundMsg").textContent = e.message; }
      finally { if (W) b.disabled = false; }
    };
    const connect = async () => {
      const out = q("#ovOut");
      out.innerHTML = `<p class="srcw-note">…</p>`;
      try {
        const r = await api("/api/sources/onvif", send("POST", { host: val("#ovHost"), port: Number(val("#ovPort")) || 80,
          username: val("#ovUser"), password: q("#ovPass").value }));
        if (!W) return;
        W.onvif = r;
        const dev = r.device || {};
        out.innerHTML = `<p class="srcw-note"><b>${esc([dev.manufacturer, dev.model].filter(Boolean).join(" "))}</b> ${esc(dev.firmware || "")}</p>
          <table class="srcw-tbl"><tr><th></th><th>${esc(t("src_profile"))}</th><th>${esc(t("src_encoding"))}</th><th>${esc(t("src_resolution"))}</th><th>${esc(t("src_fps"))}</th></tr>
          ${(r.profiles || []).map((p, i) => `<tr><td><input type="radio" name="ovProf" value="${i}" ${(s.profile ? s.profile === p.token : i === 0) ? "checked" : ""}></td>
            <td>${esc(p.name || p.token)}</td><td>${esc(p.encoding || "")}</td><td class="srcw-mono">${p.width ? esc(p.width + "×" + p.height) : "—"}</td><td>${esc(p.fps ?? "—")}</td></tr>`).join("")}</table>`;
      } catch (e) { out.innerHTML = `<p class="srcw-bad">${esc(e.message)}</p>`; }
    };
    q("#ovConnect").onclick = connect;
    W.collect = async () => {
      if (!W.onvif) await connect();
      const r = q("input[name=ovProf]:checked");
      if (!W.onvif || !r) throw new Error(t("src_pick_profile"));
      const p = W.onvif.profiles[Number(r.value)];
      const out = { type: "onvif", host: val("#ovHost"), port: Number(val("#ovPort")) || 80, profile: p.token };
      if (val("#ovUser")) { out.username = val("#ovUser"); out.password = q("#ovPass").value; }
      if (p.stream_uri && !String(p.stream_uri).includes("***")) out.url = p.stream_uri;
      return out;
    };
  }

  // ---- go2rtc statusa bloks (Nest WebRTC un "Cits")
  function go2rtcBox(container) {
    const box = el(`<div class="srcw-g2r"><b>go2rtc</b> <span class="srcw-g2r-st">…</span>
      <button type="button" class="btn small" data-g="install" hidden>${esc(t("src_go2rtc_install"))}</button>
      <button type="button" class="btn small" data-g="start" hidden>${esc(t("src_go2rtc_start"))}</button>
      <button type="button" class="btn small" data-g="stop" hidden>${esc(t("src_go2rtc_stop"))}</button></div>`);
    container.appendChild(box);
    const refresh = async () => {
      let s;
      try { s = await api("/api/go2rtc/status"); } catch (e) { box.querySelector(".srcw-g2r-st").textContent = e.message; return; }
      const st = box.querySelector(".srcw-g2r-st");
      const inst = s.install || {};
      st.textContent = !s.installed ? (inst.state && inst.state !== "idle" && inst.state !== "done" ? `${inst.state} ${Math.round((inst.progress || 0) * 100)}% ${inst.error || ""}` : t("src_go2rtc_missing"))
        : (s.running ? `${t("src_go2rtc_running")}, v${s.version || "?"}` : t("src_go2rtc_stopped")) + (s.last_error ? `; ${s.last_error}` : "");
      box.querySelector("[data-g=install]").hidden = s.installed;
      box.querySelector("[data-g=start]").hidden = !s.installed || s.running;
      box.querySelector("[data-g=stop]").hidden = !s.running;
    };
    box.querySelectorAll("[data-g]").forEach((b) => b.onclick = async () => {
      b.disabled = true;
      try { await api(`/api/go2rtc/${b.dataset.g}`, { method: "POST" }); } catch (e) { setMsg(e.message, true); }
      b.disabled = false;
      refresh();
    });
    refresh();
    every(refresh, 2500);
    return refresh;
  }

  // ---- Google Nest
  async function formNest(body, s) {
    let cfg = {};
    try { cfg = await api("/api/nest/config"); } catch (e) { setMsg(e.message, true); }
    if (!W) return;
    // Atzvanīšana uz šo datoru iespējama tikai, ja AI RADAR atvērts kā http(s)://localhost (Google prasība)
    const local = ["localhost", "127.0.0.1", "[::1]"].includes(location.hostname);
    const cbUri = `${location.protocol}//localhost:${location.port || (location.protocol === "https:" ? 443 : 80)}/api/nest/callback`;
    const gUri = cfg.redirect_uri || "https://www.google.com";
    const steps = [1, 2, 3, 4].map((i) => `<li>${esc(t("src_nest_s" + i))} ${i === 3 ? `<code class="srcw-mono">${esc(gUri)}</code> ${copyBtn(gUri)}${local ? `<br>${esc(t("src_nest_s3b"))} <code class="srcw-mono">${esc(cbUri)}</code> ${copyBtn(cbUri)}` : ""}` : ""}
      <a class="btn small" href="${NEST_LINKS[i - 1]}" target="_blank" rel="noopener noreferrer">${esc(t("src_nest_open"))}${ico("external", "i--16")}</a></li>`).join("");
    body.appendChild(el(`<div class="srcw-form">
      <p class="srcw-note">${esc(t("src_nest_intro"))}</p>
      <ol class="srcw-check">${steps}<li>${esc(t("src_nest_s5"))}</li></ol>
      <div class="srcw-row">
        ${field(t("src_client_id"), input("nsCid", "", `placeholder="${esc(cfg.client_id || "…apps.googleusercontent.com")}" autocomplete="off" spellcheck="false"`), "srcw-grow")}
        ${field(t("src_project_id"), input("nsPid", cfg.project_id || "", 'autocomplete="off" spellcheck="false"'))}
      </div>
      <div class="srcw-row">
        ${field(t("src_client_secret"), `<input id="nsSecret" type="password" autocomplete="new-password" placeholder="${esc(cfg.has_client_secret ? t("src_secret_saved") : "")}">`, "srcw-grow")}
        <button type="button" class="btn" id="nsSave">${esc(t("src_nest_save"))}</button>
      </div>
      ${local ? `<div class="srcw-row">${field(t("src_nest_mode"), `<select id="nsMode"><option value="callback">${esc(t("src_nest_mode_cb"))}</option><option value="google">${esc(t("src_nest_mode_paste"))}</option></select>`, "srcw-grow")}</div>` : ""}
      <div class="srcw-row">
        <button type="button" class="btn primary" id="nsConnect">${esc(t("src_nest_connect"))}</button>
        <span class="srcw-note" id="nsAuth"></span>
        <button type="button" class="btn small" id="nsForget" hidden>${esc(t("src_nest_forget"))}</button>
      </div>
      <div id="nsPasteBox" hidden>
        ${field(t("src_nest_paste"), input("nsCode", "", 'placeholder="https://www.google.com/?code=…&state=…" autocomplete="off" spellcheck="false"'))}
        <button type="button" class="btn" id="nsCodeBtn">${esc(t("src_nest_confirm"))}</button>
      </div>
      <div class="srcw-row"><button type="button" class="btn" id="nsDevBtn">${esc(t("src_nest_devices"))}</button></div>
      <div id="nsDevices"></div>
      <div id="nsG2r" hidden></div>
      <p><button type="button" class="srcw-link" id="nsAlt">${esc(t("src_nest_alt"))}</button></p>
    </div>`));
    bindCopy(body);
    const showAuth = (c) => {
      q("#nsAuth").innerHTML = c.authorized ? `${shp("circ-check", "ok")} ${esc(t("src_nest_authorized"))}` : esc(c.last_error || "");
      q("#nsAuth").classList.toggle("srcw-good", !!c.authorized);
      q("#nsForget").hidden = !c.authorized;
    };
    showAuth(cfg);
    q("#nsSave").onclick = async () => {
      try {
        cfg = await api("/api/nest/config", send("PUT", { client_id: val("#nsCid"), client_secret: q("#nsSecret").value, project_id: val("#nsPid") }));
        q("#nsSecret").value = ""; q("#nsSecret").placeholder = cfg.has_client_secret ? t("src_secret_saved") : "";
        q("#nsCid").value = ""; q("#nsCid").placeholder = cfg.client_id || "";
        showAuth(cfg); setMsg(t("src_nest_saved"), false, true);
      } catch (e) { setMsg(e.message, true); }
    };
    let polling = false;
    const pollAuth = () => {   // atzvanīšanas režīmā atļauja pienāk serverī – gaidām to
      if (polling) return;
      polling = true;
      const t0 = Date.now();
      const id = every(async () => {
        if (!W || Date.now() - t0 > 15 * 60 * 1000) { clearInterval(id); polling = false; return; }
        let st; try { st = await api("/api/nest/status"); } catch { return; }
        if (!W) return;
        if (st.authorized && !cfg.authorized) {
          clearInterval(id); polling = false;
          cfg = st; showAuth(cfg); q("#nsPasteBox").hidden = true; loadDevices();
        }
      }, 2000);
    };
    q("#nsConnect").onclick = async () => {
      try {
        const mode = local && q("#nsMode") ? val("#nsMode") : "google";
        // logu atveram sinhroni (uznirstošo logu bloķētājs), adresi iestatām pēc atbildes
        const win = window.open("about:blank", "_blank");
        let r;
        try { r = await api(`/api/nest/auth_url?mode=${enc(mode)}`); } catch (e) { if (win) win.close(); throw e; }
        if (win) { try { win.opener = null; } catch {} win.location.href = r.url; } else window.open(r.url, "_blank", "noopener,noreferrer");
        cfg.authorized = false;
        q("#nsAuth").textContent = t("src_nest_waiting");
        q("#nsPasteBox").hidden = mode === "callback";
        if (mode !== "callback") q("#nsCode").focus();
        pollAuth();
      } catch (e) { setMsg(e.message, true); }
    };
    q("#nsCodeBtn").onclick = async () => {
      try { cfg = await api("/api/nest/code", send("POST", { code: val("#nsCode") })); q("#nsCode").value = ""; q("#nsPasteBox").hidden = true; showAuth(cfg); loadDevices(); }
      catch (e) { setMsg(e.message, true); }
    };
    q("#nsForget").onclick = async () => { try { await api("/api/nest/forget", { method: "POST" }); cfg.authorized = false; showAuth(cfg); } catch (e) { setMsg(e.message, true); } };
    let devices = [];
    const loadDevices = async () => {
      const box = q("#nsDevices");
      box.innerHTML = `<p class="srcw-note">…</p>`;
      try { devices = (await api("/api/nest/devices")).filter((d) => d.camera !== false); }
      catch (e) { box.innerHTML = `<p class="srcw-bad">${esc(e.message)}</p>`; return; }
      if (!W) return;
      box.innerHTML = devices.length ? `<div class="srcw-list">${devices.map((d, i) => `<label class="srcw-item">
          <input type="radio" name="nsDev" value="${i}" ${s.device === d.name ? "checked" : ""}>
          <span><b>${esc(d.display_name || d.type)}</b> <span class="srcw-note">${esc([d.room, (d.protocols || []).join(", ")].filter(Boolean).join("; "))}</span></span></label>`).join("")}</div>`
        : `<p class="srcw-note">${esc(t("src_nest_none"))}</p>`;
      qa("input[name=nsDev]").forEach((r) => r.onchange = () => {
        const d = devices[Number(r.value)];
        const web = d && !(d.protocols || []).includes("RTSP");
        const g = q("#nsG2r");
        g.hidden = !web;
        if (web && !g.dataset.init) { g.dataset.init = "1"; g.appendChild(el(`<p class="srcw-warn">${esc(t("src_nest_webrtc"))}</p>`)); go2rtcBox(g); }
      });
    };
    q("#nsDevBtn").onclick = loadDevices;
    if (cfg.authorized) loadDevices();
    q("#nsAlt").onclick = () => { W.type = "screen"; W.spec = { type: "window", title: "Google Home" }; go(2); };
    W.collect = async () => {
      const r = q("input[name=nsDev]:checked");
      if (!r) throw new Error(t("src_nest_devices"));
      const d = devices[Number(r.value)];
      return { type: "nest", device: d.name, name: d.display_name || "", protocol: "auto" };
    };
  }

  // ---- Telefons
  async function formPhone(body, s) {
    let p;
    try { p = await api(`/api/sources/phone/${enc(W.cid)}/pair`, { method: "POST" }); }
    catch (e) { body.appendChild(el(`<p class="srcw-bad">${esc(e.message)}</p>`)); return; }
    if (!W) return;
    W.pair = p;
    body.appendChild(el(`<div class="srcw-phone">
      <div class="srcw-qr">${p.qr_svg}</div>
      <div class="srcw-phone-info">
        <p>${esc(t("src_phone_steps"))}</p>
        <p class="srcw-mono srcw-url">${esc(p.url.split("#")[0])} ${copyBtn(p.url)}</p>
        ${p.urls.length > 1 ? `<details class="srcw-details"><summary>${esc(t("src_phone_other"))}</summary>${p.urls.slice(1).map((u) => `<p class="srcw-mono srcw-url">${esc(u.split("#")[0])} ${copyBtn(u)}</p>`).join("")}</details>` : ""}
        ${p.https_ready === false || !p.cert_sha256 ? `<p class="srcw-warn">${esc(t("src_phone_nohttps").replace("{p}", p.https_port))}</p>` : ""}${p.cert_sha256 ? `<p class="srcw-note">${esc(t("src_phone_fp"))}: <span class="srcw-mono srcw-fp">${esc(p.cert_sha256)}</span></p>` : ""}
        <p class="srcw-warn">${esc(t("src_phone_tripod"))}</p>
        <div class="srcw-wait" id="phWait"><span class="srcw-spin"></span> ${esc(t("src_phone_wait"))}</div>
        <img class="srcw-phone-prev" id="phPrev" alt="" hidden>
      </div></div>`));
    bindCopy(body);
    let shown = 0;
    every(async () => {
      let st;
      try { st = await api(`/api/sources/phone/${enc(W.cid)}/status`); } catch { return; }
      if (!W || W.step !== 2) return;
      const w = q("#phWait");
      if (st.connected) {
        w.classList.add("srcw-good");
        const inf = st.info || {};
        w.innerHTML = `${shp("circ-check", "ok")}<span>${esc(t("src_phone_ok"))}</span><span class="num">${esc(st.fps)} fps</span>${inf.w ? `<span class="num">${esc(inf.w + "×" + inf.h)}</span>` : ""}${st.peer ? `<span>${esc(st.peer)}</span>` : ""}`;
        if (st.frames && Date.now() - shown > 900) {
          shown = Date.now();
          const img = q("#phPrev"); img.hidden = false;
          img.src = `/api/sources/phone/${enc(W.cid)}/frame.jpg?ts=${shown}`;
        }
      } else {
        w.classList.remove("srcw-good");
        w.innerHTML = `<span class="srcw-spin"></span> ${esc(t("src_phone_wait"))}`;
      }
    }, 1000);
    W.collect = async () => ({ ...p.source });
  }

  // ---- Ekrāns / logs
  async function formScreen(body, s) {
    const isScreen = s.type === "screen";
    body.appendChild(el(`<div class="srcw-form srcw-form--wide">
      <p class="srcw-warn">${esc(t("src_screen_warn"))}</p>
      <div class="seg srcw-tabs" role="radiogroup"><button type="button" role="radio" data-tab="window" aria-checked="${!isScreen}" class="${isScreen ? "" : "srcw-on"}">${esc(t("src_tab_window"))}</button>
        <button type="button" role="radio" data-tab="screen" aria-checked="${isScreen}" class="${isScreen ? "srcw-on" : ""}">${esc(t("src_tab_screen"))}</button></div>
      <div id="scWin" ${isScreen ? "hidden" : ""}>
        <div class="srcw-row">${field(t("src_filter"), input("scFilter", "", 'autocomplete="off"'), "srcw-grow")}
          <button type="button" class="btn" id="scRefresh">${esc(t("src_refresh"))}</button></div>
        <div class="srcw-wins" id="scList"></div>
        <div class="srcw-row">
          ${field(t("src_window_title"), input("scTitle", s.title || "", 'autocomplete="off" spellcheck="false"'), "srcw-grow")}
          ${field(t("src_process"), input("scProc", s.process || "", 'autocomplete="off" spellcheck="false"'))}
        </div>
        <label class="srcw-chk"><input type="checkbox" id="scClient" ${s.client_only ? "checked" : ""}> ${esc(t("src_client_only"))}</label>
        <p class="srcw-note">${esc(t("src_chrome_tip"))}</p>
      </div>
      <div id="scScr" ${isScreen ? "" : "hidden"}>
        ${field(t("src_monitor"), `<select id="scMon"></select>`)}
      </div>
      ${field(t("src_fps"), `<select id="scFps">${[2, 5, 10, 15, 20, 25, 30].map((v) => `<option ${v === Number(s.fps || 10) ? "selected" : ""}>${v}</option>`).join("")}</select>`)}
    </div>`));
    let tab = isScreen ? "screen" : "window";
    qa("[data-tab]").forEach((b) => b.onclick = () => {
      tab = b.dataset.tab;
      qa("[data-tab]").forEach((x) => { x.classList.toggle("srcw-on", x === b); x.setAttribute("aria-checked", String(x === b)); });
      q("#scWin").hidden = tab !== "window"; q("#scScr").hidden = tab !== "screen";
    });
    let wins = [];
    const render = () => {
      const f = val("#scFilter").toLowerCase();
      const list = wins.filter((w) => !f || (w.title + " " + w.process).toLowerCase().includes(f));
      q("#scList").innerHTML = list.map((w) => `<button type="button" class="srcw-win ${val("#scTitle") === w.title ? "srcw-sel" : ""}" data-h="${w.hwnd}" aria-pressed="${val("#scTitle") === w.title}">
          ${w.sensitive || w.minimized ? `<span class="srcw-thumb srcw-thumb-off">${w.sensitive ? `${ico("lock", "i--16")}<span>${esc(t("src_private"))}</span>` : esc(t("src_minimized"))}</span>`
            : `<img class="srcw-thumb" loading="lazy" alt="" src="/api/sources/windows/${w.hwnd}/thumb.jpg?w=240">`}
          <span class="srcw-wt">${esc(w.title)}</span><span class="srcw-note">${esc(w.process)}, <span class="num">${w.w}×${w.h}</span></span></button>`).join("");
      qa("#scList [data-h]").forEach((b) => b.onclick = () => {
        const w = wins.find((x) => String(x.hwnd) === b.dataset.h);
        q("#scTitle").value = w.title; q("#scProc").value = w.process;
        qa("#scList .srcw-win").forEach((x) => { x.classList.toggle("srcw-sel", x === b); x.setAttribute("aria-pressed", String(x === b)); });
      });
    };
    const load = async () => {
      try { wins = await api("/api/sources/windows"); } catch (e) { setMsg(e.message, true); wins = []; }
      if (W) render();
    };
    q("#scFilter").oninput = render;
    q("#scRefresh").onclick = load;
    load();
    try {
      const mons = await api("/api/sources/monitors");
      if (W) q("#scMon").innerHTML = mons.map((m) => `<option value="${m.index}" ${Number(s.monitor || 1) === m.index ? "selected" : ""}>${m.index}: ${m.w}×${m.h}${m.primary ? ` (${esc(t("src_primary"))})` : ""}</option>`).join("") +
        `<option value="0" ${s.monitor === 0 ? "selected" : ""}>${esc(t("src_all_monitors"))}</option>`;
    } catch {}
    W.collect = async () => {
      const fps = Number(val("#scFps")) || 10;
      if (tab === "screen") return { type: "screen", monitor: Number(val("#scMon") || 1), fps, ...(s.type === "screen" && s.crop ? { crop: s.crop } : {}) };
      if (!val("#scTitle")) throw new Error(t("src_window_title"));
      const out = { type: "window", title: val("#scTitle"), fps, client_only: q("#scClient").checked };
      if (val("#scProc")) out.process = val("#scProc");
      if (s.type === "window" && s.crop && s.title === out.title) out.crop = s.crop;
      return out;
    };
  }

  // ---- Fails
  function formFile(body, s) {
    const c = W.cam || {};
    body.appendChild(el(`<div class="srcw-form">
      ${field(t("src_path"), input("flPath", s.path || "", 'placeholder="C:\\\\video\\\\traffic.mp4" autocomplete="off" spellcheck="false"'))}
      <div class="srcw-row"><label class="srcw-chk"><input type="checkbox" id="flLoop" ${(s.loop ?? c.loop ?? true) ? "checked" : ""}> ${esc(t("src_loop"))}</label>
        <label class="srcw-chk"><input type="checkbox" id="flRt" ${(s.realtime ?? c.realtime ?? true) ? "checked" : ""}> ${esc(t("src_realtime"))}</label></div>
    </div>`));
    W.collect = async () => {
      if (!val("#flPath")) throw new Error(t("src_err_required"));
      return { type: "file", path: val("#flPath"), loop: q("#flLoop").checked, realtime: q("#flRt").checked };
    };
  }

  // ---- Cits (MJPEG, momentuzņēmums, HLS, HTTP/RTMP/SRT, go2rtc)
  function formOther(body, s) {
    const kinds = ["mjpeg", "http_snapshot", "hls", "http", "go2rtc"];
    const k0 = kinds.includes(s.type) ? s.type : "mjpeg";
    body.appendChild(el(`<div class="srcw-form">
      ${field(t("src_kind"), `<select id="otKind">${kinds.map((k) => `<option value="${k}" ${k === k0 ? "selected" : ""}>${esc(t("src_k_" + k))}</option>`).join("")}</select>`)}
      <div id="otUrlBox">${field(t("src_url"), input("otUrl", s.url || "", 'placeholder="http://192.168.1.50:8080/video" autocomplete="off" spellcheck="false"'))}
        <div class="srcw-row" id="otAuthRow">
          ${field(t("src_user"), input("otUser", s.username || "", 'autocomplete="off"'))}
          ${field(t("src_pass"), `<input id="otPass" type="password" autocomplete="new-password" value="${esc(s.password || "")}">`)}
          ${field(t("src_auth"), `<select id="otAuth">${["auto", "basic", "digest"].map((a) => `<option ${a === (s.auth || "auto") ? "selected" : ""}>${a}</option>`).join("")}</select>`)}
          <span id="otFpsBox">${field(t("src_fps"), input("otFps", s.fps || 2, 'inputmode="decimal" class="srcw-num"'))}</span>
        </div></div>
      <div id="otG2r" hidden>
        <div class="srcw-row">${field(t("src_g_name"), input("otGName", s.stream || ("cam_" + W.cid).slice(0, 64), 'autocomplete="off" spellcheck="false"'))}</div>
        ${field(t("src_g_src"), input("otGSrc", s.src || "", 'autocomplete="off" spellcheck="false"'))}
        <div id="otG2rBox"></div>
      </div>
    </div>`));
    let g2rInit = false;
    const sync = () => {
      const k = val("#otKind");
      q("#otUrlBox").hidden = k === "go2rtc";
      q("#otG2r").hidden = k !== "go2rtc";
      q("#otAuthRow").hidden = !(k === "mjpeg" || k === "http_snapshot");
      q("#otFpsBox").hidden = k !== "http_snapshot";
      if (k === "go2rtc" && !g2rInit) { g2rInit = true; go2rtcBox(q("#otG2rBox")); }
    };
    q("#otKind").onchange = sync;
    sync();
    W.collect = async () => {
      const k = val("#otKind");
      if (k === "go2rtc") {
        const name = val("#otGName"), src = val("#otGSrc");
        if (!CID_RE.test(name)) throw new Error(t("src_err_id"));
        if (src) await api("/api/go2rtc/streams", send("POST", { name, src }));
        return src ? { type: "go2rtc", stream: name, src } : { type: "go2rtc", stream: name };
      }
      const url = val("#otUrl");
      if (!/^(https?|rtmps?|srt|rtsps?):\/\//i.test(url)) throw new Error(t("src_err_required"));
      const out = { type: k, url };
      if ((k === "mjpeg" || k === "http_snapshot") && val("#otUser")) { out.username = val("#otUser"); out.password = q("#otPass").value; out.auth = val("#otAuth"); }
      if (k === "http_snapshot") out.fps = Math.max(0.1, Math.min(15, Number(val("#otFps")) || 2));
      return out;
    };
  }

  /* ---------------------------------------------------------------- 3. solis: tiešraides pārbaude */
  function step3(body) {
    const crop = W.spec.type === "screen" || W.spec.type === "window";
    body.appendChild(el(`<div class="srcw-probe">
      <div class="srcw-shot" id="prShot"><div class="srcw-wait"><span class="srcw-spin"></span> ${esc(t("src_testing"))}</div></div>
      <div class="srcw-facts" id="prFacts"></div>
      <div class="srcw-row">
        <button type="button" class="btn" id="prAgain">${esc(t("src_retest"))}</button>
        ${crop ? `<button type="button" class="btn" id="prCropReset" ${W.spec.crop ? "" : "hidden"}>${esc(t("src_crop_reset"))}</button>` : ""}
      </div>
      ${crop ? `<p class="srcw-note">${esc(t("src_crop_hint"))}</p>` : ""}
    </div>`));
    q("#prAgain").onclick = runProbe;
    const cr = q("#prCropReset");
    if (cr) cr.onclick = () => { delete W.spec.crop; cr.hidden = true; runProbe(); };
    runProbe();
  }

  async function runProbe() {
    if (!W) return;
    const nx = q(".srcw-next");
    nx.disabled = true;
    const shot = q("#prShot"), facts = q("#prFacts");
    shot.innerHTML = `<div class="srcw-wait"><span class="srcw-spin"></span> ${esc(t("src_testing"))}</div>`;
    facts.innerHTML = "";
    q("#prAgain").disabled = true;
    let r;
    try {
      r = await api("/api/sources/probe", send("POST", { source: W.spec, cam_id: W.cid, timeout_s: W.spec.type === "phone" ? 15 : 10 }));
    } catch (e) { r = { ok: false, error: e.message }; }
    if (!W || W.step !== 3) return;
    W.probe = r;
    q("#prAgain").disabled = false;
    if (!r.ok) {
      shot.innerHTML = `<div class="srcw-fail">${shp("tri", "high", { size: 16 })}<span>${esc(r.error || "?")}</span></div>`;
      setMsg(r.error || "", true);
      return;
    }
    nx.disabled = false;
    setMsg(t("src_ok"), false, true);
    shot.innerHTML = r.snapshot_jpeg_b64 ? `<img id="prImg" alt="" src="data:image/jpeg;base64,${r.snapshot_jpeg_b64}"><div class="srcw-crop" hidden></div>` : "";
    const row = (k, v) => `<div><span>${esc(t(k))}</span><b>${v}</b></div>`;
    facts.innerHTML = row("src_resolution", esc(`${r.width}×${r.height}`)) + row("src_fps", esc(r.fps ?? "—")) +
      row("src_first_frame", esc(r.first_frame_ms != null ? r.first_frame_ms + " ms" : "—")) + row("src_backend", esc(r.backend || "—")) +
      row("src_timing", esc(t("src_timing_" + (r.timing || "arrival")))) + `<div>${gradeBadge(!!r.speed_grade)}</div>`;
    if (W.spec.type === "screen" || W.spec.type === "window") bindCrop();
  }

  function bindCrop() {
    const img = q("#prImg"), box = q(".srcw-crop");
    if (!img || !box || W.spec.crop) return;
    let a = null;
    const pos = (e) => { const r = img.getBoundingClientRect(); return [Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)), Math.max(0, Math.min(1, (e.clientY - r.top) / r.height)), r]; };
    img.addEventListener("pointerdown", (e) => { e.preventDefault(); a = pos(e); img.setPointerCapture(e.pointerId); });
    img.addEventListener("pointermove", (e) => {
      if (!a) return;
      const b = pos(e), r = b[2], p = img.parentElement.getBoundingClientRect();
      box.hidden = false;
      box.style.left = (r.left - p.left + Math.min(a[0], b[0]) * r.width) + "px";
      box.style.top = (r.top - p.top + Math.min(a[1], b[1]) * r.height) + "px";
      box.style.width = Math.abs(b[0] - a[0]) * r.width + "px";
      box.style.height = Math.abs(b[1] - a[1]) * r.height + "px";
    });
    img.addEventListener("pointerup", (e) => {
      if (!a) return;
      const b = pos(e);
      const x = Math.min(a[0], b[0]), y = Math.min(a[1], b[1]), w = Math.abs(b[0] - a[0]), h = Math.abs(b[1] - a[1]);
      a = null;
      if (w < 0.05 || h < 0.05) { box.hidden = true; return; }
      W.spec.crop = [x, y, w, h].map((v) => Math.round(v * 10000) / 10000);
      const cr = q("#prCropReset"); if (cr) cr.hidden = false;
      runProbe();
    });
  }

  /* ---------------------------------------------------------------- 4. solis: nosaukums, vieta, zona, noteikumi */
  function step4(body) {
    const c = W.cam || {};
    const loc = c.location || {}, zone = c.zone || { type: "urban" }, rules = c.rules || {};
    const grade = W.probe ? !!W.probe.speed_grade : !["screen", "window", "http_snapshot", "mjpeg"].includes(W.spec.type);
    const defRules = { speeding: grade, wrong_way: true, stopped_vehicle: true, red_light: false, bus_lane: false, registry_checks: true };
    const name = c.name || (W.probe && W.probe.label) || describeSource({ source: W.spec, id: W.cid });
    body.appendChild(el(`<div class="srcw-form">
      <div class="srcw-row">
        ${field(t("src_name") + " *", input("dtName", name, 'autocomplete="off"'), "srcw-grow")}
        ${field(t("src_id") + " *", input("dtId", W.cid, `autocomplete="off" spellcheck="false" ${W.isNew && W.spec.type !== "phone" ? "" : "readonly"}`))}
      </div>
      <div class="srcw-row">
        ${field(t("src_lat"), input("dtLat", loc.lat ?? "", 'inputmode="decimal" class="srcw-num" placeholder="56.95"'))}
        ${field(t("src_lon"), input("dtLon", loc.lon ?? "", 'inputmode="decimal" class="srcw-num" placeholder="24.11"'))}
        ${field(t("src_road"), input("dtRoad", loc.road || "", 'placeholder="A2"'), "srcw-grow")}
        ${field(t("src_km"), input("dtKm", loc.km ?? "", 'inputmode="decimal" class="srcw-num"'))}
        ${field(t("src_dir"), input("dtDir", loc.direction || ""))}
      </div>
      <div class="srcw-row">
        ${field(t("src_zone"), `<select id="dtZone">${Object.keys(ZONES).map((z) => `<option value="${z}" ${z === (zone.type || "urban") ? "selected" : ""}>${esc(t("src_z_" + z))}</option>`).join("")}</select>`, "srcw-grow")}
        ${field(t("src_posted"), input("dtPosted", zone.posted ?? "", `inputmode="numeric" class="srcw-num" placeholder="${ZONES[zone.type || "urban"]}"`))}
      </div>
      <fieldset class="srcw-rules"><legend>${esc(t("src_rules"))}</legend>
        ${RULES.map((r) => `<label class="srcw-chk"><input type="checkbox" data-rule="${r}" ${(rules[r] ?? defRules[r]) ? "checked" : ""}> ${esc(t("src_r_" + r))}</label>`).join("")}
      </fieldset>
      ${grade ? "" : `<p class="srcw-warn">${esc(t("src_grade_warn"))}</p>`}
      <label class="srcw-chk"><input type="checkbox" id="dtEnabled" ${c.enabled === false ? "" : "checked"}> ${esc(t("src_enabled"))}</label>
      <p class="srcw-note">${esc(t(W.isNew && qsNext() ? "src_qs_next" : "src_calib_next"))}</p>
    </div>`));
    q("#dtZone").onchange = () => { q("#dtPosted").placeholder = ZONES[val("#dtZone")]; };
  }

  async function save() {
    const cid = val("#dtId"), name = val("#dtName");
    if (!name || !cid) throw new Error(t("src_err_required"));
    if (!CID_RE.test(cid)) throw new Error(t("src_err_id"));
    const S = R().S || {};
    if (W.isNew && (S.cams || []).some((c) => c.id === cid)) throw new Error(t("src_err_exists"));
    const num = (s) => { const v = val(s).replace(",", "."); return v === "" ? null : Number(v); };
    const c = W.cam ? JSON.parse(JSON.stringify(W.cam)) : {};
    const rules = { ...(c.rules || {}) };
    qa("[data-rule]").forEach((x) => { rules[x.dataset.rule] = x.checked; });
    const zone = { ...(c.zone || {}), type: val("#dtZone") };
    const posted = num("#dtPosted");
    if (posted) zone.posted = posted; else delete zone.posted;
    const spec = { ...W.spec };
    const cam = { ...c, id: cid, name, source: spec, enabled: q("#dtEnabled").checked, rules, zone,
      location: { ...(c.location || {}), lat: num("#dtLat"), lon: num("#dtLon"), road: val("#dtRoad"), km: num("#dtKm"), direction: val("#dtDir") } };
    if (spec.type === "file") { cam.loop = spec.loop !== false; cam.realtime = spec.realtime !== false; }
    await api(`/api/cameras/${enc(cid)}/config`, send("PUT", cam));
    if (R().toast) R().toast(t("src_saved"));
    const cb = W.opts.onSaved;
    closeWizard();
    try { if (R().loadCameras) await R().loadCameras(); } catch {}
    if (typeof cb === "function") cb(cid);
  }

  window.SourcesUI = { openWizard, describeSource };
})();
