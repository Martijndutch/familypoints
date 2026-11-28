Hier is het volledige, technisch uitgewerkte **Functioneel & Technisch Ontwerp (`FUNCTIONEEL_ONTWERP.md`)** voor de implementatie van **FamilyPoints** als Home Assistant Custom Integration (geschikt voor HACS) in Visual Studio Code.

---

# Functioneel & Technisch Ontwerp: FamilyPoints voor Home Assistant

## 1. Architectuur & Uitgangspunten

* **Integratiedomein:** `familypoints` (`custom_components/familypoints`)
* **Taal:** Volledig Nederlandstalig (Config Flow, Options Flow, Services, Entiteiten, Companion App notificaties en Lovelace UI).
* **Identiteit & Autorisatie:**
* Gebruikt uitsluitend bestaande Home Assistant-gebruikers (`hass.auth`). Er bestaan geen losse profielen zonder HA-account.
* Elke actie leest `context.user_id` uit. Kinderen kunnen technisch alleen hun eigen taken afmelden, eigen spaardoel kiezen en met eigen saldo beloningen inwisselen. Backend-validatie blokkeert ongeautoriseerde service-aanroepen met `HomeAssistantError` / `Unauthorized`.


* **Notificaties:** Verloopt via `notify.mobile_app_*` met directe actieknoppen (*Actionable Notifications*) en afbeeldingen.
* **Data-opslag & Boodschappenlijst:**
* Persistente data in `/config/.storage/familypoints` via `homeassistant.helpers.storage.Store` (met versiebeheer en migratie-hook).
* Gedeelde boodschappenlijst als native `TodoListEntity` (`todo.familypoints_boodschappen`), zodat items in zowel de FamilyPoints-kaart als de standaard HA-app en via spraak (Assist) werken.


* **Automatische Frontend-registratie:** `__init__.py` registreert `/familypoints/familypoints-card.js` via `StaticPathConfig` en voegt de resource automatisch toe aan Lovelace (`lovelace.resources`), zodat handmatige YAML-registratie overbodig is.

---

## 2. Gebruikersrollen & Rechtenmatrix

| Rol | Standaard suggestie bij setup | Rechten & Mogelijkheden |
| --- | --- | --- |
| **`ouder`** | `ha_user.is_admin == True` | • HA-gebruikers koppelen aan gezinsprofielen en rollen wijzigen |



• `notify.mobile_app_*` services per gezinslid koppelen



• Taaksjablonen en herhalingsschema's aanmaken, wijzigen en verwijderen



• Beloningen beheren en ingewisselde beloningen als *Uitgekeerd* afhandelen



• Ingediende taken goedkeuren of afkeuren (met feedbacktekst)



• Handmatig bonus- of strafpunten toekennen aan elk kind



• Boodschappenlijst beheren en afgevinkte items opschonen |
| **`kind`** | `ha_user.is_admin == False` | • Eigen openstaande taken bekijken en afmelden (*"Klaar"*)



• Foto-bewijs uploaden vanaf mobiele camera of galerij



• Gedeelde *"Wie het eerst maalt"*-taken claimen en afmelden



• Eigen puntensaldo, week/maand/jaar-ranglijst en spaardoel bekijken



• Beloningen inwisselen zodra `punten_saldo >= kosten`



• Items toevoegen aan en afvinken op `todo.familypoints_boodschappen` |

---

## 3. Datamodel (`.storage/familypoints`)

Het opslagbestand bevat versie `1` met vijf hoofdcollecties:

