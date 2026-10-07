# AI RADAR Latvija — valsts informācijas sistēmu integrācijas

Dokumenta versija: 2026-10-02 · Kods: `radar/integrations.py` · Konfigurācija: `config/system.yaml → integrations`

> **Statuss.** Visi adapteri darbojas `mock` režīmā (testa dati, nekādu reālu vaicājumu). Reālo
> saskarņu adreses, shēmas, autentifikācija un tiesiskais pamats **nav saskaņoti** ar iestādēm.
> Viss, kas atzīmēts ar **[PIEŅĒMUMS]**, ir projektētāja pieņēmums un jāprecizē, pirms tiek
> pieslēgta reāla sistēma. Primārie normatīvie akti (likumi.lv) jāpārbauda juristam.

## 1. Arhitektūra

```
Kamera / lietas pārbaude / lēmuma nosūtīšana
        │  query_context(purpose, case_id, user)        ← apstrādes nolūks (VDAR 30. pants)
        ▼
RegistryFacade.lookup(plate) ──► CsddVehicleRegistry  (CSDD TL reģistrs)
                              ├► OctaRegistry          (LTAB OCTA)
                              ├► InspectionRegistry    (CSDD tehniskā apskate)
                              └► WantedVehicles        (IeM IC / VP meklēšana)
RegistryFacade.foreign_owner()─► EucarisClient         (Dir. (ES) 2015/413, caur NKP)
Notifier.send_decision() ─────► EAdreseClient          (VDAA e-adrese)
        │
        └► ProcessingLog → tabula integration_queries (radar.db), numurs tikai HMAC pseidonīms
```

Katram adapterim ir kopīga bāze (`Adapter`):

| Funkcija | Īstenojums |
|---|---|
| Transports | `httpx`, TLS ≥ 1.2, **pāradresācijām neseko** (SSRF aizsardzība), tikai `https://` (izņemot `allow_insecure_http` testa vidē) |
| mTLS | `tls.client_cert` + `tls.client_key` (PEM), `tls.ca_bundle` iestādes CA ķēdei, atslēgas parole tikai no `key_password_env` / `key_password_file` |
| Autentifikācija | `none` · `bearer` (`token_env` / `token_file`) · `oauth2` client credentials (RFC 6749 §4.4): `client_secret_post`, `client_secret_basic`, `tls_client_auth` (RFC 8705); marķieris kešots līdz `expires_in − 60 s`, 401 → vienreizēja atjaunošana |
| Taimauti | `connect_timeout_s` (2 s), `timeout_s` (3 s), kopējais `deadline_s` (6 s) |
| Atkārtojumi | 429/500/502/503/504, taimauts, tīkla kļūda → eksponenciāls atkāpšanās laiks ar nejaušību (`backoff_s` 0,2 s … `backoff_max_s` 2 s), ievēro `Retry-After`, ne vairāk kā `retries` (2) |
| Ķēdes pārtraucējs | `breaker_failures` (5) kļūdas pēc kārtas → atvērts `breaker_reset_s` (30 s) → viens izmēģinājums |
| Kešatmiņa | LRU ar TTL: pozitīvie `cache_ttl_s` (3600 s), negatīvie `negative_cache_ttl_s` (300 s), `cache_max` (50 000) |
| Žurnāls | katrs vaicājums (arī kļūdainais): laiks, adapteris, operācija, **HMAC pseidonīms**, nolūks, tiesiskais pamats, lietas Nr., lietotājs, iznākums, latentums; kešatmiņas trāpījumi – pēc izvēles (`processing_log.log_cache_hits`) |
| Kļūdu semantika | kļūda **nekad** netiek interpretēta kā negatīvs rezultāts. OCTA/TA pārkāpums tiek ierosināts tikai pēc skaidras atbildes `valid: false`; 404 vai nepilna atbilde → `checks.<adapteris> = not_found / error`, lieta netiek veidota |
| Datu minimizācija | nederīgi OCR numuri reģistros netiek vaicāti; administratora savienojuma testa atbildē netiek atgriezti personas dati (tikai lauku nosaukumi) |

