# Factuurtool

Een klein Windows-programma om:

1. **Intramed-facturen (PDF) te voorzien van jullie logo.** Het logo wordt op de bestaande PDF gezet. De factuur zelf blijft ongewijzigd.
2. **Zelf een factuur te maken** met jullie logo, bedrijfsgegevens, factuurnummer en BTW-berekening.

## Installatie (eenmalig, Windows 11)

1. Installeer Python 3.11 of nieuwer via https://www.python.org/downloads/ (vink "Add python.exe to PATH" aan).
2. Open PowerShell in deze map en voer uit:

```bash
py -m pip install -r requirements.txt
```

3. Zet jullie logo als `logo.png` in deze map. Dit logo wordt gebruikt voor de Intramed-facturen. Zet ook `briefpapier.pdf` in deze map. Dat is het standaard briefpapier voor eigen facturen.

## Intramed-PDF omzetten naar factuur

Klik op **Intramed-PDF omzetten naar factuur** en kies één of meer Intramed-PDF's (met tekst, niet een foto). Het programma leest klant, datum, factuurnummer, regels en totalen uit. Het maakt een nieuwe factuur op het briefpapier, in de map `omgezet` naast het bestand.

- De tekst en de bedragen worden letterlijk overgenomen uit de PDF. Het programma rekent niets opnieuw uit.
- Ook de betaaltekst (termijn, banknummer) komt letterlijk uit de PDF. KvK- en BTW-nummer komen uit Instellingen.
- Wordt een regel of bedrag niet herkend, klopt het totaal niet, of heeft de factuur meer dan één pagina, dan maakt het programma die factuur niet. Je ziet dan waarom. Gebruik in dat geval **Intramed-factuur(en) voorzien van logo**.
- Bestaat de omgezette factuur al, dan vraagt het programma of je die wilt overschrijven.

Een foto van een uitdraai werkt niet. Exporteer de factuur uit Intramed als PDF, bijvoorbeeld via Afdrukken met "Microsoft Print to PDF".

## Nieuwe factuur maken

Vul de klant, het factuurnummer en de datum in. De factuur wordt automatisch opgeslagen in de map die je bij Instellingen hebt gekozen, in een map per jaar (`2026`, `2027`, enzovoort, volgens de factuurdatum), onder de naam `FR24-1 - Klantnaam.pdf`. Per regel vul je de omschrijving, het aantal en de stuksprijs in. Bij btw vul je óf een percentage in (bijv. `21%`, dan rekent het programma de btw uit over aantal × stuksprijs), óf een bedrag in euro (bijv. `5,25`). Het totaal per regel is aantal × stuksprijs + btw. Het programma telt alles op.

- Bij een percentage komen het tarief en het bedrag exclusief btw ook op de factuur. Gebruik daarom bij belaste producten een percentage.
- `1.250` is twaalfhonderdvijftig. Gebruik voor centen een komma: `1,25`.
- Een lange omschrijving loopt door op de volgende regel.

## Starten

Dubbelklik op `start.bat`. Dat werkt ook als je het programma later wilt openen.

## Instellingen

Klik op **Instellingen** om het venster te openen. Daar vul je de bedrijfsgegevens, het factuurnummer en de betaaltermijn in, en klik op **Opslaan**.

- **Factuurnummer:** vul een voorvoegsel in (bijv. `FR24-`) en het volgende nummer (bijv. `1`). Dan krijg je FR24-1, FR24-2, enzovoort. Elk nummer moet uniek zijn en mag niet overgeslagen worden.
- **Intramed-logo:** de positie en breedte van het logo op Intramed-facturen, in mm.
- **Briefpapier:** de bestandsnaam van het briefpapier (standaard `briefpapier.pdf`). Laat je dit leeg, dan tekent het programma zelf het logo en de bedrijfsgegevens.
- **Map voor opgeslagen facturen:** kies met **Kies map...** waar de eigen facturen komen. Leeg laten betekent de map `facturen` naast het programma. Bestaat er al een factuur met dezelfde naam, dan vraagt het programma of je die wilt overschrijven.