```json
{
  "version": 1,
  "data": {
    "members": {
      "<ha_user_id>": {
        "ha_user_id": "string",
        "weergavenaam": "string",
        "rol": "ouder | kind",
        "actief": true,
        "accentkleur": "#3B82F6",
        "avatar_icoon": "mdi:account",
        "notify_services": ["notify.mobile_app_telefoon"],
        "punten_saldo": 130,
        "score_week": 65,
        "score_maand": 210,
        "score_jaar": 1420,
        "actieve_beloning_id": "reward_uuid_1"
      }
    },
    "task_templates": {
      "<template_id>": {
        "template_id": "string",
        "titel": "Vaatwasser uitruimen",
        "beschrijving": "Alles netjes in de kast en aanrecht leeg.",
        "icoon": "mdi:dishwasher",
        "punten": 15,
        "toewijzingsmodus": "individueel | iedereen | wie_het_eerst_maalt",
        "toegewezen_user_ids": ["<ha_user_id_1>", "<ha_user_id_2>"],
        "goedkeuring_vereist": true,
        "foto_verplicht": false,
        "ai_beoordeling_actief": true,
        "ai_criteria": "Controleer of de vaatwasser leeg is en het aanrecht netjes.",
        "herhaling": {
          "type": "eenmalig | dagelijks | wekelijks | interval",
          "tijd": "17:30",
          "dagen": ["mon", "wed", "fri"],
          "interval_dagen": 3,
          "verloop_beleid": "blijft_staan | vervalt_bij_reset"
        },
        "actief": true
      }
    },
    "task_instances": {
      "<instance_id>": {
        "instance_id": "string",
        "template_id": "string | null",
        "titel": "Vaatwasser uitruimen",
        "beschrijving": "Alles netjes in de kast en aanrecht leeg.",
        "icoon": "mdi:dishwasher",
        "punten": 15,
        "toewijzingsmodus": "wie_het_eerst_maalt",
        "toegewezen_user_ids": ["<ha_user_id_1>", "<ha_user_id_2>"],
        "uitgevoerd_door_user_id": "string | null",
        "status": "open | wacht_op_goedkeuring | goedgekeurd | afgekeurd | verlopen",
        "aangemaakt_op": "2026-11-28T07:00:00+01:00",
        "afgemeld_op": "2026-11-28T17:45:00+01:00",
        "beoordeeld_op": "string | null",
        "beoordeeld_door_user_id": "string | null",
        "foto_url": "/local/familypoints/uploads/abc123.jpg",
        "ai_oordeel": {
          "status": "goedgekeurd | twijfelgeval | afgekeurd",
          "zekerheid": 0.91,
          "toelichting": "De vaatwasser is leeg en het aanrecht is opgeruimd."
        },
        "afkeur_reden": "string | null"
      }
    },
    "rewards": {
      "<reward_id>": {
        "reward_id": "string",
        "titel": "Filmavond kiezen",
        "beschrijving": "Jij kiest de film op zaterdagavond.",
        "icoon": "mdi:movie-open",
        "kosten": 100,
        "zichtbaar_voor_user_ids": ["all"],
        "actief": true
      }
    },
    "reward_claims": {
      "<claim_id>": {
        "claim_id": "string",
        "reward_id": "string",
        "reward_titel": "Filmavond kiezen",
        "kosten": 100,
        "user_id": "string",
        "status": "aangevraagd | uitgekeerd",
        "aangevraagd_op": "2026-11-28T18:10:00+01:00",
        "uitgekeerd_op": "string | null",
        "uitgekeerd_door_user_id": "string | null"
      }
    },
    "ledger": [
      {
        "id": "string",
        "tijdstip": "2026-11-28T17:50:00+01:00",
        "user_id": "string",
        "actor_user_id": "string",
        "mutatie": 15,
        "type": "taak | bonus | straf | beloning",
        "omschrijving": "Vaatwasser uitruimen"
      }
    ]
  }
}

```

---

## 4. Kernprocessen & Business Logica

### 4.1 Taakgeneratie & Toewijzingsregels

1. **`individueel`:** Maakt 1 `TaskInstance` met `toegewezen_user_ids = [kind_id]`.
2. **`iedereen`:** Maakt voor elk geselecteerd kind een afzonderlijke `TaskInstance`.
3. **`wie_het_eerst_maalt`:** Maakt 1 gedeelde `TaskInstance` waarin alle geselecteerde kinderen in `toegewezen_user_ids` staan. Zodra één kind de taak afmeldt, wordt `uitgevoerd_door_user_id` gevuld en is de taak niet langer zichtbaar als openstaand voor de andere kinderen.
4. **Opschoning:** Afgeronde en verlopen `task_instances` ouder dan 30 dagen en `ledger`-regels ouder dan 90 dagen worden dagelijks om `03:00` automatisch opgeschoond.