Apstrādes nolūki (`integrations.PURPOSES`): `violation_detection`, `violation_review`,
`decision_delivery`, `foreign_owner`, `wanted_check`, `system_test`. Nezināms nolūks → kļūda
(vaicājums netiek izpildīts).

Žurnāla apskate: `GET /api/legal/integrations/queries?adapter=&case_id=&plate=&since=` (supervisor,
auditor, admin; pati apskate tiek auditēta). Glabāšana: `processing_log.retention_days` (730 dienas
**[PIEŅĒMUMS]** – jāsaskaņo ar datu devēju līgumu prasībām).

## 2. Iestādes un nepieciešamais no katras

Vispārīgi no katras iestādes ir nepieciešams:

1. **Tiesiskais pamats un vienošanās** – starpiestāžu vienošanās / datu izsniegšanas līgums ar Valsts
   policiju (pārziņa) par konkrētiem datu laukiem, nolūkiem, glabāšanu un auditu.
2. **Saskarnes specifikācija** – OpenAPI/WSDL, lauku vārdnīca, kļūdu kodi, ātruma ierobežojumi, SLA,
   uzturēšanas logi.
3. **Testa vide** ar testa numuriem un testa sertifikātiem.
4. **Piekļuves dati** – klienta sertifikāts (mTLS) un/vai OAuth2 klienta ID/noslēpums; CA ķēde;
   IP adrešu atļaujas saraksts (ierīces izejošā adrese).
5. **Žurnalēšanas prasības** – kādus laukus (lietotājs, nolūks, lietas Nr.) iestāde sagaida pieprasījumā
   (piem. galvenēs) savam auditam.

**[PIEŅĒMUMS]** Valsts iestāžu datu apmaiņa parasti notiek caur VDAA Valsts informācijas sistēmu
savietotāju (VISS) vai iestādes publicētu API vārteju. Adapteri ir neatkarīgi no tā – jāiestata
`base_url`, `paths`, `tls`, `auth`.

### 2.1. CSDD – Transportlīdzekļu un to vadītāju valsts reģistrs (`csdd_vehicles`)

| | |
|---|---|
| Iestāde | Ceļu satiksmes drošības direkcija (CSDD) |
| Nolūks | TL identificēšana, kategorija/pilnā masa (ātruma ierobežojuma un soda tabulas izvēlei), īpašnieka (turētāja) noskaidrošana lēmumam (CSL 43.6 pants) |
| Tiesiskais pamats | Ceļu satiksmes likums (43.6, 43.7 pants); likums „Par fizisko personu datu apstrādi kriminālprocesā un administratīvā pārkāpuma procesā” – **[PIEŅĒMUMS, jāpārbauda]** |
| Pieprasījums | `GET {base_url}/vehicles/{plate}` (ceļš maināms `paths.vehicle`) **[PIEŅĒMUMS]** |
| Sagaidāmā atbilde | `{"make","model","category":"M1|N3|…","vclass"?, "mass_kg"|"max_mass_kg", "color","year","registered":bool, "owner":{"type","name","code"?,"address"?,"e_address":bool,"e_address_id"?}}` **[PIEŅĒMUMS]** |
| Nepieciešams no CSDD | lauku vārdnīca; vai pilnā masa ir „atļautā pilnā masa” (CSN 101.2. 7,5 t slieksnim); turētāja vs īpašnieka prioritāte; līzinga gadījumi; datu aktualitāte (vēsturisks stāvoklis pārkāpuma brīdī!) |

Svarīgi: atbildei jāatspoguļo stāvoklis **pārkāpuma brīdī** (īpašnieka maiņa pēc pārkāpuma).
Jāvienojas par parametru `at=<ISO laiks>` **[PIEŅĒMUMS]**.

### 2.2. LTAB – OCTA polišu datu bāze (`octa`)

