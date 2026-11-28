# FamilyPoints voor Home Assistant

FamilyPoints is een Nederlandstalige Home Assistant-integratie waarmee gezinnen
taken, punten, beloningen en een gedeelde boodschappenlijst beheren.

De integratie biedt:

- uitsluitend aan Home Assistant-gebruikers gekoppelde familieprofielen en rollen;
- herhalende individuele taken, taken voor iedereen en gedeelde "wie het eerst
  maalt"-taken;
- fotobewijs, ouderlijke goedkeuring en een optionele lokale Ollama- of Home
  Assistant AI-beoordeling;
- puntensaldi, week-, maand- en jaarscores, spaardoelen en beloningen;
- Companion App-meldingen met actieknoppen;
- een gedeelde native Home Assistant-todolijst;
- saldo- en goedkeuringssensoren;
- een automatisch geregistreerde Nederlandstalige Lovelace-kaart;
- versie-1-opslag via `.storage/familypoints`, inclusief migratie en opschoning.

## Installatie

1. Voeg deze repository toe als een **Custom repository** in HACS.
2. Kies **Downloaden** bij FamilyPoints.
3. Herstart Home Assistant.
4. Voeg de integratie toe via **Instellingen → Apparaten en diensten**.
5. Koppel de gewenste Home Assistant-gebruikers, rollen en meldingsdiensten.
6. Plaats `custom:familypoints-card` op een dashboard. De module-resource wordt
   automatisch geregistreerd op storage-mode dashboards.

Nieuwe telefoons, rollen, AI-instellingen en meldingstijden kunnen later via de
knop **Configureren** op de integratiekaart worden aangepast.

## Beveiliging

FamilyPoints gebruikt `context.user_id` van Home Assistant voor backendvalidatie.
Kinderen kunnen alleen hun eigen taken afmelden en hun eigen saldo voor
beloningen gebruiken. Alleen profielen met de rol `ouder` kunnen taken
goedkeuren, punten aanpassen en sjablonen of beloningen beheren. Uploads zijn
geauthenticeerd, worden op type en magic bytes gecontroleerd en zijn beperkt tot
10 MB.

## Ontwikkeling

Het integratiedomein is `familypoints`. De vereiste Home Assistant-versie is
2026.11 of nieuwer. Zie `FUNCTIONEEL_ONTWERP.md` voor het volledige functionele
en technische ontwerp.