### 4.2 Taak Afmelden & Foto-upload Endpoint

1. **HTTP Upload View (`/api/familypoints/upload`):**
* Vereist HA-authenticatie (`requires_auth = True`).
* Accepteert `multipart/form-data` met veld `file` en `instance_id`.
* Valideert of `request["hass_user"].id` voorkomt in `instance.toegewezen_user_ids`.
* Schrijft bestand weg naar `/config/www/familypoints/uploads/<instance_id>_<timestamp>.jpg` (schoont uploads ouder dan 14 dagen automatisch op) en geeft `{"foto_url": "/local/familypoints/uploads/..."}` terug.


2. **Afmelden (`familypoints.taak_afmelden`):**
* Controleert of `foto_verplicht == True` en of een geldige `foto_url` is meegegeven.
* Indien `ai_beoordeling_actief == True` en `foto_url` aanwezig is: roept `ai_judge.py` aan.
* **Directe goedkeuring:** Indien `goedkeuring_vereist == False` (of bij autonome AI-modus met oordeel `goedgekeurd`), springt de status direct naar `goedgekeurd` en worden punten bijgeschreven.
* **Wachtrij:** Anders springt de status naar `wacht_op_goedkeuring` en ontvangen alle `ouder`-profielen een Companion App notificatie.



### 4.3 Puntensysteem & Periodieke Resets

* **Gescheiden tellers:**
* `punten_saldo`: Bestemd voor beloningen; daalt bij `beloning_inwisselen` en bij strafpunten (minimum `0`).
* `score_week`, `score_maand`, `score_jaar`: Tellen verdiende punten op (en strafpunten af), maar blijven ongewijzigd bij het inwisselen van beloningen.


* **Geplande taken (`async_track_time_change`):**
* **Elke minuut:** Controleert welke `task_templates` op de huidige minuut moeten worden aangemaakt.
* **Zondag `20:00`:** Verstuurt het **Weekoverzicht** naar alle gezinsleden (weekkampioen, top 3 en totaal aantal voltooide taken).
* **Zondag `23:59`:** Reset `score_week = 0` voor alle leden.
* **Dagelijks `23:59`:** Indien morgen de 1e van de maand is → reset `score_maand = 0`. Indien vandaag 31 december is → reset `score_jaar = 0`.



### 4.4 Optionele AI Judge (`ai_judge.py`)

Ondersteunt drie instellingen in de Config/Options Flow:

1. **`uit`:** Geen AI-analyse.
2. **`ollama`:** Stuurt de base64-gecodeerde foto + Nederlandstalige prompt naar een lokale Ollama-server (`/api/generate` of `/api/chat`, bijv. `llama3.2-vision` of `qwen2.5-vl`) met `format: "json"`.
3. **`ha_conversation`:** Gebruikt een geconfigureerde Home Assistant Conversation/AI Task agent.

* **Beoordelingsmodus:**
* `advies`: Toont het oordeel en de onderbouwing in de pushmelding en bij de goedkeuringskaart van de ouders.
* `autonoom`: Bij oordeel `goedgekeurd` (en `zekerheid >= 0.85`) keurt het systeem de taak direct goed en meldt dit aan kind en ouders.



---

## 5. Companion App Notificaties & Actionable Buttons

De module `notifications.py` verstuurt berichten via `hass.services.async_call("notify", service_name, payload)` en registreert een bus-listener op `mobile_app_notification_action`.

| Gebeurtenis | Doelgroep | Payload & Actionable Buttons |
| --- | --- | --- |
| **Taak afgemeld** | Alle `ouder`-accounts | **Titel:** `Taak klaar: <weergavenaam>` |



