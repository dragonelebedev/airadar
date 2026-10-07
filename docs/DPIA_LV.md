# Novērtējums par ietekmi uz datu aizsardzību (DPIA)

## AI RADAR Latvija — automatizēta ceļu satiksmes pārkāpumu fiksēšana

| | |
|---|---|
| Dokumenta versija | 0.9 (projekts), 2026-10-02 |
| Sistēmas versija | prototips (FastAPI + YOLO11s/ByteTrack + fast-alpr); koda SHA-256 – pierādījumu manifestā |
| Pārzinis | Valsts policija **[PIEŅĒMUMS – jāapstiprina]** |
| Iesaistītās iestādes | CSDD (TL reģistrs, CSL 43.7 deleģējums), LTAB (OCTA), VDAA (e-adrese), IeM IC (meklēšana) |
| Datu aizsardzības speciālists (DAS) | _vārds, uzvārds, kontakti – jāaizpilda_ |
| Sagatavoja | _projekta komanda_ |
| Pārskatīšana | ne retāk kā reizi gadā un pirms katras būtiskas izmaiņas (jauns pārkāpuma veids, jauna integrācija, jauns modelis) |

> **Juridiskā piezīme.** Atsauces uz normatīvajiem aktiem ir sagatavotas bez piekļuves likumi.lv
> konsolidētajām redakcijām (2026-10-02 nebija pieejamas). Pirms apstiprināšanas DAS un juristam
> jāpārbauda katra atsauce. Atzīmes **[PIEŅĒMUMS]** apzīmē neapstiprinātus faktus.

---

## 1. Kopsavilkums

AI RADAR ir stacionāra/pārvietojama videokameru sistēma, kas ar datorredzi nosaka transportlīdzekļus,
mēra to ātrumu, nolasa valsts reģistrācijas numura zīmes un fiksē pārkāpumus (ātrums, sarkanā gaisma,
sabiedriskā transporta josla, OCTA/TA neesamība u.c.). Pārkāpuma gadījumā tiek izveidota parakstīta
pierādījumu pakete, ko **vienmēr pārbauda amatpersona**; lēmums tiek sagatavots TL īpašniekam (turētājam)
saskaņā ar CSL 43.6 pantu un nosūtīts uz e-adresi.

Apstrāde ir **sistemātiska publiski pieejamas vietas uzraudzība plašā mērogā ar jaunām tehnoloģijām
(mākslīgais intelekts)**, tādēļ DPIA ir obligāts. Pēc pasākumu ieviešanas atlikušais risks novērtēts kā
**vidējs**; pirms ražošanas jāizpilda 13. sadaļas rīcības plāns (īpaši: lietu glabāšanas termiņi,
kvalificēts e-zīmogs, atslēgu pārvaldība, metroloģiskā verificēšana).

## 2. DPIA nepieciešamība un piemērojamais regulējums

| Kritērijs | Izvērtējums |
|---|---|
| VDAR 35. panta 3. punkta c) apakšpunkts – publiski pieejamas zonas sistemātiska uzraudzība plašā mērogā | **Jā** – ceļi, visi garāmbraucošie TL |
| VDAR 35. panta 3. punkta a) – automatizēta apstrāde ar juridiskām sekām | Daļēji – sods tiek piemērots tikai pēc amatpersonas pārbaudes (nav tikai automatizēta lēmuma, VDAR 22. pants), bet automatizācija būtiski ietekmē lēmumu |
| DVI saraksts par apstrādes darbībām, kurām nepieciešams DPIA (VDAR 35. panta 4. punkts) | Jauna tehnoloģija (MI), sistemātiska uzraudzība, datu salīdzināšana no vairākiem avotiem (reģistri) – **jāpārbauda aktuālajā DVI sarakstā** |
| Direktīva (ES) 2016/680 un Fizisko personu datu apstrādes kriminālprocesā un administratīvā pārkāpuma procesā likums (likumi.lv id 308278) | Administratīvā pārkāpuma procesa datu apstrādei (fiksēšana, lēmums) piemērojams šis likums, nevis VDAR; tajā paredzēts līdzvērtīgs ietekmes novērtējums **[pants jāpārbauda]**. VDAR attiecas uz apmācības datiem, statistiku, lietotāju kontiem un sistēmas drošību |
| Mākslīgā intelekta akts (Regula (ES) 2024/1689) | Tiesībaizsardzības lietojumi var būt augsta riska MI sistēmas (III pielikums) – jāizvērtē atsevišķi **[PIEŅĒMUMS]** |