| | |
|---|---|
| Iestāde | Latvijas Transportlīdzekļu apdrošinātāju birojs (LTAB) |
| Nolūks | Vai TL pārkāpuma dienā ir spēkā esoša OCTA polise (CSL 71. pants, owner_liability) |
| Tiesiskais pamats | Sauszemes transportlīdzekļu īpašnieku civiltiesiskās atbildības obligātās apdrošināšanas likums – **[PIEŅĒMUMS, jāpārbauda pants]** |
| Pieprasījums | `GET {base_url}/policies?plate=AB1234&date=YYYY-MM-DD` |
| Atbilde | **obligāti** `{"valid": true|false, "insurer"?, "policy"?, "valid_to"?}`. Bez Būla lauka `valid` atbilde tiek noraidīta kā kļūda. 404 = nav secinājuma |
| Nepieciešams no LTAB | vai pieprasījums iet tieši vai caur CSDD; pārrobežu (zaļās kartes) gadījumi; pagaidu reģistrācija; vēsturiskais stāvoklis datumā |

### 2.3. CSDD – valsts tehniskā apskate (`inspection`)

| | |
|---|---|
| Nolūks | Vai TL pārkāpuma dienā ir derīga tehniskā apskate (CSL 71. panta 1. daļa – **jāpārbauda**) |
| Pieprasījums | `GET {base_url}/inspections/{plate}` |
| Atbilde | `{"valid": bool}` vai `{"valid_until": "YYYY-MM-DD"}`; citādi – kļūda |
| Nepieciešams no CSDD | izņēmumi (TL nav ekspluatācijā, vēsturiskie TL, ārvalstīs veikta apskate); vai fiksēšana bez apturēšanas šim pārkāpumam vispār pieļaujama (`legal_lv.yaml: camera_enforceable: "check"`) |

### 2.4. Meklēšanā esošie TL (`wanted`)

| | |
|---|---|
| Iestāde | Iekšlietu ministrijas Informācijas centrs / Valsts policija **[PIEŅĒMUMS]** |
| Nolūks | Operatīvs brīdinājums par meklēšanā esošu TL (nevis administratīvais sods) |
| Pieprasījums | `GET {base_url}/wanted/{plate}` → `{"wanted": bool, "reference"?}` |
| Nepieciešams | atsevišķs tiesiskais pamats un nolūks (`wanted_check`), trauksmju glabāšanas termiņš, kas saņem trauksmi; SIS II izmantošana tikai caur VP |

### 2.5. EUCARIS – ārvalstu TL īpašnieks (`eucaris`)

| | |
|---|---|
| Tiesiskais pamats | Direktīva (ES) 2015/413 (pārrobežu informācijas apmaiņa par ceļu satiksmes drošības pārkāpumiem), 4. pants; nacionālais kontaktpunkts (NKP) |
| Iestāde | Latvijas NKP – **[PIEŅĒMUMS: CSDD]**; AI RADAR EUCARIS tieši neizsauc, tikai NKP starpniekservisu |
| Pieprasījums | `POST {base_url}/vehicle-owner-inquiries` `{"country":"LT","plate":"ABC123","reference_time":ISO,"offence":"speeding"}` |
| Ierobežojumi | tikai ES dalībvalstis (`EucarisClient.COUNTRIES`); valsts kods jānorāda operatoram (OCR neidentificē valsti droši); tikai direktīvas pārkāpumu veidi |
| Nepieciešams no NKP | piekļuve CBE lietotnei / API, atbildes shēma, informācijas vēstules veidne (direktīvas II pielikums) |

### 2.6. VDAA e-adrese – lēmuma paziņošana (`eadrese`)

| | |
|---|---|
| Tiesiskais pamats | Oficiālās elektroniskās adreses likums; Administratīvās atbildības likums (lēmuma paziņošana) – **jāpārbauda** |
| Pieprasījums | `POST {base_url}/messages` `{"recipient":"<e_address_id>","subject","reference":<lietas Nr.>,"attachments":[{"name","content_type":"application/pdf","sha256","content_base64"}]}` → `{"message_id"}` **[PIEŅĒMUMS]** |
| Ierobežojumi | ≤ 20 MB; neizdošanās → izņēmums, lieta **netiek** atzīmēta kā nosūtīta |
| Nepieciešams no VDAA | iestādes e-adreses konts sūtītājam; integrācijas sertifikāts; vai dokumentam nepieciešams kvalificēts e-zīmogs (eIDAS) – pašreizējais PDF ir parakstīts ar ierīces HMAC, **nevis** kvalificētu e-zīmogu; papīra paziņojuma alternatīva personām bez e-adreses |

