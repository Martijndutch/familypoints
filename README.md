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

## Een taak aanmaken

Ga naar **Beheer → Taken & beloningen → Nieuwe taak**. Vul de titel en punten in,
kies de gezinsleden en de herhaling en druk op **Taak opslaan**. Beschrijving,
planning, fotobewijs en andere instellingen staan onder **Meer opties**. Bij
wekelijkse taken kies je daar ook de dagen. Met **Terug** keer je terug naar
het overzicht; bij niet-opgeslagen wijzigingen vraagt de kaart om bevestiging.

## Afgeronde taken opnieuw activeren

Ga naar **Beheer → Afgerond vandaag** voor de vandaag afgemelde en goedgekeurde
taken. Met **Opnieuw activeren** maak je een nieuwe open uitvoering voor de
oorspronkelijke deelnemers. Eerder verdiende punten en de afgeronde taak blijven
behouden; een nieuwe uitvoering kan opnieuw punten opleveren. Zolang dezelfde
taak voor een deelnemer al openstaat of op goedkeuring wacht, kan deze niet
nogmaals worden geactiveerd.

## Actieve-takenwidget

De kaart `custom:familypoints-tasks-card` toont compact de open taken en eventueel
wachtende taken voor het ingelogde gezinslid:

```yaml
type: custom:familypoints-tasks-card
title: Mijn taken
max_items: 6
show_waiting: true
show_header: true
```

Open taken kunnen direct vanuit de widget worden afgemeld; foto-verplichte taken
vragen eerst om een foto.

## Boodschappen naar Picnic

Stel bij de FamilyPoints-kaart `picnic_entity` in op de gewenste Picnic-todolijst,
bijvoorbeeld:

```yaml
type: custom:familypoints-card
picnic_entity: todo.picnic_winkelwagen
```

Ouders zien bij open boodschappen de knop **Picnic**. Zij kiezen eerst een
product uit de zoekresultaten en keuren dit expliciet goed. Het gekozen product
gaat naar de ingestelde winkelwagen; daarna wordt de FamilyPoints-boodschap
afgevinkt. Bij een onzekere fout: controleer de Picnic-winkelwagen voordat je
opnieuw probeert. De gedeelde lijst registreert niet wie een boodschap toevoegde.

De zoek- en goedkeuringsfunctie controleren serverzijdig of de gebruiker een
actief FamilyPoints-ouderprofiel heeft en respecteren de lees- en bedienrechten
op de winkelwagen in Home Assistant. De toevoeging gebruikt de bestaande
`picnic.add_product`-service. Rechtstreekse toegang tot die Picnic-service
wordt afzonderlijk door Home Assistant beheerd. Voor zoeken gebruikt FamilyPoints de reeds
geauthenticeerde Picnic-client via de interne `runtime_data.picnic_api_client`
van de Picnic-integratie. Dit is geen publieke zoek-API en kan bij een
Home Assistant-update veranderen. Er worden geen Picnic-inloggegevens opgeslagen.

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