## 3. Apstrādes apraksts

### 3.1. Sistēmas sastāvdaļas

| Komponente | Funkcija | Personas dati |
|---|---|---|
| Kameras (RTSP/ONVIF/Nest u.c.) | video plūsma | attēli ar TL, numuriem, cilvēkiem |
| Detektors YOLO11s + ByteTrack | TL atrašana un izsekošana | īslaicīgi atmiņā |
| Ātruma mērīšana (homogrāfija, regresija, virtuālās cilpas) | ātrums, nenoteiktība σ | ātrums, laiks, vieta |
| ANPR (fast-alpr: detektors + OCR) | numura nolasīšana, balsošana | numurs |
| Atribūti (kategorija, krāsa, izmēri), ReID iezīmes | smagā TL klase, vidējā ātruma posmi | TL izskata vektori (īslaicīgi) |
| Reģistru adapteri | TL dati, īpašnieks, OCTA, TA, meklēšana | īpašnieka identitāte, adrese, e-adrese |
| Pierādījumu modulis | attēli, klips, manifests, HMAC ķēde, PDF | viss lietas saturs |
| Operatora konsole (LV/RU/EN) | pārbaude, apstiprināšana, nosūtīšana | lietotāju darbības |
| Apmācības datu vācējs | modeļu uzlabošana | aizmiglots attēlu izlases kopums |
| Metroloģijas modulis | lauka pārbaude ar atsauces ierīci | ātrumi, laiki, numura pseidonīms (pēc izvēles) |

Visi dati glabājas **ierīcē** (`system.data_dir`, ārpus mākoņa sinhronizētām mapēm). Ārējās plūsmas – tikai
uz 2. sadaļā minētajām iestādēm.

### 3.2. Datu subjekti

* TL vadītāji un īpašnieki (turētāji) – gan pārkāpēji, gan nepārkāpēji;
* pasažieri, gājēji, velosipēdisti, citu TL vadītāji, kas nejauši redzami kadrā;
* sistēmas lietotāji (operatori, vecākie inspektori, auditori, administratori);
* metroloģiskās pārbaudes veicēji.

### 3.3. Datu kategorijas

| Kategorija | Piemēri | Kur |
|---|---|---|
| Attēli un video | pārskata kadrs, numura izgriezums, ≤ 3 s klips | `evidence/…` (tikai pārkāpumiem), `transient/` |
| Identifikatori | numura zīme (atklāti – tikai lietā); HMAC pseidonīms (caurbraucieni, žurnāli) | `violations`, `passages`, `integration_queries` |
| Mērījumi | ātrums, σ, metode, atskaitījumi, vieta, laiks, josla | lieta, `passages` |
| Reģistra dati | marka, modelis, kategorija, pilnā masa, īpašnieks (vārds/nosaukums, kods, adrese, e-adrese), OCTA, TA | lieta (`registry`) |
| Lēmuma dati | sankcija, juridiskā kvalifikācija, statuss, pārbaudītāji | `violations`, `audit` |
| Lietotāju dati | lietotājvārds, loma, sesijas, IP adrese, darbības | `users`, `sessions`, `audit` |
| Apmācības dati | izlases kadri (cilvēki aizmigloti), numuru izgriezumi, iezīmes | `datasets/…` |
| Anonīma statistika | skaits pa klasēm, ātrumu histogrammas | `traffic_stats` |

Īpašu kategoriju dati (VDAR 9. pants) netiek apstrādāti mērķtiecīgi; tie var nejauši parādīties attēlos
(piem. reliģiski simboli, veselības stāvoklis) – mazina aizmiglošana un ierobežota piekļuve.

## 4. Nolūki un tiesiskais pamats