## 3. Konfigurācijas piemērs (`config/system.yaml`)

```yaml
integrations:
  notify: mock                  # mock | eadrese
  webhooks: []
  common:
    timeout_s: 3
    connect_timeout_s: 2
    retries: 2
    backoff_s: 0.2
    backoff_max_s: 2
    deadline_s: 6
    breaker_failures: 5
    breaker_reset_s: 30
    cache_ttl_s: 3600
    negative_cache_ttl_s: 300
  processing_log:
    retention_days: 730         # [PIEŅĒMUMS] jāsaskaņo ar datu devējiem
    log_cache_hits: false
  csdd_vehicles:
    type: http                  # mock | http | disabled
    base_url: "https://api.example-csdd.lv/radar/v1"     # [PIEŅĒMUMS] – CSDD izsniegs
    paths: {vehicle: "/vehicles/{plate}"}
    tls:
      ca_bundle: "C:/AIRadarData/keys/csdd-ca.pem"
      client_cert: "C:/AIRadarData/keys/radar-csdd.crt.pem"
      client_key: "C:/AIRadarData/keys/radar-csdd.key.pem"
      key_password_env: "AIRADAR_CSDD_KEY_PASSWORD"
    auth:
      type: oauth2
      token_url: "https://auth.example-csdd.lv/oauth2/token"
      client_id: "vp-ai-radar"
      client_secret_env: "AIRADAR_CSDD_CLIENT_SECRET"   # noslēpums tikai vides mainīgajā vai failā
      auth_method: client_secret_post                    # vai tls_client_auth (mTLS, RFC 8705)
      scope: "vehicle.read owner.read"
  octa:       {type: mock}
  inspection: {type: mock}
  wanted:     {type: disabled}
  eucaris:    {type: mock}
  eadrese:    {type: mock}
```

Noslēpumus **nedrīkst** rakstīt YAML failā (mantotais `token:` joprojām tiek atbalstīts, bet žurnālā
parādās brīdinājums). Vecā forma `registry: {type: http, url, token}` automātiski tiek pārveidota par
`csdd_vehicles`.

## 4. Pārbaude un uzraudzība

* `GET /api/legal/integrations` – adapteru stāvoklis (režīms, mTLS, autentifikācija, pārtraucējs,
  kešatmiņa, kļūdas) bez noslēpumiem un bez URL akreditācijas datiem.
* `POST /api/legal/integrations/{key}/test` – tikai administratoram, nolūks `system_test`, testa numurs;
  atbildē tikai iznākums un lauku nosaukumi.
* Kļūdu gadījumā kamera turpina darbu; OCTA/TA lietas netiek veidotas (nav secinājuma).

## 5. Atvērtie jautājumi (jāatrisina pirms ražošanas)

1. Starpiestāžu vienošanās ar CSDD, LTAB, IeM IC, VDAA; DPIA papildinājums par katru datu plūsmu.
2. Vēsturiskā stāvokļa vaicājumi (īpašnieks/OCTA/TA pārkāpuma brīdī).
3. Pilnās masas definīcija 7,5 t slieksnim un „masa nav zināma” politika (`unknown_mass_policy`).
4. Kvalificēts elektroniskais zīmogs lēmumiem (eIDAS) un laika zīmogs.
5. Ārvalstu numuru valsts noteikšana (operatora ievade) un EUCARIS informācijas vēstules valodas.
6. Ātruma ierobežojumi un apjomi (rate limits), lai kameru plūsma nepārslogotu valsts sistēmas –
   kešatmiņas TTL jāsaskaņo ar datu aktualitātes prasībām.
