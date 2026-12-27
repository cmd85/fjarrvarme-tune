<p align="center"><img src="assets/icon.png" width="128" alt="Fjärrvärme Tune"></p>

# Fjärrvärme Tune

🇬🇧 [English version](README.md) · Den här sidan är den svenska versionen (den engelska är huvudversionen).

Väderstyrd finjustering av värmekurvan i en fjärrvärmecentral (CTS via MyUplink) i Home Assistant.
Målet är att huset ska hålla den temperatur du satt i MyUplink med så lite fjärrvärme som möjligt,
utan att värmen på övervåningen offras.

> **Experimentellt och för eget bruk.** Pluginet skriver till din värmecentral (en enda inställning,
> se nedan). Det startar i **skuggläge** där det bara räknar och visar vad det skulle gjort.
> Läs avsnittet [Säkerhet](#säkerhet) innan du slår på skarpt läge.

## Vad det gör

CTS-enheten räknar ut vattentemperaturen från en värmekurva (utetemperatur till framledning).
Pluginet lämnar kurvan ifred och flyttar bara punkten **`minus12`** (vattentemperatur vid -12 °C ute)
ett par steg upp eller ner runt *ditt* grundvärde. Hur mycket det flyttas bestäms av:

- **Framkoppling:** väderprognoser (met.no, SMHI eller andra `weather`-entiteter) räknas om till en
  *effektiv utetemperatur* med hänsyn till vind och sol. Kommer det varmare eller kallare väder ändras
  kurvan i förväg, så att trögt golvvärmesystem inte överhettar huset.
- **Återkoppling:** innetemperaturen i två zoner (golvvärme nere, radiatorer uppe) jämförs med målet.
- **Skydd:** värmen uppe går före värmen nere. Pluginet sänker aldrig kurvan om det skulle göra det kallt
  uppe, och höjer den om uppe hamnar under sitt golv. Är det för varmt nere men uppe precis klarar sig
  får du en obalansvarning, för det löser du med golvdosor och element, inte med kurvan.

Det som pluginet lär sig (version 0.1):

- hur mycket varje väderkälla brukar ha fel jämfört med din egen utegivare, och hur mycket den ska väga
- hur stort spann det får använda: det börjar med ±2 steg och får större spann först när det visat att
  det klarar jobbet (innetemperaturen nära målet, uppe aldrig under golvet)

Inte i 0.1: inlärning av husets värmetröghet, vind- och solkoefficienter (de är fasta förslag som kan
ändras i inställningarna). Se [Vidare arbete](#vidare-arbete).

## Installation (Marketplace)

1. *Inställningar → Marketplace* (HACS) → ⋮ → *Anpassade repositorier* → lägg till `https://github.com/cmd85/fjarrvarme-tune`,
   kategori *Integration*.
2. Installera **Fjärrvärme Tune** och starta om Home Assistant.
3. *Inställningar → Enheter & tjänster → Lägg till integration → Fjärrvärme Tune*.
4. Välj entiteter. Guiden föreslår de som finns i det här huset:

| Fält | Förslag |
|---|---|
| Utegivare | `sensor.tallrisgatan_14_outdoor_temperature_sensor` |
| Zon nere | `sensor.smoke_sensor_vardagsrum_temperature` |
| Zon uppe | `sensor.smoke_sensor_junis_rum_temperature`, `sensor.smoke_sensor_albins_rum_temperature` (snitt) |
| Bara logg | `sensor.smoke_sensor_sovrum_temperature` |
| Väder | `weather.forecast_hem`, `weather.smhi_home` |
| Kurva | `number.tallrisgatan_14_outdoorreduction_minus12` (och `_plus20`) |
| Rumsbörvärde | `number.tallrisgatan_14_comfort_room_temperature` |
| Solsensor (valfri) | t.ex. solpanelernas effekt |

Vid första starten sparas **ditt nuvarande värde på `minus12` som grundkurva**.

## Så tar du i bruk

1. Låt pluginet gå i **skuggläge** några dagar. Titta på `Rekommenderad kurva (minus12)`,
   `Önskad vattenförskjutning`, `Styrsignal` och attributen på `Status` (förklaring i klartext).
2. Stämmer rekommendationerna med din magkänsla: stäng av **Skuggläge** (switchen). Nu skrivs kurvan.
3. Av-switchen **Aktiverad** eller knappen **Återställ grundkurvan** skriver tillbaka grundkurvan direkt.

## Entiteter

| Entitet | Betydelse |
|---|---|
| `Status` | `shadow`, `active`, `idle` (milt väder), `inputs_missing`, `error`, `disabled`. Attribut: förklaring, grundkurva, senaste skrivning |
| `Styrsignal`, `Måltemperatur`, `Zon nere`, `Zon uppe` | Det pluginet styr efter |
| `Rekommenderad kurva (minus12)`, `Förskjutning (steg)` | Vad det vill sätta kurvan till |
| `Önskad vattenförskjutning` | Samma sak uttryckt i grader vatten |
| `Effektiv utetemperatur (prognos)` | Vädret de närmaste timmarna med vind och sol inräknat. Attribut: plan och prognosfel per källa |
| `Spann (steg)` | Hur stort spann pluginet har förtjänat |
| `Obalans nere/uppe` | På när zonerna legat långt isär länge |
| Switch `Aktiverad`, `Skuggläge` | Av respektive påslag av skarp styrning |
| Knapp `Återställ grundkurvan`, `Glöm inlärt` | Återställer och går till skuggläge / nollställer inlärning |

Inställningar (kugghjulet på integrationen): följ börvärdet i värmecentralen eller eget mål, lägsta
temperatur uppe (standard 0,5 °C under målet), högsta nere (standard 2 °C över), vikt mellan zonerna,
största spann (standard 4 steg), prognoshorisont, framkoppling, vind och sol.


## Plan framåt (diagram)

Sensorn **Nästa planerade kurvändring** visar när pluginet nästa gång väntas ändra `minus12`. I attributen finns:

- `series`: en post per timme över hela prognoshorisonten (ca 48 h) med prognosticerad utetemperatur, effektiv temperatur (med vind och sol) och planerad `minus12`. Första posten är "nu".
- `changes`: listan över planerade ändringar, till exempel `39 → 41` klockan 03.
- `history`: det som hände, per timme de senaste 48 timmarna.
- `baseline_curve`: din grundkurva.

Planen visar **vad pluginet tror just nu**: prognosen per timme plus dagens återkoppling från husets temperatur, som antas klinga av när huset närmar sig målet. Den följer samma gränser som den skarpa styrningen (spann, nedre tak, högst två steg i timmen) och räknas om varje cykel. När väder eller husets temperatur ändras ändras alltså planen med dem.

För att se den som diagram: installera `apexcharts-card` via Marketplace (Frontend) och klistra in [`dashboards/plan-card.yaml`](dashboards/plan-card.yaml) som ett manuellt kort. Grafen visar tre linjer: utetemperatur (verklig bakåt, prognos framåt), kurvans faktiska värde och planerad kurva. Byt entitets-ID om dina inte börjar på `tvattstuga_`.

Attributet `forecast_accuracy` ger prognosens medelfel (`mae`) och bias per horisont.

## Säkerhet

- Pluginet skriver **bara** till `minus12`, högst en gång per 30 minuter, högst 2 steg i taget och aldrig
  längre än ±spannet från grundkurvan. Efter varje skrivning kontrolleras att värdet slagit igenom
  (MyUplink är molnbaserat och kan ta emot ett värde utan att tillämpa det). Slår det inte igenom efter
  två försök går pluginet tillbaka till skuggläge och skickar en avisering.
- Ändrar du kurvan själv i MyUplink blir det nya värdet din nya grundkurva.
- Grundkurvan skrivs tillbaka när pluginet stängs av, tas bort eller laddas om, och efter en omstart
  som tagit längre än 10 minuter. Saknas indata i över en timme återställs den också. En kort
  omstart behåller den justerade kurvan.
- **Kraschar Home Assistant eller tappar kontakt med molnet blir kurvan kvar på senaste värdet.** Det är
  som mest ±spannet (standard max ±4 steg) från din grundkurva.
- CTS-enheten har sin egen rumsregulator (ROT10) som också reagerar på innetemperaturen. Pluginet är
  avsiktligt långsamt (en justering per halvtimme) för att inte bråka med den.

## Vad pluginet inte kan

- Mäta fjärrvärmeförbrukningen. Det finns ingen kWh-mätare kopplad. Besparingen visas därför som
  minskad överhettning (innetemperatur nära målet), inte som kWh.
- Jämna ut skillnaden mellan rum. Den avgörs av element och golvdosor.
- Styra varmvatten.

## Utveckling

```bash
pip install pytest pytest-homeassistant-custom-component
pytest
```

`engine.py` är ren Python utan beroenden till Home Assistant och testas separat. Integrationstesterna
körs mot Home Assistants testinstans (testat mot 2026.2.3).

## Vidare arbete

- Lära husets värmetröghet och förstärkning per zon (idag fasta antaganden)
- Lära vind- och solkoefficienter ur historiken
- Valfri kWh-mätning (M-bus) så att besparingen kan mätas på riktigt
- Fler spakar (`plus20`, `komp_knee`, sommaravstängning) om det visar sig behövas

## Licens

MIT

## Spann: mer uppåt, begränsat nedåt

Två separata inställningar styr hur långt kurvan får flyttas från din grundkurva:

- **Största höjning** (`authority_max`, standard 4): pluginet börjar på +2 och får upp till detta värde först när det visat att det klarar jobbet.
- **Största sänkning** (`down_max_steps`, standard 2): hårt tak nedåt. Med grundkurva 42 går kurvan aldrig under 40, hur mycket mandat pluginet än har tjänat in. Sätt 0 om grundkurvan ska vara golv.

## Automatisk framförhållning

Pluginet väljer själv hur långt fram det litar på prognosen, utifrån vad det faktiskt uppmätt hos dig (`forecast_accuracy`, medelfel och bias per horisont: 3, 6, 8, 12 och 24 h).

- **Start:** 8 timmar.
- **Upp till 12 h:** när prognosen 12 h fram mätts på minst 8 prov och medelfelet är högst `mae_limit` (standard 0,8 °C) med bias högst 75 % av det. Tidigast ca ett dygn efter installation.
- **Ned en nivå:** om nuvarande nivå blir klart sämre (medelfel över 1,5 gånger gränsen). Högst ett byte per 6 timmar.
- **Belöning för verifierat bra framförhållning (8 h eller mer):** framkopplingen blir upp till 40 % starkare vid 12 h, och spannet från grundkurvan blir ett steg större, i båda riktningarna. Det nedre taket (`down_max_steps`, standard 2 steg under grundkurvan) gäller alltid, så kurvan går aldrig under det du ställt in.
- Stäng av `lead_auto` för att i stället ha en fast horisont (`lead_hours`).

Vad pluginet valt syns på sensorn "Nästa planerade kurvändring" (`lead_hours`, `lead_good`, `lead_auto`).

## Efter omstart

Direkt efter en omstart har MyUplink och väderintegrationerna ofta inte hunnit starta. Pluginet läser då om av sig själv: det väntar på att Home Assistant är klart, försöker igen efter 30 sekunder och sedan allt glesare (30 s, 1, 2, 4 och 5 min) tills alla indata finns, och en väderkälla som saknas hämtas om efter en minut i stället för femton. Under tiden visas status `inputs_missing`. Den justerade kurvan **behålls** vid en vanlig omstart: om pluginet var aktivt högst 10 minuter före starten skrivs ingenting och det fortsätter där det var. Efter ett längre uppehåll (eller en krasch) återställs grundkurvan vid första cykeln, och pluginet sätter den igen så fort indata finns och det behövs.