| # | Nolūks | Tiesiskais pamats **[jāpārbauda]** | Personas dati |
|---|---|---|---|
| 1 | Ātruma pārkāpumu fiksēšana bez apturēšanas un lēmums TL īpašniekam | CSL 43.6 pants (tehniskie līdzekļi, īpašnieka atbildība), 55. pants; AAL; PDAK likums | attēli, numurs, ātrums, reģistra dati |
| 2 | Citi kamerā fiksējami pārkāpumi (sarkanā gaisma, sab. transporta josla, apstāšanās) | CSL 43.6, 52., 54., 57. pants; MK noteikumi Nr. 200 (2014) **[id jāpārbauda]** | tie paši |
| 3 | OCTA/TA neesamības konstatēšana | CSL 71. pants; OCTA likums; pieļaujamība bez apturēšanas – **jāsaskaņo** (`camera_enforceable: check`) | numurs, reģistra dati |
| 4 | Meklēšanā esošu TL brīdinājumi | likums „Par policiju” **[PIEŅĒMUMS]** | numurs, attēls, vieta, laiks |
| 5 | Vidējā ātruma posmu kontrole | CSL 43.6; ieejas ieraksts – pseidonīms ≤ 2 h | pseidonīms, ReID vektori |
| 6 | Lēmuma paziņošana | Oficiālās elektroniskās adreses likums; AAL | īpašnieka e-adrese |
| 7 | Ārvalstu TL īpašnieka noskaidrošana | Direktīva (ES) 2015/413 (EUCARIS) | numurs, valsts, īpašnieks |
| 8 | Ierīces metroloģiskā kontrole | likums „Par mērījumu vienotību” (atsaucei); pierādījumu ticamība | ātrumi, laiki, pseidonīms |
| 9 | Modeļu apmācība un kvalitātes uzlabošana | VDAR 6. panta 1. punkta e) (sabiedrības interesēs / oficiālo pilnvaru īstenošana) – **jāapstiprina DAS**; alternatīva – sintētiski dati | aizmigloti attēli, numuru izgriezumi |
| 10 | Anonīma satiksmes statistika | nav personas dati (agregāti) | — |
| 11 | Sistēmas drošība, audits, piekļuves kontrole | VDAR 32. pants; PDAK likuma žurnalēšanas prasības | lietotāju dati, IP |

Apstrāde citiem nolūkiem (piem. personu kustības izsekošana, komerciāla izmantošana) ir **aizliegta**;
integrācijas adapteri atsaka vaicājumu ar nezināmu nolūku.

## 5. Datu plūsmas

```
[Kamera] → (atmiņa) detektors/izsekotājs → ātrums + numurs
   │
   ├─ nepārkāpējs → passages: pseidonīms(numurs), ātrums, klase, josla → dzēš pēc 24 h
   │                 (metrology_passages – tikai atvērtas pārbaudes sesijas laikā, 72 h)
   │
   └─ pārkāpuma kandidāts → reģistri (CSDD/LTAB/TA/meklēšana; nolūks + lietas Nr. žurnālā)
          → pierādījumu pakete (attēli ar aizmiglotiem citiem numuriem un cilvēkiem, klips,
            manifests ar kalibrācijas/programmatūras/metroloģijas atsaucēm, HMAC ķēde)
          → operators pārbauda → (virs 300 EUR – četru acu princips) → apstiprināts / noraidīts
          → PDF lēmums → e-adrese (VDAA) → statuss "nosūtīts"
          → noraidīts → pierādījumi dzēsti pēc 30 dienām (statuss "purged", numurs dzēsts)
[Apmācības vācējs] → aizmigloti izlases kadri → datasets (tikai admin) → dzēš 30/365 d
[Integrāciju žurnāls] → integration_queries (pseidonīms, nolūks, lietotājs) → dzēš pēc 730 d
```

Pārsūtīšana uz trešajām valstīm: **nav**. EUCARIS – tikai ES dalībvalstu iestādēm caur NKP.

## 6. Glabāšanas termiņi (atbilst konfigurācijai)

