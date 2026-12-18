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

- De bedragen worden overgenomen zoals Intramed ze heeft. Het programma rekent btw niet opnieuw uit.
- Als de btw van een regel niet 21% van de stuksprijs is, of als de regels niet optellen tot het totaal, staat dat als waarschuwing in het resultaat. Controleer die facturen met jullie accountant.

Een foto van een uitdraai werkt niet. Exporteer de factuur uit Intramed als PDF, bijvoorbeeld via Afdrukken met "Microsoft Print to PDF".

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
| `standaard_btw_pct` | Standaard BTW-percentage per regel. Staat op 0 omdat fysiotherapie vrijgesteld is. Controleer dit met jullie accountant. |
| `btw_vrijstelling_tekst` | Tekst die op facturen zonder BTW komt. Controleer de wettelijke formulering met jullie accountant. |
| `factuurnummer_prefix` / `volgend_nummer` | Nummering van nieuwe facturen, bijv. prefix `2026-` en volgend nummer `1` |
| `betaaltermijn_dagen` | Standaard 14 |

Het logo op Intramed-facturen staat op een vaste plek. Stel `logo_x_mm`, `logo_top_mm` en eventueel `dek_af_mm` één keer in op basis van één echte Intramed-factuur. Daarna gaat het automatisch.

Wijzigingen in config.json worden bij elke actie opnieuw ingelezen. Je hoeft het programma dus niet opnieuw te starten.

Let op: als een Intramed-factuur gedraaid is (`/Rotate`), geeft het programma een waarschuwing. Het logo kan dan op de verkeerde plek staan. Controleer die factuur handmatig.

## Automatisch bijwerken

Bij het starten kijkt het programma op GitHub (https://github.com/PietFace/factuurmaken) of er een nieuwere versie is. Zo ja, dan downloadt het die en verschijnt er een melding. Sluit het programma daarna en start het opnieuw.

- Het werkt alleen als je het programma start via `start.bat` (of `py factuur_tool.py`), niet via een losse `.exe`.
- `config.json`, je facturen en je map `omgezet` worden niet overschreven.
- Als er nieuwe Python-pakketten nodig zijn, draai dan `py -m pip install -r requirements.txt` opnieuw.
- Zonder internet gaat het programma gewoon door met de huidige versie.

Nieuwe versies publiceert de beheerder door het versienummer in `VERSIE.txt` te verhogen en de wijziging naar GitHub te pushen.

## Gegevens en privacy

Intramed-facturen bevatten patiëntgegevens. Bewaar ze daarom niet in een gedeelde of openbare map, en gebruik geen online dienst om ze te verwerken. Het programma werkt volledig lokaal.

## Bouwen naar één .exe (optioneel)

Let op: een losse `.exe` werkt niet met het automatisch bijwerken. Gebruik daarom liever `start.bat`.