**Bericht:** `<weergavenaam> heeft '<titel>' (+<punten> ptn) afgemeld.` *(+ optioneel AI-oordeel)*



**Bijlage:** `image: <foto_url>` (indien aanwezig)



**Acties:**



• `FP_APPROVE:<instance_id>` → `"Goedkeuren"`



• `FP_REJECT:<instance_id>` → `"Afwijzen"` |
| **Taak goedgekeurd** | Betrokken `kind` | **Titel:** `Goedgekeurd! +<punten> punten`



**Bericht:** `'<titel>' is goedgekeurd. Je hebt nu <punten_saldo> punten.` |
| **Taak afgekeurd** | Betrokken `kind` | **Titel:** `Taak afgekeurd`



**Bericht:** `'<titel>' staat weer open.<reden_tekst>` |
| **Beloning ingewisseld** | Alle `ouder`-accounts | **Titel:** `Beloning ingewisseld`



**Bericht:** `<weergavenaam> heeft '<reward_titel>' (<kosten> ptn) ingewisseld!`



**Actie:**



• `FP_FULFILL:<claim_id>` → `"Markeer als uitgekeerd"` |
| **Dagelijkse herinnering** *(optioneel, bijv. 19:00)* | `kind` met open taken | **Titel:** `Nog <aantal> taak/taken open`



**Bericht:** `Vergeet vandaag niet: <lijst_van_titels>.` |
| **Weekoverzicht** *(Zondag 20:00)* | Alle gezinsleden | **Titel:** `FamilyPoints Weekoverzicht`



**Bericht:** `🏆 Weekkampioen: <naam_nr1> (<score> ptn)! Samen <totaal> taken afgerond.` |

---

## 6. Home Assistant Entiteiten & Services

### 6.1 Entiteiten

1. **`sensor.familypoints_<slug>`** (per actief gezinslid):
* `native_value`: `punten_saldo` (`int`, unit: `"ptn"`).
* `extra_state_attributes`: `ha_user_id`, `weergavenaam`, `rol`, `accentkleur`, `score_week`, `score_maand`, `score_jaar`, `open_taken_aantal`, `wachtend_aantal`, `actieve_beloning_id`, `actieve_beloning_titel`, `actieve_beloning_kosten`, `spaardoel_percentage`.


2. **`sensor.familypoints_openstaande_goedkeuringen`**:
* `native_value`: Aantal taken met status `wacht_op_goedkeuring`.
* `extra_state_attributes`: Lijst met beknopte samenvatting van wachtende taken (voor badges).


3. **`todo.familypoints_boodschappen`**:
* Implementeert `TodoListEntity` met `TodoListEntityFeature.CREATE_TODO_ITEM`, `UPDATE_TODO_ITEM`, `DELETE_TODO_ITEM` en `MOVE_TODO_ITEM`.



### 6.2 Services (`services.yaml`)