| Dati | Termiņš | Konfigurācija | Mehānisms |
|---|---|---|---|
| Nepārkāpēju caurbraucieni (pseidonīms, ātrums) | **24 h** | `privacy.passage_retention_hours` | `DB.purge_expired()` ik minūti |
| Posmu kontroles ieejas atbilstība, ReID vektori | **2 h** | `privacy.section_match_window_hours` | `attr_hooks.purge()` |
| Metroloģijas caurbraucieni | **72 h**, tikai atvērtas sesijas laikā | `metrology.passage_retention_hours`, `metrology.capture` | `metrology.purge()` |
| Noraidītu lietu pierādījumi | **30 dienas** pēc pārbaudes | `privacy.rejected_retention_days` | `_housekeeping()` → statuss `purged` |
| Apstiprinātas / nosūtītas lietas | **NAV NOTEIKTS – atvērts jautājums** | — | jānosaka pēc AAL noilguma, pārsūdzības termiņiem un VP lietu nomenklatūras |
| Integrāciju apstrādes žurnāls | **730 dienas** **[PIEŅĒMUMS]** | `integrations.processing_log.retention_days` | fona dzēšana ik stundu |
| Audita žurnāls | **NAV NOTEIKTS** | — | jānosaka (ieteikums: ≥ lietu glabāšanas termiņš) |
| Apmācības dati: nepārbaudīti / iezīmēti | **30 / 365 dienas** | `training.retention_days`, `verified_retention_days` | `purge_retention()` |
| Lietotāju sesijas | līdz derīguma beigām | — | `purge_expired()` |
| Metroloģijas protokoli | līdz ierīces ekspluatācijas beigām + pārsūdzību termiņš **[PIEŅĒMUMS]** | — | manuāli |
| Anonīma statistika | neierobežoti | — | nav personas dati |

## 7. Pseidonimizācija

* Numura zīme caurbraucienos, posmu kontrolē un integrāciju žurnālā tiek glabāta tikai kā
  **HMAC-SHA256(ierīces atslēga, normalizēts numurs)**. Atslēga (`keys/plate_pseudonym.key`, 256 biti)
  tiek ģenerēta ierīcē un nekad netiek nosūtīta.
* Pseidonimizēti dati **joprojām ir personas dati** (VDAR 4. panta 5. punkts, 26. apsvērums): ar atslēgu
  numuru var atjaunot pārlases ceļā (LV numuru telpa ir neliela). Tādēļ atslēgai piemēro tādu pašu
  aizsardzību kā pierādījumu paraksta atslēgai (13. sadaļa – HSM/TPM vai šifrēts disks).
* Atslēgas maiņa pārtrauc posmu kontroles sasaisti un žurnālu meklēšanu pēc numura – jāveic plānoti.
* API neatgriež pseidonīmus (metroloģijas un žurnāla saskarnēs tikai pazīme `has_plate`).

## 8. Aizmiglošana un datu minimizācija

* `privacy.blur_persons: true` – detektora atrastie gājēji un velosipēdisti pierādījumu pārskata kadrā
  aizmiglojas; `privacy.blur_other_plates: true` – citu TL numuru apgabali aizmiglojas.
  **Ierobežojums:** personas TL salonā (vadītājs, pasažieri) netiek automātiski aizmiglotas, jo tās
  detektors neatrod kā atsevišķus objektus – sk. R11 un A10.
* Apmācības datos sejas aizmiglojas **pirms** saglabāšanas (`training.blur_persons: faces`; iespējams
  `full`; vērtība `none` ražošanā nav pieļaujama).
* Pārkāpuma pierādījumos glabājas tikai nepieciešamais: 1 pārskata kadrs, numura izgriezums, ≤ 3 s klips.
* Nederīgi OCR numuri reģistros netiek vaicāti; OCTA/TA lietas veido tikai ar `registry_min_confidence ≥ 0,8`.
* Kļūda reģistra vaicājumā nekad netiek interpretēta kā negatīvs rezultāts (nav „nav polises” bez
  skaidras atbildes `valid: false`).
* Publiskā pierādījumu verifikācija (`legal.public_verify`) pēc noklusējuma **izslēgta**; ja ieslēgta –
  atbild tikai ar integritātes statusu, pārkāpuma veidu un datumu, bez numura un personas datiem,
  ar pieprasījumu skaita ierobežojumu un 80 bitu kodu.

## 9. Piekļuves kontrole un audits

