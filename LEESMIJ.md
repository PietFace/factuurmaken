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
- Als de regels niet optellen tot het totaal, staat dat als waarschuwing in het resultaat.

Een foto van een uitdraai werkt niet. Exporteer de factuur uit Intramed als PDF, bijvoorbeeld via Afdrukken met "Microsoft Print to PDF".

## Nieuwe factuur maken

Vul de klant, het factuurnummer en de datum in. Per regel vul je de omschrijving, het aantal en de stuksprijs in. Bij btw vul je óf een percentage in (bijv. `21%`, dan rekent het programma de btw uit over aantal × stuksprijs), óf een bedrag in euro (bijv. `5,25`). Het totaal per regel is aantal × stuksprijs + btw. Het programma telt alles op.

## Starten

Dubbelklik op `start.bat`. Dat werkt ook als je het programma later wilt openen.

## Instellingen (config.json)

Open via de knop **Instellingen**. Belangrijkste velden:

| Veld | Betekenis |
|---|---|
| `briefpapier` | Bestand met het briefpapier voor eigen facturen (standaard `briefpapier.pdf`). Leeg laten = geen briefpapier, dan tekent het programma zelf logo en bedrijfsgegevens. |
| `logo_x_mm` / `logo_top_mm` | Positie van het logo vanaf linksboven, in mm (A4). Geldt voor Intramed-facturen, en voor eigen facturen zonder briefpapier. |
| `logo_breedte_mm` | Breedte van het logo in mm |
| `dek_af_mm` | Optioneel: `[x, y, breedte, hoogte]` in mm. Dekt een bestaand logo of kop in de Intramed-factuur wit af. Laat `null` als dat niet nodig is. |
| `bedrijf` | Naam, adres, KvK, BTW-nummer en IBAN, voor op de eigen facturen |
| `factuurnummer_prefix` / `volgend_nummer` | Nummering van nieuwe facturen, bijv. prefix `2026-` en volgend nummer `1` |
| `betaaltermijn_dagen` | Standaard 14 |

Het logo op Intramed-facturen staat op een vaste plek. Stel `logo_x_mm`, `logo_top_mm` en eventueel `dek_af_mm` één keer in op basis van één echte Intramed-factuur. Daarna gaat het automatisch.

Wijzigingen in config.json worden bij elke actie opnieuw ingelezen. Je hoeft het programma dus niet opnieuw te starten.

Let op: als een Intramed-factuur gedraaid is (`/Rotate`), geeft het programma een waarschuwing. Het logo kan dan op de verkeerde plek staan. Controleer die factuur handmatig.

## Automatisch bijwerken

Bij het starten kijkt het programma of er een nieuwe release op GitHub staat (https://github.com/PietFace/factuurmaken/releases). Zo ja, dan downloadt het de zip, controleert de SHA-256 en zet de bestanden neer. Klopt de controlesom niet, dan wordt er niets vervangen. Sluit het programma daarna en start het opnieuw.

- `config.json`, je facturen en je map `omgezet` worden niet overschreven.
- Als er nieuwe Python-pakketten nodig zijn, draai dan `py -m pip install -r requirements.txt` opnieuw.
- Zonder internet gaat het programma gewoon door met de huidige versie.

Een nieuwe versie publiceert de beheerder door `VERSIE.txt` te verhogen en naar `main` te pushen. GitHub maakt dan automatisch de release met de zip en de controlesom.

## Snelkoppeling

Bij de eerste start zet het programma een snelkoppeling **Factuurtool** op het bureaublad, met het icoon. Dat gebeurt maar één keer.

## Gegevens en privacy

Intramed-facturen bevatten patiëntgegevens. Bewaar ze daarom niet in een gedeelde of openbare map, en gebruik geen online dienst om ze te verwerken. Het programma werkt volledig lokaal.

## Bouwen naar één .exe (optioneel)

Let op: een losse `.exe` werkt niet met het automatisch bijwerken. Gebruik daarom liever `start.bat`.