| Service | Parameters | Toegestaan voor | Beschrijving |
| --- | --- | --- | --- |
| `familypoints.taak_afmelden` | `instance_id` (req), `foto_url` (opt) | `kind`, `ouder` | Meldt een openstaande taak af. |
| `familypoints.taak_goedkeuren` | `instance_id` (req) | `ouder` | Keurt taak goed en schrijft punten bij. |
| `familypoints.taak_afkeuren` | `instance_id` (req), `reden` (opt) | `ouder` | Zet taak terug naar `open` met feedback. |
| `familypoints.punten_aanpassen` | `ha_user_id` (req), `punten` (req), `reden` (req) | `ouder` | Kent bonus- (`>0`) of strafpunten (`<0`) toe. |
| `familypoints.spaardoel_kiezen` | `reward_id` (req) | `kind`, `ouder` | Koppelt een beloning als actief spaardoel. |
| `familypoints.beloning_inwisselen` | `reward_id` (req) | `kind`, `ouder` | Wisselt saldo in voor een beloning. |
| `familypoints.beloning_uitkeren` | `claim_id` (req) | `ouder` | Markeert ingewisselde beloning als afgehandeld. |
| `familypoints.taak_sjabloon_opslaan` | `template_id` (opt), `titel`, `beschrijving`, `icoon`, `punten`, `toewijzingsmodus`, `toegewezen_user_ids`, `goedkeuring_vereist`, `foto_verplicht`, `ai_beoordeling_actief`, `ai_criteria`, `herhaling` | `ouder` | Maakt een nieuw taaksjabloon aan of werkt een bestaand sjabloon bij. |
| `familypoints.taak_sjabloon_verwijderen` | `template_id` (req) | `ouder` | Verwijdert/deactiveert een taaksjabloon. |
| `familypoints.beloning_opslaan` | `reward_id` (opt), `titel`, `beschrijving`, `icoon`, `kosten`, `zichtbaar_voor_user_ids` | `ouder` | Maakt een beloning aan of werkt deze bij. |
| `familypoints.beloning_verwijderen` | `reward_id` (req) | `ouder` | Verwijdert een beloning. |

---

## 7. Gebruikersinterface (`familypoints-card.js`)

### 7.1 Visueel Ontwerp & UX-principes

* **Thema-integratie:** Gebruikt standaard HA-variabelen (`--ha-card-background`, `--primary-text-color`, `--secondary-text-color`, `--card-background-color`) voor automatische Dark/Light mode ondersteuning, aangevuld met een persoonlijke **accentkleur** per gezinslid.
* **Vormgeving:** Afgeronde kaarten (`border-radius: 16px`), subtiele schaduwen, duidelijke MDI-iconen (`<ha-icon>`) en grote duimvriendelijke actieknoppen (`min-height: 48px`).
* **Feedback:** Lichte CSS-confetti bij het voltooien van een taak of inwisselen van een beloning, een geanimeerde voortgangsbalk richting het spaardoel en rode teller-badges op de navigatiebalk.
* **Data-synchronisatie:** De kaart abonneert zich op HA state-updates én een custom WebSocket/event (`familypoints_updated`) zodat wijzigingen zonder pagina-verversing direct op alle schermen zichtbaar zijn.

### 7.2 Tabbladstructuur (Onderste navigatiebalk)

De kaart detecteert `this.hass.user.id` en toont automatisch de passende weergave:

1. **`✓ Taken` (Startscherm):**
* *Profielkaart bovenaan:* Naam, huidig saldo (`⭐ 130 punten`) en voortgangsbalk van het actieve spaardoel (*"Nog 20 punten voor Filmavond kiezen"*).
* *Openstaande taken:* Lijst met toegewezen taken + gedeelde *"Wie het eerst maalt"*-taken. Elke regel bevat een camera-knop (`<input type="file" accept="image/*" capture="environment">`) en een vink-knop **[Klaar]**. Bij afgekeurde taken verschijnt een opvallende waarschuwingsstrip met de reden.
* *Wacht op goedkeuring:* Overzicht van ingediende taken met zandloper-badge.


2. **`🏆 Ranglijst`:**
* Wisselknop bovenaan: **Deze Week** | **Deze Maand** | **Dit Jaar**.
* Erepodium voor plaats 1, 2 en 3 (goud, zilver, brons) gevolgd door de overige gezinsleden met relatieve voortgangsbalken.


3. **`🎁 Beloningen`:**
* Overzichtelijke tegels met puntprijs en omschrijving.
* Knop **[Kies als doel]** (ster-icoon) en **[Inwisselen]** (groen en klikbaar zodra `punten_saldo >= kosten`).


4. **`🛒 Boodschappen`:**
* Leest en schrijft direct naar `todo.familypoints_boodschappen` via `todo/add_item`, `todo/update_item` en `todo/remove_item`.
* Snel-invoerveld bovenaan, tikken om af te vinken, en knop **[Afgevinkte wissen]**.