| Loma | Tiesības |
|---|---|
| operator | lietu apskate un pirmā pārbaude |
| supervisor | apstiprināšana/noraidīšana, kalibrācija, metroloģijas sesijas un protokoli |
| auditor | tikai lasīšana: audits, integritāte, integrāciju žurnāls |
| admin | lietotāji, konfigurācija, apmācības dati, integrāciju tests, metroloģijas kritēriji |

* `review.auto_approve: false` – katru lēmumu apstiprina amatpersona; virs `four_eyes_above_eur` (300 EUR)
  nepieciešami divi apstiprinātāji.
* **Prototipa ierobežojums:** lietu apstiprināšanas/nosūtīšanas API (`/api/violations/{id}/review`) pašlaik
  pārbauda tikai autentifikāciju, nevis lomu – tabulā aprakstītais lomu sadalījums jāievieš tehniski (A12).
* Visas darbības (pieteikšanās, lietas skatīšana, apstiprināšana, nosūtīšana, kalibrācija, metroloģija,
  integrāciju žurnāla apskate) tiek ierakstītas tabulā `audit` ar lietotāju un IP.
* Integrāciju vaicājumi – atsevišķs apstrādes žurnāls (kas, kad, kāpēc, kura lieta) – VDAR 30. pants /
  PDAK likuma žurnalēšanas prasības.
* Pierādījumu integritāte: SHA-256 visiem failiem, manifesta jaucējvērtība, ķēde (`prev_hash`) un
  HMAC-SHA256 paraksts; PDF satur verifikācijas kodu un QR kodu.
* Sākotnējā administratora parole tiek ģenerēta nejauši; organizatoriski tā jānomaina pēc pirmās
  pieteikšanās un fails `INITIAL_ADMIN_PASSWORD.txt` jādzēš (tehniski piespiedu maiņa prototipā nav ieviesta).

## 10. Apmācības datu pārvaldība

* Prototipā vākšana pēc noklusējuma **ieslēgta** (`training.enabled: true`,
  `default_camera_enabled: true`); pārvalda tikai administrators. **Ražošanā** jāiestata
  `default_camera_enabled: false` un jāieslēdz tikai konkrētām kamerām ar dokumentētu pamatojumu (A11).
* Pilnajos kadros numuri pēc noklusējuma netiek aizmigloti (`blur_plates_in_frames: false`), jo tie ir
  nepieciešami detektora apmācībai; numuru izgriezumi tiek vākti ANPR apmācībai (≤ 3 no viena TL).
  Tādēļ apmācības kopa satur personas datus un uz to attiecas tie paši piekļuves un termiņu ierobežojumi.
* Kvota (`quota_gb`, 20 GB), glabāšanas termiņi (30/365 d), dublikātu novēršana (pHash), aizmiglošana
  pirms saglabāšanas.
* Datu kopas apraksts (`DATA_CARD.md`) – nolūks, avoti, klases, ierobežojumi.
* Dati neatstāj ierīci; apmācība notiek lokāli; modeļu faili tiek identificēti ar SHA-256 un ierakstīti
  katrā pierādījumu manifestā un PDF (izsekojamība, kurš modelis pieņēma lēmumu).
* Jaunu modeli drīkst ieviest tikai pēc metroloģiskās lauka pārbaudes (`radar/metrology.py`) un ANPR
  precizitātes pārbaudes uz atlikto testa kopu.
* Kvalitātes uzraudzība: kļūdu īpatsvars pa diennakts laiku, laikapstākļiem, TL klasēm (neobjektivitātes
  risks – piem. netīri numuri, ārvalstu numuri, motocikli).

## 11. Datu subjektu tiesības

* Informēšana: ceļa zīmes/informatīvās plāksnes par automātisku fotoradaru **[jāprecizē CSN prasības]**;
  privātuma paziņojums VP tīmekļvietnē; lēmumā – pierādījumu un pārsūdzības informācija.
* Piekļuve: lēmuma adresāts saņem pierādījumus (attēlus, mērījumu, metodi, nenoteiktību, kalibrācijas un
  metroloģijas atsauces); citām tiesībām – ierobežojumi saskaņā ar PDAK likumu administratīvā pārkāpuma
  procesā **[jāpārbauda]**.