Wijzigingen worden direct opgeslagen en bij de volgende factuur gebruikt.

Let op: als een Intramed-factuur gedraaid is (`/Rotate`), geeft het programma een waarschuwing. Het logo kan dan op de verkeerde plek staan. Controleer die factuur handmatig.

## Nieuwe brief maken

1. Kies een sjabloon en vul **Aan**, de datum, het onderwerp en de ondertekenaar in.
2. Vul onder **Invullen** je korte notities in en klik op **Zet in de brief**. De notities komen in de zinnen van het sjabloon te staan. Schrijf ze dus zo dat ze in de zin passen.
3. Lees de tekst na, pas aan wat je wilt en klik op **Brief opslaan als PDF**.

De brief komt op het briefpapier, in een map per jaar. De map kies je bij Instellingen (**Map voor brieven**).

**Eigen sjabloon:** typ de tekst, zet op de invulplekken iets tussen blokhaken, bijvoorbeeld `[naam cliënt]`, en klik op **Bewaar als sjabloon**. Bewaar geen gegevens van een cliënt in een sjabloon. Sjablonen staan in `sjablonen.json` op deze pc en worden bij een update niet overschreven.

Het programma gebruikt geen AI: er gaan geen gegevens de pc uit. Brieven kunnen medische gegevens bevatten, dus kies een map waar alleen bevoegde collega's bij kunnen.

## Facturen en betalingen

Elke eigen factuur die je maakt, komt in het overzicht. Klik op **Facturen en betalingen** om het te openen.

- Klik op een factuur en daarna op **Markeer als betaald** of **Markeer als open**. De betaaldatum wordt dan van vandaag ingevuld.
- **Open PDF** opent de factuur.
- Het overzicht staat in `facturen.json` in de map van het programma. Bewaar die map daarom goed. Bij een nieuwe pc moet je dat bestand meenemen als je het overzicht wilt houden.
- Intramed-facturen die je omzet, komen niet in dit overzicht.
- Een factuurnummer dat al in het overzicht staat, kun je niet nog een keer gebruiken.
- Van het overzicht en de instellingen wordt de vorige versie bewaard (`facturen.json.bak` en `config.json.bak`).
- Elke pc telt zijn eigen factuurnummers. Maak eigen facturen dus op één pc, of geef elke pc een eigen voorvoegsel.

## Automatisch bijwerken

Bij het starten kijkt het programma of er een nieuwe release op GitHub staat (https://github.com/PietFace/factuurmaken/releases). Zo ja, dan downloadt het de zip, controleert de SHA-256 en zet de bestanden neer. Klopt de controlesom niet, dan wordt er niets vervangen. Sluit het programma daarna en start het opnieuw.

- `config.json`, je facturen en je map `omgezet` worden niet overschreven.
- Nieuwe Python-pakketten worden eerst geïnstalleerd. Lukt dat niet, dan blijft de huidige versie staan en krijg je een melding.
- Zonder internet gaat het programma gewoon door met de huidige versie.

Een nieuwe versie publiceert de beheerder door `VERSIE.txt` te verhogen en naar `main` te pushen. GitHub maakt dan automatisch de release met de zip en de controlesom.

## Snelkoppeling

Bij de eerste start zet het programma een snelkoppeling **Factuurtool** op het bureaublad, met het icoon. Dat gebeurt maar één keer.

## Gegevens en privacy

Intramed-facturen bevatten patiëntgegevens. Bewaar ze daarom niet in een gedeelde of openbare map, en gebruik geen online dienst om ze te verwerken. Het programma werkt volledig lokaal.

## Bouwen naar één .exe (optioneel)

Let op: een losse `.exe` werkt niet met het automatisch bijwerken. Gebruik daarom liever `start.bat`.