5. **`⚙️ Beheer` (Alleen zichtbaar indien `rol == "ouder"`):**
* *Subtab 1 — Goedkeuren & Uitkeren:* Wachtrij met foto-preview (klikbaar voor volledig scherm), AI Judge-oordeel, **[Goedkeuren]** / **[Afwijzen]** (met redenveld) en openstaande beloningen met knop **[Uitgekeerd]**.
* *Subtab 2 — Snelle Punten:* Kind selecteren → `+5 / +10 / +20` of `-5 / -10` + reden.
* *Subtab 3 — Taken & Beloningen:* Volledige formulieren om taaksjablonen (inclusief herhalingsdagen/tijden) en beloningen aan te maken, te bewerken of te verwijderen.
* *Subtab 4 — Logboek:* Laatste 50 puntmutaties van het gezin.



---

## 8. Config Flow & Options Flow (`config_flow.py`)

1. **Stap 1 (Gezinsleden koppelen):**
* Haalt alle actieve niet-systeemgebruikers op uit `await hass.auth.async_get_users()` (filtert `system_generated == False`).
* Toont per HA-gebruiker: meedoen (ja/nee), weergavenaam, rol (`ouder` / `kind`), accentkleur en gekoppelde `notify.mobile_app_*` service(s).


2. **Stap 2 (AI Judge & Meldingen):**
* Keuze AI Judge: `Uit`, `Lokale Ollama server` (URL + vision-modelnaam) of `Home Assistant Conversation Agent` (`entity_id`), plus keuze tussen `Adviesmodus` en `Autonome modus`.
* Optionele dagelijkse herinneringstijd voor kinderen (bijv. `19:00`) en tijdstip voor het zondags-weekoverzicht (`20:00`).


3. **Options Flow:**
* Biedt exact dezelfde schermen achter de knop **Configureren** op de integratiekaart, zodat nieuwe telefoons of gewijzigde rollen op elk moment via de UI aangepast kunnen worden.



---

## 9. Bestandsstructuur voor Visual Studio Code

```text
familypoints/
├── hacs.json
├── README.md
├── FUNCTIONEEL_ONTWERP.md
└── custom_components/
    └── familypoints/
        ├── __init__.py              # Setup, StaticPath registration, UploadView & notification listener
        ├── manifest.json            # {"domain": "familypoints", "dependencies": ["http", "todo", "lovelace"], ...}
        ├── const.py                 # Constanten, rollen, statussen, default instellingen
        ├── models.py                # Dataclasses + to_dict / from_dict serialisatie
        ├── store.py                 # Persistente Store helper (.storage/familypoints)
        ├── coordinator.py           # DataUpdateCoordinator, minutely scheduler, resets & opschoning
        ├── config_flow.py           # Nederlandstalige ConfigFlow & OptionsFlow
        ├── upload.py                # HomeAssistantView voor /api/familypoints/upload
        ├── ai_judge.py              # Ollama & HA Conversation vision-integratie
        ├── notifications.py         # Companion App notificaties & actieknop-afhandeling
        ├── sensor.py                # Saldo-sensoren per lid + goedkeuringenteller
        ├── todo.py                  # TodoListEntity (todo.familypoints_boodschappen)
        ├── services.yaml            # Nederlandstalige service-schema's
        ├── translations/
        │   └── nl.json              # Alle vertalingen voor UI-configuratie
        └── www/
            └── familypoints-card.js # LitElement / Vanilla Web Component Lovelace Card

```

### Aanbevolen bouwvolgorde in Visual Studio Code

1. **Fase 1 (Fundament):** `manifest.json`, `const.py`, `models.py`, `store.py` en `translations/nl.json`.
2. **Fase 2 (Integratie & Setup):** `config_flow.py`, `coordinator.py`, `__init__.py` en `sensor.py`.
3. **Fase 3 (Acties & Meldingen):** `services.yaml`, `notifications.py`, `todo.py` en `upload.py`.
4. **Fase 4 (Frontend & AI):** `www/familypoints-card.js` en `ai_judge.py`.