* Labošana: amatpersona var noraidīt lietu (nepareizs numurs, klase, īpašnieka maiņa).
* Nepārkāpējiem: dati ir pseidonimizēti un tiek dzēsti pēc 24 h – praktiski nav identificējami (VDAR 11. pants).

## 12. Riska novērtējums

Varbūtība (V) un smagums (S): 1 – zems, 2 – vidējs, 3 – augsts. Risks = V × S.

| # | Risks datu subjektiem | V | S | R | Pasākumi | Atl. R |
|---|---|---|---|---|---|---|
| R1 | Nepareizi nolasīts numurs → sods nevainīgai personai | 2 | 3 | 6 | OCR balsošana, ticamības sliekšņi, reģistra marka/modelis/krāsa salīdzināšana, cilvēka pārbaude, četru acu princips | 2 |
| R2 | Ātruma mērījuma kļūda → nepamatots sods | 2 | 3 | 6 | ticamības pārbaudes (lēcieni, apstāšanās), atskaitījums 3 km/h / 3 % + 2σ, noapaļošana uz leju, metroloģiskā lauka pārbaude ar kritēriju „inkriminējamais ≤ atsauce”, kalibrācijas versija un jaucējvērtība pierādījumos | 3 |
| R3 | Nepareiza smagā TL klase → bargāks ierobežojums/sods | 2 | 2 | 4 | 7,5 t slieksnis, klase pēc reģistra pilnās masas, video klasifikācija tikai ar augstu ticamību, piezīme lietā | 2 |
| R4 | Nepārbaudīti soda apmēri/normas → nelikumīgs lēmums | 2 | 3 | 6 | `verified` statuss katrai normai, lietā karogs `sanction_unverified`, juridiska pārbaude pirms ražošanas | 3 |
| R5 | Visu garāmbraucēju kustības izsekošana (funkciju paplašināšana) | 2 | 3 | 6 | tikai pseidonīmi, 24 h/2 h dzēšana, nav meklēšanas API pēc numura caurbraucieniem, nolūku žurnāls, audits | 2 |
| R6 | Nesankcionēta piekļuve / datu noplūde no ierīces | 2 | 3 | 6 | lomas, sesijas, TLS, datu mape ārpus OneDrive, atslēgas ierīcē; **jāievieš**: diska šifrēšana, HSM/TPM, ugunsmūris, ielāpu pārvaldība | 3 |
| R7 | Pseidonimizācijas atslēgas kompromitēšana → numuru atjaunošana | 1 | 3 | 3 | atslēga tikai ierīcē, failu tiesības; **jāievieš** HSM/TPM un rotācijas procedūra | 2 |
| R8 | Reģistru vaicājumu ļaunprātīga izmantošana (ziņkārība) | 2 | 2 | 4 | nolūks + lietas Nr. + lietotājs katram vaicājumam, nezināms nolūks atteikts, žurnāla apskate auditēta, admin tests bez personas datiem | 1 |
| R9 | Pierādījumu viltošana vai apstrīdēšana | 1 | 3 | 3 | SHA-256 + ķēde + HMAC, QR verifikācija; **jāievieš** kvalificēts e-zīmogs un laika zīmogs (eIDAS) | 2 |
| R10 | Testa (mock) dati nonāk reālā lēmumā | 1 | 3 | 3 | mock dati marķēti „MOCK (testa dati, nav CSDD)”, http adapteriem nav mock rezerves, reģistra režīms redzams konsolē | 1 |
| R11 | Trešo personu (gājēju, pasažieru) attēli pierādījumos | 3 | 1 | 3 | gājēju/velosipēdistu un citu numuru aizmiglošana, minimāls kadru skaits; **salona personas netiek aizmiglotas** (A10) | 2 |
| R12 | Apmācības datos personas dati (numuri, aizmigloti cilvēki) | 3 | 2 | 6 | sejas aizmiglotas, tikai admin, kvota, 30/365 d termiņi, dati neatstāj ierīci; vākšana jāierobežo (A11) | 2 |
| R13 | Algoritmiska neobjektivitāte (nakts, laikapstākļi, ārvalstu/netīri numuri) | 2 | 2 | 4 | cilvēka pārbaude, kvalitātes uzraudzība pa apstākļiem, aktīvā mācīšanās, metroloģija dažādos apstākļos | 2 |
| R14 | Lēmums nosūtīts nepareizam adresātam / nenosūtīts | 1 | 2 | 2 | e-adreses kļūda → lieta netiek atzīmēta kā nosūtīta; vēsturiskā īpašnieka vaicājums **[jāsaskaņo ar CSDD]** | 1 |
| R15 | Publiskā verifikācija kā informācijas avots | 1 | 2 | 2 | izslēgta pēc noklusējuma, minimāla atbilde, ātruma ierobežojums, 80 bitu kods | 1 |
| R16 | Lietu un audita datu glabāšana ilgāk nekā nepieciešams | 3 | 2 | 6 | **atvērts** – jānosaka termiņi un automātiska dzēšana | 6 → 2 pēc ieviešanas |

## 13. Rīcības plāns (pirms ražošanas)

| # | Pasākums | Atbildīgais | Termiņš |
|---|---|---|---|
| A1 | Noteikt apstiprinātu/nosūtītu lietu un audita žurnāla glabāšanas termiņus; ieviest automātisku dzēšanu | VP + DAS | pirms ražošanas |
| A2 | Juridiski pārbaudīt `config/legal_lv.yaml` pret likumi.lv (soda apmēri, CSL 43.6, OCTA/TA pieļaujamība) | VP Juridiskā pārvalde | pirms ražošanas |
| A3 | LNMC tipa apstiprināšana un verificēšana; regulāra lauka pārbaude (`/api/metrology`) | ierīces turētājs | pirms ražošanas, tad katru gadu |
| A4 | Starpiestāžu vienošanās (CSDD, LTAB, IeM IC, VDAA), reālo saskarņu specifikācijas | VP | pirms integrācijas |
| A5 | Kvalificēts elektroniskais zīmogs un laika zīmogs lēmumiem | VP + VDAA | pirms ražošanas |
| A6 | Diska šifrēšana, HSM/TPM atslēgām, atslēgu rotācija, rezerves kopijas, ielāpu politika | IT drošība | pirms ražošanas |
| A7 | Privātuma paziņojums, informatīvās zīmes | VP komunikācija | pirms ražošanas |
| A8 | MI akta (2024/1689) atbilstības izvērtējums | VP + DAS | pirms ražošanas |
| A9 | Kvalitātes un neobjektivitātes uzraudzības ziņojums reizi ceturksnī | ierīces turētājs | regulāri |
| A10 | Salona personu (vējstikla apgabala) aizmiglošana pierādījumos, atstājot numuru un TL | izstrādātājs | pirms ražošanas |
| A11 | Apmācības datu vākšana: `default_camera_enabled: false`, pamatojums katrai kamerai, `blur_persons ≠ none` | administrators + DAS | pirms ražošanas |
| A12 | Lomu pārbaude lietu apstiprināšanai/nosūtīšanai (auditors – tikai lasīšana) | izstrādātājs | pirms ražošanas |

## 14. DAS atzinums un konsultācija ar DVI

* DAS atzinums: _jāaizpilda_.
* Ja pēc 13. sadaļas pasākumu ieviešanas kāds risks paliek **augsts** (R ≥ 6), pirms apstrādes sākšanas
  jākonsultējas ar Datu valsts inspekciju (VDAR 36. pants / PDAK likuma atbilstošā norma).

## 15. Atlikušā riska novērtējums un secinājums

Pēc esošajiem tehniskajiem pasākumiem (pseidonimizācija, īsi termiņi, aizmiglošana, cilvēka pārbaude,
konservatīva mērījumu inkriminācija, integritātes ķēde, nolūku žurnāls) atlikušais risks ir **vidējs**.
Galvenie atlikušie riski: neatrisināti lietu glabāšanas termiņi (R16), nepārbaudītas tiesību normas (R4),
atslēgu aizsardzība (R6/R7) un metroloģiskās verificēšanas neesamība (R2). Ražošanas lietošana
pieļaujama tikai pēc A1–A6 izpildes.

| Apstiprināja | Vārds, uzvārds | Datums | Paraksts |
|---|---|---|---|
| Pārziņa pārstāvis | | | |
| Datu aizsardzības speciālists | | | |
| Informācijas drošības vadītājs | | | |
