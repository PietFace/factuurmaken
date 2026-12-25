"""
Factuurtool: voorziet Intramed-facturen van het logo en maakt nieuwe facturen.

Gebruik:
  - "Intramed-factuur(en) voorzien van logo": kies één of meer PDF's.
    Er komt een map "met_logo" naast de bronbestanden met de aangepaste PDF's.
  - "Intramed-PDF omzetten naar factuur": zet de gegevens over op het briefpapier (map "omgezet").
  - "Nieuwe factuur maken": vul het formulier in, je krijgt een PDF op het briefpapier.
  - "Facturen en betalingen": overzicht van eigen facturen.
  - "Nieuwe brief maken": brief op het briefpapier, met sjablonen.
  - "Instellingen": bedrijfsgegevens, factuurnummer, mappen en logo.
"""

import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
import tkinter as tk

import pdfplumber
from PIL import Image, ImageTk
from pypdf import PdfReader, PdfWriter
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader, simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

BASE = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent
CONFIG_PAD = BASE / "config.json"

STANDAARD_CONFIG = {
    "logo": "logo.png",
    "logo_x_mm": 15,          # afstand vanaf de linkerkant van de pagina
    "logo_top_mm": 12,        # afstand vanaf de bovenkant van de pagina
    "logo_breedte_mm": 55,
    "dek_af_mm": None,        # optioneel [x, y, breedte, hoogte] om oude kop wit af te dekken
    "briefpapier": "briefpapier.pdf",  # standaard briefpapier voor eigen facturen; leeg = geen briefpapier
    "bedrijf": {
        "naam": "Jullie praktijk",
        "adres": "Straatnaam 1",
        "postcode_plaats": "1234 AB Plaats",
        "telefoon": "",
        "email": "",
        "kvk": "",
        "btw": "",
        "iban": "",
    },
    "factuurnummer_prefix": "",
    "volgend_nummer": 1,
    "betaaltermijn_dagen": 14,
    "briefmap": "",            # map waar brieven worden opgeslagen; leeg = map "brieven" naast het programma
    "factuurmap": "",          # map waar eigen facturen worden opgeslagen; leeg = map "facturen" naast het programma
}


def lees_json(pad):
    try:
        return json.loads(pad.read_text(encoding="utf-8"))
    except ValueError as e:
        raise ValueError(f"{pad.name} is beschadigd en kan niet worden gelezen.\n\n"
                         f"De vorige versie staat in {pad.name}.bak in de map:\n{pad.parent}") from e


def schrijf_json(pad, gegevens):
    """Schrijft eerst naar een tijdelijk bestand en bewaart de vorige versie als .bak."""
    tijdelijk = pad.with_name(pad.name + ".tmp")
    tijdelijk.write_text(json.dumps(gegevens, indent=2, ensure_ascii=False), encoding="utf-8")
    if pad.exists():
        shutil.copyfile(pad, pad.with_name(pad.name + ".bak"))
    os.replace(tijdelijk, pad)


def laad_config():
    """Leest config.json opnieuw in. Ontbrekende velden krijgen de standaardwaarde."""
    if not CONFIG_PAD.exists():
        schrijf_json(CONFIG_PAD, STANDAARD_CONFIG)
    cfg = lees_json(CONFIG_PAD)
    for sleutel, waarde in STANDAARD_CONFIG.items():
        if isinstance(waarde, dict):
            huidig = cfg.get(sleutel) if isinstance(cfg.get(sleutel), dict) else {}
            cfg[sleutel] = {**waarde, **huidig}
        else:
            cfg.setdefault(sleutel, waarde)
    return cfg


def sla_config_op(cfg):
    schrijf_json(CONFIG_PAD, cfg)


def logo_pad(cfg):
    pad = Path(cfg["logo"])
    return pad if pad.is_absolute() else BASE / pad


def briefpapier_pad(cfg):
    """Pad naar het briefpapier-PDF, of None als dat in Instellingen is leeggelaten."""
    naam = (cfg.get("briefpapier") or "").strip()
    if not naam:
        return None
    pad = Path(naam)
    pad = pad if pad.is_absolute() else BASE / pad
    if not pad.exists():
        raise ValueError(f"het briefpapier is niet gevonden: {pad}\nControleer de bestandsnaam bij Instellingen.")
    return pad


def euro(bedrag):
    s = f"{bedrag:,.2f}"
    return "€ " + s.replace(",", "X").replace(".", ",").replace("X", ".")


# ---------------------------------------------------------------- logo op bestaande PDF

def voorzie_van_logo(bron, doel, cfg):
    """
    Zet het logo op elke pagina van een bestaande PDF (bijv. Intramed).
    Geeft een lijst met waarschuwingen terug (leeg als alles normaal is).
    """
    waarschuwingen = []
    logo = ImageReader(str(logo_pad(cfg)))
    iw, ih = logo.getSize()
    breedte = cfg["logo_breedte_mm"] * mm
    hoogte = breedte * ih / iw

    lezer = PdfReader(str(bron))
    schrijver = PdfWriter(clone_from=str(bron))  # pagina's moeten aan een schrijver hangen voor merge_page
    for nr, pagina in enumerate(lezer.pages, start=1):
        rotatie = int(pagina.get("/Rotate", 0)) % 360
        if rotatie:
            waarschuwingen.append(f"pagina {nr} is gedraaid ({rotatie}°): controleer of het logo goed staat.")

        # Coördinaten in absolute paginaruimte, zodat een mediabox met een afwijkende oorsprong klopt.
        box = pagina.mediabox
        links, onder = float(box.left), float(box.bottom)
        rechts, boven = float(box.right), float(box.top)

        buf = io.BytesIO()
        c = canvas.Canvas(buf, pagesize=(rechts, boven))
        if cfg.get("dek_af_mm"):
            x, y, bw, bh = cfg["dek_af_mm"]
            c.setFillColorRGB(1, 1, 1)
            c.rect(links + x * mm, boven - (y + bh) * mm, bw * mm, bh * mm, fill=1, stroke=0)
        x0 = links + cfg["logo_x_mm"] * mm
        y0 = boven - cfg["logo_top_mm"] * mm - hoogte
        c.drawImage(logo, x0, y0, width=breedte, height=hoogte, mask="auto")
        c.save()
        buf.seek(0)

        schrijver.pages[nr - 1].merge_page(PdfReader(buf).pages[0])

    with open(doel, "wb") as f:
        schrijver.write(f)
    return waarschuwingen


# ---------------------------------------------------------------- Intramed-PDF uitlezen en omzetten

BEDRAG = r"-?(?:\d{1,3}(?:\.\d{3})+|\d+),\d{2}"
REGEL_PATROON = re.compile(rf"^(?P<omschr>.+?)\s+(?P<aantal>-?\d+(?:,\d+)?)\s+(?P<stuk>{BEDRAG})\s+(?P<btw>{BEDRAG})\s+(?P<totaal>{BEDRAG})$")


def _getal(tekst):
    """
    Leest een getal in Nederlandse notatie: 1250 / 1.250 / 1.250,50 / 12,5 / 12.50.
    Een punt met precies drie cijfers erna is een duizendtal. Lege invoer telt als 0.
    """
    tekst = tekst.strip().replace("€", "").replace(" ", "")
    if not tekst:
        return 0.0
    if re.fullmatch(r"-?[1-9]\d{0,2}(\.\d{3})+(,\d+)?", tekst, re.ASCII):
        return float(tekst.replace(".", "").replace(",", "."))
    if re.fullmatch(r"-?(\d+([.,]\d+)?|[.,]\d+)", tekst, re.ASCII):
        return float(tekst.replace(",", "."))
    raise ValueError(f"geen geldig getal: {tekst}")


def _afgerond(waarde):
    """Rondt een Decimal af op centen, halve centen naar boven."""
    return float(waarde.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _keer(a, b):
    return _afgerond(Decimal(str(a)) * Decimal(str(b)))


def _btw_bedrag(tekst, basisbedrag):
    """
    Geeft (btw-bedrag, tarief). "21%" rekent het uit over basisbedrag (aantal x stuksprijs).
    Een gewoon getal, zoals "5,25", is een vast bedrag in euro; het tarief is dan None.
    """
    tekst = tekst.strip()
    if tekst.endswith("%"):
        tarief = _getal(tekst[:-1])
        return _afgerond(Decimal(str(basisbedrag)) * Decimal(str(tarief)) / 100), tarief
    return _afgerond(Decimal(str(_getal(tekst)))), None


def _bedrag(tekst):
    return float(tekst.replace(".", "").replace(",", "."))


def _rijen_op_hoogte(pagina):
    woorden = sorted(pagina.extract_words(), key=lambda w: (w["top"], w["x0"]))
    rijen = []
    for w in woorden:
        if rijen and abs(rijen[-1]["top"] - w["top"]) < 3:
            rijen[-1]["woorden"].append(w)
        else:
            rijen.append({"top": w["top"], "woorden": [w]})
    for r in rijen:
        r["woorden"].sort(key=lambda w: w["x0"])
        r["tekst"] = " ".join(w["text"] for w in r["woorden"])
    return rijen


def lees_intramed(pad):
    """
    Leest een Intramed-factuur (PDF met tekst). Haalt klant, datum, nummer, regels en totalen eruit.
    De bedragen worden overgenomen zoals Intramed ze heeft. Er wordt niets herberekend.
    Is een onderdeel niet zeker herkend, dan volgt een ValueError: liever geen factuur dan een onvolledige.
    """
    with pdfplumber.open(str(pad)) as pdf:
        rijen = _rijen_op_hoogte(pdf.pages[0])
        extra_paginas = any(p.extract_words() for p in pdf.pages[1:])
    if not rijen:
        raise ValueError("er staat geen tekst in deze PDF (is het een foto of scan?).")
    waarschuwingen, problemen = [], []
    if extra_paginas:
        problemen.append("de factuur heeft meer dan één pagina.")

    klant_regels = [" ".join(w["text"] for w in r["woorden"] if w["x0"] < 300)
                    for r in rijen if 140 <= r["top"] <= 200 and r["woorden"][0]["x0"] < 300]
    klant_regels = [k for k in klant_regels if k]
    if not klant_regels:
        problemen.append("klantgegevens niet gevonden.")
    elif len(klant_regels) < 3:
        waarschuwingen.append("klantgegevens niet volledig gevonden, controleer de factuur.")
    klant = {
        "naam": klant_regels[0] if len(klant_regels) > 0 else "",
        "adres": klant_regels[1] if len(klant_regels) > 1 else "",
        "postcode_plaats": klant_regels[2] if len(klant_regels) > 2 else "",
        "extra": klant_regels[3:],
    }

    datum, nummer = None, None
    for r in rijen:
        for w in r["woorden"]:
            if datum is None and w["x0"] > 400 and r["top"] < 200 and re.fullmatch(r"\d{2}-\d{2}-\d{4}", w["text"]):
                datum = datetime.strptime(w["text"], "%d-%m-%Y")
            if nummer is None and w["x0"] > 400 and 200 <= r["top"] < 240 and re.fullmatch(r"\d+", w["text"]):
                nummer = w["text"]
    if datum is None:
        problemen.append("factuurdatum niet gevonden.")
    if nummer is None:
        problemen.append("factuurnummer niet gevonden.")

    start = next((r["top"] for r in rijen if r["tekst"].startswith("Omschrijving")), None)
    eind = next((r["top"] for r in rijen if r["tekst"].startswith("Betaling binnen")), None)
    regels = []
    if start is not None and eind is not None:
        for r in rijen:
            if start < r["top"] < eind:
                m = REGEL_PATROON.match(r["tekst"])
                if m:
                    regels.append((m["omschr"], _bedrag(m["aantal"]), _bedrag(m["stuk"]),
                                   _bedrag(m["btw"]), _bedrag(m["totaal"])))
                else:
                    problemen.append(f"regel niet herkend: '{r['tekst']}'")
    if not regels:
        problemen.append("geen factuurregels gevonden.")

    def zoek_bedrag(label):
        for r in rijen:
            m = re.search(label + r"\s+(" + BEDRAG + ")", r["tekst"])
            if m:
                return _bedrag(m.group(1))
        return None

    totaal = zoek_bedrag("Totaal bedrag")
    btw = zoek_bedrag("BTW:")
    if totaal is None or btw is None:
        problemen.append("totaal of btw-bedrag niet gevonden.")
    else:
        if round(abs(sum(r[4] for r in regels) - totaal), 2) > 0.01:
            problemen.append("som van de regels klopt niet met het totaalbedrag.")

    # Betaaltekst onderaan letterlijk overnemen (termijn, banknummer, tenaamstelling)
    betaaltekst = []
    for r in rijen:
        if eind is not None and r["top"] >= eind:
            tekst = re.sub(rf"(BTW:|Totaal bedrag)\s+{BEDRAG}", "", r["tekst"]).strip()
            if re.search(rf"(?<!\S){BEDRAG}(?!\S)", tekst):
                problemen.append(f"bedrag onderaan niet herkend: '{tekst}'")
            elif tekst:
                betaaltekst.append(tekst)
    m = re.search(r"binnen (\d+) dagen", " ".join(betaaltekst))
    vervaldatum = datum + timedelta(days=int(m.group(1))) if m and datum else None

    if problemen:
        raise ValueError("niet omgezet, want niet alles is herkend:\n  - " + "\n  - ".join(problemen)
                         + "\n  Gebruik voor deze factuur de knop 'voorzien van logo'.")

    return {"klant": klant, "datum": datum, "nummer": nummer, "regels": regels,
            "totaal": totaal, "btw": btw, "waarschuwingen": waarschuwingen,
            "betaaltekst": betaaltekst, "vervaldatum": vervaldatum}


def _lettertypen():
    """Arial van Windows (kent ook letters als ğ en ł). Zonder Arial: Helvetica."""
    if "FactuurArial" not in pdfmetrics.getRegisteredFontNames():
        fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        try:
            pdfmetrics.registerFont(TTFont("FactuurArial", str(fonts / "arial.ttf")))
            pdfmetrics.registerFont(TTFont("FactuurArial-Bold", str(fonts / "arialbd.ttf")))
        except Exception:  # noqa: BLE001
            return "Helvetica", "Helvetica-Bold"
    return "FactuurArial", "FactuurArial-Bold"


def _procent(tarief):
    return f"{tarief:g}%".replace(".", ",")


def _btw_regels(g):
    """Regels voor het totalenblok. Eigen facturen: per tarief. Intramed: letterlijk het btw-bedrag."""
    if "tarieven" not in g:
        return [("Waarvan BTW", g["btw"])]
    groepen = {}
    for (_, aantal, stuk, btw, _), tarief in zip(g["regels"], g["tarieven"]):
        basis, bedrag = groepen.get(tarief, (0.0, 0.0))
        groepen[tarief] = (basis + _keer(aantal, stuk), bedrag + btw)
    uit = [("Totaal excl. BTW", round(sum(b for b, _ in groepen.values()), 2))]
    for tarief, (basis, bedrag) in groepen.items():
        if tarief is not None:
            uit.append((f"BTW {_procent(tarief)} over {euro(basis)}", round(bedrag, 2)))
        elif round(bedrag, 2) or len(groepen) == 1:
            uit.append(("BTW", round(bedrag, 2)))
    return uit


def _teken_kop_zonder_briefpapier(c, cfg, gewoon):
    w, h = A4
    if logo_pad(cfg).exists():
        logo = ImageReader(str(logo_pad(cfg)))
        iw, ih = logo.getSize()
        c.drawImage(logo, 20 * mm, h - 12 * mm - 55 * mm * ih / iw, width=55 * mm, height=55 * mm * ih / iw, mask="auto")
    c.setFont(gewoon, 9)
    y = h - 16 * mm
    for sleutel in ("naam", "adres", "postcode_plaats", "telefoon", "email"):
        if cfg["bedrijf"].get(sleutel):
            c.drawRightString(w - 20 * mm, y, cfg["bedrijf"][sleutel])
            y -= 4.5 * mm


def maak_factuur(doel, cfg, g):
    """
    Maakt een factuur op het standaardbriefpapier. g bevat klant, datum, nummer, regels
    (omschrijving, aantal, stuksprijs, btw-bedrag, totaal) en de totalen. Bedragen worden letterlijk overgenomen.
    Optioneel: tarieven (per regel, eigen facturen), betaaltekst en vervaldatum (Intramed, letterlijk uit de PDF).
    Past het niet op één pagina, dan volgt een vervolgpagina op hetzelfde briefpapier.
    """
    b = cfg["bedrijf"]
    bp = briefpapier_pad(cfg)
    gewoon, vet = _lettertypen()
    factuurdatum = g["datum"]
    if "betaaltekst" in g:
        vervaldatum = g["vervaldatum"]
    else:
        vervaldatum = factuurdatum + timedelta(days=cfg["betaaltermijn_dagen"])
    w, h = A4
    links, rechts = 20 * mm, w - 20 * mm
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    if not bp:
        _teken_kop_zonder_briefpapier(c, cfg, gewoon)

    c.setFont(gewoon, 10)
    y = h - 60 * mm
    k = g["klant"]
    for regel in [k["naam"], k["adres"], k["postcode_plaats"], *k.get("extra", [])]:
        if regel:
            c.drawString(links, y, regel)
            y -= 5 * mm

    c.setFont(vet, 16)
    c.drawString(links, h - 95 * mm, "Factuur")
    c.setFont(gewoon, 10)
    gegevens = [("Factuurnummer:", g["nummer"]), ("Factuurdatum:", factuurdatum.strftime("%d-%m-%Y"))]
    if vervaldatum:
        gegevens.append(("Vervaldatum:", vervaldatum.strftime("%d-%m-%Y")))
    for i, (label, waarde) in enumerate(gegevens):
        c.drawString(120 * mm, h - (95 + 6 * i) * mm, label)
        c.drawRightString(rechts, h - (95 + 6 * i) * mm, waarde)

    # Kolommen: rechterkant in mm. Eigen facturen hebben ook een kolom met het btw-tarief.
    tarieven = g.get("tarieven")
    x_aantal, x_stuk, x_tarief, x_btw = (112, 134, 148, 168) if tarieven else (125, 150, None, 170)

    def tabelkop(y):
        c.setFont(vet, 9)
        c.drawString(links, y, "Omschrijving")
        c.drawRightString(x_aantal * mm, y, "Aantal")
        c.drawRightString(x_stuk * mm, y, "Stuksprijs")
        if tarieven:
            c.drawRightString(x_tarief * mm, y, "BTW %")
        c.drawRightString(x_btw * mm, y, "BTW")
        c.drawRightString(rechts, y, "Totaal")
        c.line(links, y - 2 * mm, rechts, y - 2 * mm)
        c.setFont(gewoon, 9)
        return y - 8 * mm

    pagina = 1

    def nieuwe_pagina():
        nonlocal pagina
        c.showPage()
        pagina += 1
        if not bp:
            _teken_kop_zonder_briefpapier(c, cfg, gewoon)
        c.setFont(gewoon, 10)
        c.drawString(links, h - 60 * mm, f"Factuur {g['nummer']}, pagina {pagina}")
        return h - 72 * mm

    onderrand = 28 * mm  # boven de scheidingslijn van het briefpapier (op 21 mm)
    y = tabelkop(h - 120 * mm)
    for i, (omschr, aantal, stuk, btw_bedrag, totaal) in enumerate(g["regels"]):
        tekstregels = simpleSplit(omschr, gewoon, 9, (x_aantal - 14) * mm - links) or [""]
        if y - (len(tekstregels) - 1) * 4 * mm < onderrand:
            y = tabelkop(nieuwe_pagina())
        c.drawRightString(x_aantal * mm, y, f"{aantal:.10g}".replace(".", ","))
        c.drawRightString(x_stuk * mm, y, euro(stuk))
        if tarieven and tarieven[i] is not None:
            c.drawRightString(x_tarief * mm, y, _procent(tarieven[i]))
        c.drawRightString(x_btw * mm, y, euro(btw_bedrag))
        c.drawRightString(rechts, y, euro(totaal))
        for t in tekstregels:
            c.drawString(links, y, t)
            y -= 4 * mm
        y -= 2 * mm

    voet = []
    if "betaaltekst" in g:
        voet += g["betaaltekst"]
    elif b.get("iban"):
        voet.append(f"IBAN: {b['iban']}")
    if b.get("kvk"):
        voet.append(f"KvK: {b['kvk']}")
    if b.get("btw"):
        voet.append(f"BTW-nummer: {b['btw']}")
    if "betaaltekst" not in g:
        voet.append(f"Betaal vóór {vervaldatum.strftime('%d-%m-%Y')} onder vermelding van {g['nummer']}.")
    voet_boven = onderrand + 6 * mm * (len(voet) - 1)

    # Totalen en betaalgegevens blijven bij elkaar
    totalen = _btw_regels(g)
    if y - (4 + 6 * len(totalen)) * mm < voet_boven + 8 * mm:
        y = nieuwe_pagina()
    x_label = (105 if tarieven else 120) * mm
    y -= 4 * mm
    c.line(x_label, y + 3 * mm, rechts, y + 3 * mm)
    y -= 1 * mm
    c.setFont(gewoon, 9)
    for label, bedrag in totalen:
        c.drawString(x_label, y, label)
        c.drawRightString(rechts, y, euro(bedrag))
        y -= 6 * mm
    c.setFont(vet, 10)
    c.drawString(x_label, y, "Totaal te betalen")
    c.drawRightString(rechts, y, euro(g["totaal"]))

    c.setFont(gewoon, 10)
    for i, regel in enumerate(voet):
        c.drawString(links, voet_boven - i * 6 * mm, regel)
    c.save()

    buf.seek(0)
    schrijver = PdfWriter()
    for inhoud in PdfReader(buf).pages:
        if bp:
            schrijver.add_page(PdfReader(str(bp)).pages[0])
            schrijver.pages[-1].merge_page(inhoud)
        else:
            schrijver.add_page(inhoud)
    with open(doel, "wb") as f:
        schrijver.write(f)


# ---------------------------------------------------------------- brieven en sjablonen

SJABLONEN_PAD = BASE / "sjablonen.json"
INVULVELD = re.compile(r"\[([^\[\]\n]+)\]")  # [naam cliënt] in een sjabloon wordt een invulveld

STANDAARD_SJABLONEN = {
    "Lege brief": {"onderwerp": "", "tekst": "Geachte [aanhef],\n\n\n\nMet vriendelijke groet,"},
    "Verslag behandeling": {
        "onderwerp": "Verslag fysiotherapie",
        "tekst": "Geachte collega,\n\n"
                 "Hierbij doe ik u verslag van de behandeling van [naam cliënt], geboren op [geboortedatum].\n\n"
                 "De reden van aanmelding was [reden van aanmelding]. Bij het onderzoek zag ik [bevindingen].\n\n"
                 "De behandeling bestond uit [behandeling]. Het verloop was als volgt: [verloop].\n\n"
                 "Mijn advies is [advies].\n\n"
                 "Heeft u vragen, dan hoor ik die graag.\n\n"
                 "Met vriendelijke groet,",
    },
    "Betalingsherinnering": {
        "onderwerp": "Betalingsherinnering",
        "tekst": "Geachte [aanhef],\n\n"
                 "Volgens onze administratie is factuur [factuurnummer] van [factuurdatum], "
                 "met een bedrag van € [bedrag], nog niet betaald.\n\n"
                 "Wilt u het bedrag binnen 14 dagen overmaken, onder vermelding van het factuurnummer? "
                 "Heeft u al betaald, dan kunt u deze brief als niet verzonden beschouwen.\n\n"
                 "Met vriendelijke groet,",
    },
}


def laad_sjablonen():
    if not SJABLONEN_PAD.exists():
        return {naam: dict(v) for naam, v in STANDAARD_SJABLONEN.items()}
    return lees_json(SJABLONEN_PAD)


def invulvelden(tekst):
    """Unieke invulvelden in volgorde van voorkomen."""
    return list(dict.fromkeys(INVULVELD.findall(tekst)))


def vul_in(tekst, waarden):
    """Vervangt [veld] door de ingevulde waarde. Lege velden blijven staan, zodat ze opvallen."""
    def vervang(m):
        waarde = waarden.get(m.group(1), "").strip()
        if not waarde:
            return m.group(0)
        na = m.string[m.end():m.end() + 1]
        if na in (".", "!", "?") and waarde.endswith(na):
            waarde = waarde[:-1]  # geen dubbele punt als de notitie al met een punt eindigt
        return waarde
    return INVULVELD.sub(vervang, tekst)


def briefpad(cfg, datum, onderwerp, geadresseerde):
    """Jaarmap met een bestandsnaam als '2026-12-25 - Verslag - Huisarts Jansen.pdf'."""
    eerste = (geadresseerde.strip().splitlines() or [""])[0]
    delen = [datum.strftime("%Y-%m-%d"), onderwerp.strip()[:60], eerste.strip()[:60]]
    naam = " - ".join(d for d in delen if d)
    naam = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", naam) + ".pdf"
    pad = Path(cfg.get("briefmap") or (BASE / "brieven")) / f"{datum.year:04d}"
    pad.mkdir(parents=True, exist_ok=True)
    return pad / naam


def maak_brief(doel, cfg, b):
    """b bevat geadresseerde, datum, onderwerp, tekst en ondertekenaar."""
    bp = briefpapier_pad(cfg)
    gewoon, vet = _lettertypen()
    w, h = A4
    links, breedte = 20 * mm, w - 40 * mm
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)

    def begin_pagina():
        if not bp:
            _teken_kop_zonder_briefpapier(c, cfg, gewoon)
        c.setFont(gewoon, 10)

    begin_pagina()
    y = h - 60 * mm
    for regel in b["geadresseerde"].strip().splitlines():
        for deel in simpleSplit(regel, gewoon, 10, 90 * mm):  # rechts staat de kop van het briefpapier
            c.drawString(links, y, deel)
            y -= 5 * mm

    y = min(y - 8 * mm, h - 92 * mm)
    c.drawString(links, y, f"Harlingen, {b['datum'].strftime('%d-%m-%Y')}")
    y -= 9 * mm
    if b["onderwerp"].strip():
        c.setFont(vet, 10)
        for deel in simpleSplit("Betreft: " + b["onderwerp"].strip(), vet, 10, breedte):
            c.drawString(links, y, deel)
            y -= 5 * mm
        c.setFont(gewoon, 10)
        y -= 4 * mm

    tekst = b["tekst"].strip()
    if b["ondertekenaar"].strip():
        tekst += "\n\n\n" + b["ondertekenaar"].strip()
    for alinea in tekst.replace("\t", "    ").split("\n"):
        for deel in simpleSplit(alinea, gewoon, 10, breedte) or [""]:
            if y < 28 * mm:
                c.showPage()
                begin_pagina()
                y = h - 62 * mm
            c.drawString(links, y, deel)
            y -= 5 * mm
    c.save()

    buf.seek(0)
    schrijver = PdfWriter()
    for inhoud in PdfReader(buf).pages:
        if bp:
            schrijver.add_page(PdfReader(str(bp)).pages[0])
            schrijver.pages[-1].merge_page(inhoud)
        else:
            schrijver.add_page(inhoud)
    with open(doel, "wb") as f:
        schrijver.write(f)


# ---------------------------------------------------------------- register van eigen facturen

FACTUREN_PAD = BASE / "facturen.json"


def laad_facturen():
    if not FACTUREN_PAD.exists():
        return []
    return lees_json(FACTUREN_PAD)


def factuurmap(cfg, jaar):
    """Jaarmap (bijv. 2026) binnen de ingestelde map, of binnen 'facturen' naast het programma."""
    pad = Path(cfg.get("factuurmap") or (BASE / "facturen")) / f"{jaar:04d}"
    pad.mkdir(parents=True, exist_ok=True)
    return pad


def bestandsnaam_factuur(nummer, klant):
    """Bijv. 'FR24-1 - Jan de Vries.pdf'. Verboden bestandstekens worden vervangen."""
    naam = f"{nummer} - {klant}.pdf"
    return re.sub(r'[\\/:*?"<>|]', "-", naam).strip()


def sla_facturen_op(lijst):
    schrijf_json(FACTUREN_PAD, lijst)


def nummer_bestaat(nummer):
    return any(f["nummer"] == nummer for f in laad_facturen())


def registreer_factuur(nummer, datum, klant, totaal, pad):
    lijst = laad_facturen()
    lijst.append({"nummer": nummer, "datum": datum, "klant": klant, "totaal": totaal,
                  "bestand": str(pad), "status": "open", "betaald_op": None})
    sla_facturen_op(lijst)


# ---------------------------------------------------------------- automatische update en snelkoppeling

GITHUB_API = "https://api.github.com/repos/PietFace/factuurmaken/releases/latest"
UPDATE_BESTANDEN = ["factuur_tool.py", "requirements.txt", "start.bat", "LEESMIJ.md",
                    "logo.png", "briefpapier.pdf", "icon.ico", "VERSIE.txt"]
VERSIE_PAD = BASE / "VERSIE.txt"
MAP_ZONDER_VENSTER = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _versie(tekst):
    return tuple(int(deel) for deel in tekst.strip().lstrip("v").split("."))


def _lees_url(url, timeout=10):
    import urllib.request
    verzoek = urllib.request.Request(url, headers={"User-Agent": "factuurmaken-updater"})
    with urllib.request.urlopen(verzoek, timeout=timeout) as r:
        return r.read()


def zoek_update():
    """
    Kijkt naar de nieuwste release op GitHub. Geeft (versie, zip-url, sha256-url) als die nieuwer is,
    anders None. Zonder internet of bij een fout: None, en het programma gaat gewoon door.
    """
    try:
        release = json.loads(_lees_url(GITHUB_API))
        nieuw = release["tag_name"].lstrip("v")
        huidig = VERSIE_PAD.read_text(encoding="utf-8").strip() if VERSIE_PAD.exists() else "0.0.0"
        if _versie(nieuw) <= _versie(huidig):
            return None
        downloads = {a["name"]: a["browser_download_url"] for a in release["assets"]}
        return nieuw, downloads["Factuurmaken.zip"], downloads["Factuurmaken.zip.sha256"]
    except Exception:  # noqa: BLE001
        return None


def _installeer_pakketten(nieuw):
    """Installeert gewijzigde Python-pakketten vóór de update. Mislukt dat, dan gaat de update niet door."""
    huidig = BASE / "requirements.txt"
    if not nieuw.exists() or (huidig.exists() and huidig.read_text(encoding="utf-8").split()
                              == nieuw.read_text(encoding="utf-8").split()):
        return
    python = Path(sys.executable).with_name("python.exe")
    if not python.exists():
        python = Path(sys.executable)
    subprocess.run([str(python), "-m", "pip", "install", "-r", str(nieuw)], check=True, capture_output=True,
                   creationflags=MAP_ZONDER_VENSTER, timeout=600)


def installeer_update(zip_url, sha_url):
    """
    Downloadt de release-zip, controleert de SHA-256 en zet pas daarna de bestanden neer.
    Klopt de controlesom niet, dan wordt er niets vervangen.
    """
    import hashlib
    import tempfile
    import zipfile

    zipdata = _lees_url(zip_url, timeout=120)
    verwacht = _lees_url(sha_url).decode("utf-8").split()[0].lower()
    if hashlib.sha256(zipdata).hexdigest() != verwacht:
        raise ValueError("controlesom van de update klopt niet")

    tmp = Path(tempfile.mkdtemp())
    try:
        zpad = tmp / "update.zip"
        zpad.write_bytes(zipdata)
        with zipfile.ZipFile(zpad) as z:
            z.extractall(tmp / "uit")
        bron = tmp / "uit"
        _installeer_pakketten(bron / "requirements.txt")
        for naam in UPDATE_BESTANDEN:
            if (bron / naam).exists():
                shutil.copyfile(bron / naam, BASE / (naam + ".nieuw"))
        for naam in ["factuur_tool.py", "VERSIE.txt"]:
            if not (BASE / (naam + ".nieuw")).exists():
                raise ValueError(f"{naam} ontbreekt in de update")
        for naam in UPDATE_BESTANDEN:
            nieuw = BASE / (naam + ".nieuw")
            if nieuw.exists():
                nieuw.replace(BASE / naam)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def maak_snelkoppeling():
    """Zet eenmalig een snelkoppeling met icoon op het bureaublad (alleen Windows)."""
    if sys.platform != "win32":
        return
    marker = BASE / ".snelkoppeling_gemaakt"
    if marker.exists():
        return
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    if not pythonw.exists():
        pythonw = Path(sys.executable)
    icoon = BASE / "icon.ico"
    icoon_regel = f"$s.IconLocation = '{icoon},0'" if icoon.exists() else ""
    script = f"""
$bureaublad = [Environment]::GetFolderPath('Desktop')
$s = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $bureaublad 'Factuurtool.lnk'))
$s.TargetPath = '{pythonw}'
$s.Arguments = '"{BASE / "factuur_tool.py"}"'
$s.WorkingDirectory = '{BASE}'
$s.Description = 'Factuurtool'
{icoon_regel}
$s.Save()
"""
    try:
        subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True,
                       creationflags=MAP_ZONDER_VENSTER, timeout=60)
        marker.write_text("ok", encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass  # geen snelkoppeling is geen reden om het programma niet te starten


# ---------------------------------------------------------------- GUI (huisstijl Rozengracht24)

KLEUR = {
    "ink": "#0A4A58", "cyan": "#0A7C8F", "deep": "#083D48", "mist": "#F7F4EF",
    "sand": "#E3DDD3", "lijn": "#E5E5E5", "tekst": "#303030", "grijs": "#5F5F5F",
    "wit": "#FFFFFF",
}
LETTER = "Manrope"  # als Manrope niet is geinstalleerd, kiest Windows een standaardletter


def laad_logo_voor_gui(breedte=220):
    pad = BASE / "logo.png"
    if not pad.exists():
        return None
    img = Image.open(pad).convert("RGBA")
    hoogte = round(img.height * breedte / img.width)
    return ImageTk.PhotoImage(img.resize((breedte, hoogte), Image.LANCZOS))


def knop(parent, tekst, commando, primair=True):
    return tk.Button(
        parent, text=tekst, command=commando, cursor="hand2", relief="flat", bd=0,
        font=(LETTER, 11, "bold"), padx=16, pady=10,
        bg=KLEUR["cyan"] if primair else KLEUR["wit"],
        fg=KLEUR["wit"] if primair else KLEUR["ink"],
        activebackground=KLEUR["ink"] if primair else KLEUR["mist"],
        activeforeground=KLEUR["wit"] if primair else KLEUR["ink"],
        highlightthickness=1,
        highlightbackground=KLEUR["cyan"] if primair else KLEUR["sand"],
    )


def invoerveld(parent, breedte):
    return tk.Entry(parent, width=breedte, font=(LETTER, 10), relief="flat", bd=0,
                    bg=KLEUR["wit"], fg=KLEUR["tekst"], insertbackground=KLEUR["ink"],
                    highlightthickness=1, highlightbackground=KLEUR["sand"],
                    highlightcolor=KLEUR["cyan"])


def tekstlabel(parent, tekst, grootte=10, stijl="normal", kleur="tekst", achtergrond="wit"):
    return tk.Label(parent, text=tekst, font=(LETTER, grootte, stijl),
                    fg=KLEUR[kleur], bg=KLEUR[achtergrond])


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Factuurtool - Rozengracht24")
        self.configure(bg=KLEUR["mist"])
        self.resizable(False, False)
        self._logo = laad_logo_voor_gui()

        kop = tk.Frame(self, bg=KLEUR["mist"])
        kop.pack(fill="x", pady=(28, 0))
        if self._logo:
            tk.Label(kop, image=self._logo, bg=KLEUR["mist"]).pack()
        tekstlabel(kop, "Factuurtool", 20, "bold", "ink", "mist").pack(pady=(14, 0))
        tekstlabel(kop, "Facturen en brieven op het briefpapier van de praktijk",
                   10, "normal", "grijs", "mist").pack(pady=(4, 0))

        kaart = tk.Frame(self, bg=KLEUR["wit"], highlightthickness=1, highlightbackground=KLEUR["lijn"])
        kaart.pack(padx=32, pady=24, fill="x")
        knop(kaart, "Intramed-factuur(en) voorzien van logo", self.logo_op_pdf, True).pack(
            padx=24, pady=(24, 10), fill="x")
        knop(kaart, "Intramed-PDF omzetten naar factuur", self.intramed_omzetten, True).pack(
            padx=24, pady=6, fill="x")
        knop(kaart, "Nieuwe factuur maken", self.nieuwe_factuur, True).pack(padx=24, pady=6, fill="x")
        knop(kaart, "Nieuwe brief maken", self.nieuwe_brief, True).pack(padx=24, pady=6, fill="x")
        knop(kaart, "Facturen en betalingen", self.facturen_tonen, False).pack(padx=24, pady=6, fill="x")
        knop(kaart, "Instellingen", self.instellingen, False).pack(padx=24, pady=(10, 24), fill="x")

        tekstlabel(self, "Fysiotherapie Rozengracht24 - Harlingen", 9, "normal", "grijs", "mist").pack(
            side="bottom", pady=14)
        self.after(300, self._update_bij_start)

    def report_callback_exception(self, soort, fout, spoor):
        """Zonder zwart venster is een onverwachte fout anders onzichtbaar."""
        messagebox.showerror("Er ging iets mis", str(fout) or soort.__name__)

    def _update_bij_start(self):
        """Zoekt en installeert de update op de achtergrond, zodat het venster bruikbaar blijft."""
        self._update_melding = None

        def werk():
            maak_snelkoppeling()
            gevonden = zoek_update()
            if not gevonden:
                return
            nieuw, zip_url, sha_url = gevonden
            try:
                installeer_update(zip_url, sha_url)
            except Exception as e:  # noqa: BLE001
                self._update_melding = (f"De update naar versie {nieuw} is niet gelukt. "
                                        f"Je kunt gewoon doorwerken met de huidige versie.\n\n{e}")
                return
            self._update_melding = (f"Factuurtool is bijgewerkt naar versie {nieuw}.\n"
                                    "Sluit het programma en start het opnieuw om de nieuwe versie te gebruiken.")

        self._update_draad = threading.Thread(target=werk)
        self._update_draad.start()
        self.after(500, self._wacht_op_update)

    def _wacht_op_update(self):
        if self._update_draad.is_alive():
            self.after(500, self._wacht_op_update)
        elif self._update_melding:
            messagebox.showinfo("Update", self._update_melding)

    def logo_op_pdf(self):
        cfg = laad_config()  # altijd vers, zodat wijzigingen in config.json meedoen
        if not logo_pad(cfg).exists():
            messagebox.showerror("Logo ontbreekt",
                                 f"Logo niet gevonden:\n{logo_pad(cfg)}\n\nZet logo.png in de map van het programma.")
            return
        bestanden = filedialog.askopenfilenames(title="Kies factuur(en)", filetypes=[("PDF", "*.pdf")])
        if not bestanden:
            return
        uitvoer = Path(bestanden[0]).parent / "met_logo"
        uitvoer.mkdir(exist_ok=True)
        fouten, waarschuwingen = [], []
        for pad in bestanden:
            naam = Path(pad).name
            try:
                for w in voorzie_van_logo(pad, uitvoer / naam, cfg):
                    waarschuwingen.append(f"{naam}: {w}")
            except Exception as e:  # noqa: BLE001
                fouten.append(f"{naam}: {e}")

        tekst = f"{len(bestanden)} factuur/facturen verwerkt in:\n{uitvoer}"
        if waarschuwingen:
            tekst += "\n\nLet op:\n" + "\n".join(waarschuwingen)
        if fouten:
            tekst += "\n\nNiet gelukt:\n" + "\n".join(fouten)
            messagebox.showwarning("Niet alles gelukt", tekst)
        elif waarschuwingen:
            messagebox.showwarning("Klaar, met waarschuwing", tekst)
        else:
            messagebox.showinfo("Klaar", tekst)
        if sys.platform == "win32" and not fouten:
            os.startfile(uitvoer)

    def intramed_omzetten(self):
        cfg = laad_config()
        bestanden = filedialog.askopenfilenames(title="Kies Intramed-factuur(en)", filetypes=[("PDF", "*.pdf")])
        if not bestanden:
            return
        uitvoer = Path(bestanden[0]).parent / "omgezet"
        uitvoer.mkdir(exist_ok=True)
        fouten, waarschuwingen, klaar = [], [], 0
        for pad in bestanden:
            naam = Path(pad).name
            try:
                g = lees_intramed(pad)
                doel = uitvoer / f"Factuur_{g['nummer']}.pdf"
                if doel.exists() and not messagebox.askyesno(
                        "Bestaat al", f"{doel.name} bestaat al in de map omgezet.\n\nOverschrijven met {naam}?"):
                    waarschuwingen.append(f"{naam}: overgeslagen, {doel.name} bestond al.")
                    continue
                maak_factuur(doel, cfg, g)
                waarschuwingen += [f"{naam}: {w}" for w in g["waarschuwingen"]]
                klaar += 1
            except Exception as e:  # noqa: BLE001
                fouten.append(f"{naam}: {e}")
        tekst = f"{klaar} factuur/facturen omgezet in:\n{uitvoer}"
        if waarschuwingen:
            tekst += "\n\nLet op:\n" + "\n".join(waarschuwingen)
        if fouten:
            tekst += "\n\nNiet gelukt:\n" + "\n".join(fouten)
            messagebox.showwarning("Niet alles gelukt", tekst)
        elif waarschuwingen:
            messagebox.showwarning("Klaar, met waarschuwing", tekst)
        else:
            messagebox.showinfo("Klaar", tekst)
        if sys.platform == "win32" and klaar:
            os.startfile(uitvoer)

    def nieuwe_factuur(self):
        NieuweFactuur(self)

    def nieuwe_brief(self):
        NieuweBrief(self)

    def facturen_tonen(self):
        FacturenVenster(self)

    def instellingen(self):
        InstellingenVenster(self)


class InstellingenVenster(tk.Toplevel):
    BEDRIJF_VELDEN = [("Naam", "naam"), ("Adres", "adres"), ("Postcode en plaats", "postcode_plaats"),
                      ("Telefoon", "telefoon"), ("E-mail", "email"), ("KvK-nummer", "kvk"),
                      ("BTW-nummer", "btw"), ("IBAN", "iban")]
    OVERIGE_VELDEN = [("Factuurnummer-voorvoegsel (bijv. FR24-)", "factuurnummer_prefix"),
                      ("Volgend factuurnummer (getal, bijv. 1)", "volgend_nummer"),
                      ("Betaaltermijn in dagen", "betaaltermijn_dagen"),
                      ("Briefpapier (bestandsnaam)", "briefpapier"),
                      ("Intramed-logo: afstand links (mm)", "logo_x_mm"),
                      ("Intramed-logo: afstand boven (mm)", "logo_top_mm"),
                      ("Intramed-logo: breedte (mm)", "logo_breedte_mm")]
    GEHELE_GETALLEN = ("volgend_nummer", "betaaltermijn_dagen")
    MM_GETALLEN = ("logo_x_mm", "logo_top_mm", "logo_breedte_mm")

    def __init__(self, master):
        super().__init__(master)
        self.title("Instellingen - Factuurtool")
        self.configure(bg=KLEUR["mist"])
        self.resizable(False, False)
        cfg = laad_config()

        tekstlabel(self, "Instellingen", 16, "bold", "ink", "mist").pack(anchor="w", padx=24, pady=(20, 8))
        kaart = tk.Frame(self, bg=KLEUR["wit"], highlightthickness=1, highlightbackground=KLEUR["lijn"])
        kaart.pack(padx=24, pady=(0, 24))
        inhoud = tk.Frame(kaart, bg=KLEUR["wit"])
        inhoud.pack(padx=24, pady=24)

        self.velden = {}

        def kolom(nr, titel):
            f = tk.Frame(inhoud, bg=KLEUR["wit"])
            f.grid(row=0, column=nr, sticky="n", padx=(0 if nr == 0 else 28, 0))
            tekstlabel(f, titel, 11, "bold", "ink").grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))
            return f

        def veld(f, rij, label, sleutel, waarde):
            tekstlabel(f, label).grid(row=rij, column=0, sticky="w", pady=3, padx=(0, 12))
            e = invoerveld(f, 28)
            e.insert(0, str(waarde))
            e.grid(row=rij, column=1, sticky="w", pady=3)
            self.velden[sleutel] = e

        links = kolom(0, "Bedrijfsgegevens")
        for rij, (label, sleutel) in enumerate(self.BEDRIJF_VELDEN, start=1):
            veld(links, rij, label, ("bedrijf", sleutel), cfg["bedrijf"].get(sleutel, ""))

        rechts = kolom(1, "Facturen, brieven en logo")
        rij = 1
        for label, sleutel in self.OVERIGE_VELDEN:
            veld(rechts, rij, label, ("", sleutel), cfg.get(sleutel, ""))
            rij += 1
        for label, sleutel, standaard in (("Map voor facturen", "factuurmap", "facturen"),
                                          ("Map voor brieven", "briefmap", "brieven")):
            veld(rechts, rij, label, ("", sleutel), cfg.get(sleutel, ""))
            knop(rechts, "Kies map...", lambda s=sleutel: self.kies_map(s), False).grid(
                row=rij, column=2, padx=(8, 0), pady=2)
            rij += 1
            tekstlabel(rechts, f"Leeg = map '{standaard}' naast het programma, per jaar een eigen map",
                       9, "normal", "grijs").grid(row=rij, column=1, columnspan=2, sticky="w")
            rij += 1

        knop(inhoud, "Opslaan", self.opslaan, True).grid(row=1, column=0, columnspan=2, sticky="we", pady=(22, 0))

    def kies_map(self, sleutel):
        gekozen = filedialog.askdirectory(parent=self, title="Kies een map")
        if gekozen:
            e = self.velden[("", sleutel)]
            e.delete(0, "end")
            e.insert(0, gekozen)

    def opslaan(self):
        cfg = laad_config()
        try:
            for (groep, sleutel), e in self.velden.items():
                tekst = e.get().strip()
                if sleutel in self.GEHELE_GETALLEN:
                    waarde = int(tekst)
                elif sleutel in self.MM_GETALLEN:
                    waarde = _getal(tekst)
                else:
                    waarde = tekst
                if groep:
                    cfg[groep][sleutel] = waarde
                else:
                    cfg[sleutel] = waarde
        except ValueError:
            messagebox.showerror("Fout", "Volgend factuurnummer en betaaltermijn moeten hele getallen zijn. "
                                         "De logo-maten moeten getallen in mm zijn.", parent=self)
            return
        sla_config_op(cfg)
        messagebox.showinfo("Opgeslagen", "De instellingen zijn opgeslagen.", parent=self)
        self.destroy()


class FacturenVenster(tk.Toplevel):
    KOLOMMEN = (("nummer", "Nummer", 90), ("datum", "Datum", 90), ("klant", "Klant", 230),
                ("bedrag", "Bedrag", 100), ("status", "Status", 130))

    def __init__(self, master):
        super().__init__(master)
        self.title("Facturen - Factuurtool")
        self.configure(bg=KLEUR["mist"])
        self.geometry("760x480")

        tekstlabel(self, "Facturen en betalingen", 16, "bold", "ink", "mist").pack(anchor="w", padx=20, pady=(16, 2))
        self.samenvatting = tekstlabel(self, "", 10, "normal", "grijs", "mist")
        self.samenvatting.pack(anchor="w", padx=20, pady=(0, 8))

        kader = tk.Frame(self, bg=KLEUR["mist"])
        kader.pack(fill="both", expand=True, padx=20)
        self.tabel = ttk.Treeview(kader, columns=[k for k, _, _ in self.KOLOMMEN], show="headings", height=14)
        for sleutel, kop, breedte in self.KOLOMMEN:
            self.tabel.heading(sleutel, text=kop)
            self.tabel.column(sleutel, width=breedte, anchor="w")
        self.tabel.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(kader, orient="vertical", command=self.tabel.yview)
        scroll.pack(side="right", fill="y")
        self.tabel.configure(yscrollcommand=scroll.set)

        knoppen = tk.Frame(self, bg=KLEUR["mist"])
        knoppen.pack(fill="x", padx=20, pady=16)
        knop(knoppen, "Markeer als betaald", lambda: self._zet_status("betaald"), True).pack(side="left", padx=(0, 8))
        knop(knoppen, "Markeer als open", lambda: self._zet_status("open"), False).pack(side="left", padx=(0, 8))
        knop(knoppen, "Open PDF", self._open_pdf, False).pack(side="left")

        self._vernieuw()

    def _vernieuw(self):
        self.tabel.delete(*self.tabel.get_children())
        lijst = sorted(laad_facturen(), key=lambda f: (f["datum"][6:], f["datum"][3:5], f["datum"][:2]), reverse=True)
        for f in lijst:
            if f["status"] == "betaald":
                status = f"Betaald {f['betaald_op']}"
            else:
                status = "Open"
            self.tabel.insert("", "end", iid=f["nummer"],
                              values=(f["nummer"], f["datum"], f["klant"], euro(f["totaal"]), status))
        open_facturen = [f for f in lijst if f["status"] == "open"]
        self.samenvatting.config(
            text=f"Open: {len(open_facturen)} factuur/facturen, totaal {euro(sum(f['totaal'] for f in open_facturen))}"
                 f"   |   Betaald: {len(lijst) - len(open_facturen)}")

    def _geselecteerd(self):
        sel = self.tabel.selection()
        return sel[0] if sel else None

    def _zet_status(self, status):
        nummer = self._geselecteerd()
        if not nummer:
            messagebox.showinfo("Kies een factuur", "Klik eerst op een factuur in de lijst.", parent=self)
            return
        lijst = laad_facturen()
        for f in lijst:
            if f["nummer"] == nummer:
                f["status"] = status
                f["betaald_op"] = datetime.now().strftime("%d-%m-%Y") if status == "betaald" else None
        sla_facturen_op(lijst)
        self._vernieuw()

    def _open_pdf(self):
        nummer = self._geselecteerd()
        if not nummer:
            messagebox.showinfo("Kies een factuur", "Klik eerst op een factuur in de lijst.", parent=self)
            return
        pad = next((Path(f["bestand"]) for f in laad_facturen() if f["nummer"] == nummer), None)
        if not pad or not pad.exists():
            messagebox.showerror("Niet gevonden", "Het PDF-bestand bestaat niet meer op deze plek.", parent=self)
            return
        if sys.platform == "win32":
            os.startfile(pad)
        else:
            subprocess.Popen(["xdg-open", str(pad)])


class NieuweFactuur(tk.Toplevel):
    AANTAL_REGELS = 6

    def __init__(self, master):
        super().__init__(master)
        self.title("Nieuwe factuur - Factuurtool")
        self.configure(bg=KLEUR["mist"])
        self.resizable(False, False)
        cfg = laad_config()

        tekstlabel(self, "Nieuwe factuur", 16, "bold", "ink", "mist").pack(anchor="w", padx=24, pady=(20, 8))
        kaart = tk.Frame(self, bg=KLEUR["wit"], highlightthickness=1, highlightbackground=KLEUR["lijn"])
        kaart.pack(padx=24, pady=(0, 24))
        inhoud = tk.Frame(kaart, bg=KLEUR["wit"])
        inhoud.pack(padx=24, pady=24)

        velden = [("Klantnaam", "naam"), ("Adres", "adres"), ("Postcode en plaats", "postcode_plaats")]
        self.klant = {}
        for i, (tekst, sleutel) in enumerate(velden):
            tekstlabel(inhoud, tekst).grid(row=i, column=0, sticky="w", pady=4, padx=(0, 12))
            e = invoerveld(inhoud, 44)
            e.grid(row=i, column=1, columnspan=3, sticky="we", pady=4)
            self.klant[sleutel] = e

        tekstlabel(inhoud, "Factuurnummer").grid(row=3, column=0, sticky="w", pady=4, padx=(0, 12))
        self.nummer = invoerveld(inhoud, 18)
        self.nummer.insert(0, f"{cfg['factuurnummer_prefix']}{cfg['volgend_nummer']}")
        self.nummer.grid(row=3, column=1, sticky="w", pady=4)
        tekstlabel(inhoud, "Datum (dd-mm-jjjj)").grid(row=3, column=2, sticky="e", padx=(12, 8))
        self.datum = invoerveld(inhoud, 12)
        self.datum.insert(0, datetime.now().strftime("%d-%m-%Y"))
        self.datum.grid(row=3, column=3, sticky="w", pady=4)

        for j, tekst in enumerate(["Omschrijving", "Aantal", "Stuksprijs (€)", "BTW (€ of %)"]):
            tekstlabel(inhoud, tekst, 9, "bold", "ink").grid(row=4, column=j, sticky="w", pady=(18, 4), padx=(0, 8))
        self.regels = []
        for i in range(self.AANTAL_REGELS):
            rij = [invoerveld(inhoud, 34), invoerveld(inhoud, 6), invoerveld(inhoud, 10), invoerveld(inhoud, 10)]
            rij[1].insert(0, "1")
            rij[3].insert(0, "0,00")  # of bijvoorbeeld 21%
            for j, w in enumerate(rij):
                w.grid(row=5 + i, column=j, sticky="w", pady=3, padx=(0, 8))
            self.regels.append(rij)

        knop(inhoud, "Factuur opslaan als PDF", self.opslaan, True).grid(
            row=5 + self.AANTAL_REGELS, column=0, columnspan=4, pady=(22, 0), sticky="we")

    def opslaan(self):
        cfg = laad_config()  # vers inlezen, zodat we niets oudes terugschrijven

        klant = {k: e.get().strip() for k, e in self.klant.items()}
        if not klant["naam"]:
            messagebox.showerror("Fout", "Vul de klantnaam in.", parent=self)
            return

        try:
            factuurdatum = datetime.strptime(self.datum.get().strip(), "%d-%m-%Y")
        except ValueError:
            messagebox.showerror("Fout", "Datum moet dd-mm-jjjj zijn, bijv. 18-12-2026.", parent=self)
            return

        regels, tarieven = [], []
        for nr, (omschr, aantal, stuk, btw_bedrag) in enumerate(self.regels, start=1):
            if not omschr.get().strip():
                if stuk.get().strip() or btw_bedrag.get().strip() not in ("", "0,00"):
                    messagebox.showerror("Fout", f"Regel {nr} heeft wel een prijs of btw, maar geen omschrijving.",
                                         parent=self)
                    return
                continue
            try:
                a_, s_ = _getal(aantal.get()), _getal(stuk.get())
                basis = _keer(a_, s_)
                b_, tarief = _btw_bedrag(btw_bedrag.get(), basis)
            except ValueError:
                messagebox.showerror("Fout", f"Controleer aantal, stuksprijs en btw bij '{omschr.get()}'.", parent=self)
                return
            regels.append((omschr.get().strip(), a_, s_, b_, round(basis + b_, 2)))
            tarieven.append(tarief)
        if not regels:
            messagebox.showerror("Fout", "Vul minstens één regel in.", parent=self)
            return

        nummer = self.nummer.get().strip()
        if not nummer:
            messagebox.showerror("Fout", "Vul een factuurnummer in.", parent=self)
            return
        if nummer_bestaat(nummer):
            messagebox.showerror("Fout", f"Factuurnummer {nummer} staat al in het overzicht. Kies een ander nummer.",
                                 parent=self)
            return
        try:
            doel = factuurmap(cfg, factuurdatum.year) / bestandsnaam_factuur(nummer, klant["naam"])
        except OSError as e:
            messagebox.showerror("Fout", f"De map voor facturen kan niet worden gebruikt:\n{e}\n\n"
                                         "Kies een andere map in Instellingen.", parent=self)
            return
        if doel.exists() and not messagebox.askyesno(
                "Bestaat al", f"Er staat al een factuur met deze naam:\n{doel.name}\n\nOverschrijven?", parent=self):
            return
        g = {
            "klant": klant,
            "datum": factuurdatum,
            "nummer": nummer,
            "regels": regels,
            "tarieven": tarieven,
            "btw": round(sum(r[3] for r in regels), 2),
            "totaal": round(sum(r[4] for r in regels), 2),
        }
        try:
            maak_factuur(doel, cfg, g)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Fout", f"Factuur kon niet worden gemaakt:\n{e}", parent=self)
            return
        registreer_factuur(nummer, factuurdatum.strftime("%d-%m-%Y"), klant["naam"], g["totaal"], doel)

        # Teller ophogen als het het automatische nummer was (met verse config)
        auto = f"{cfg['factuurnummer_prefix']}{cfg['volgend_nummer']}"
        if nummer == auto:
            cfg["volgend_nummer"] += 1
            sla_config_op(cfg)
        messagebox.showinfo("Klaar", f"Factuur opgeslagen:\n{doel}", parent=self)
        self.destroy()


class NieuweBrief(tk.Toplevel):
    def __init__(self, master):
        super().__init__(master)
        self.title("Nieuwe brief - Factuurtool")
        self.configure(bg=KLEUR["mist"])
        self.sjablonen = laad_sjablonen()
        self.invoer = {}
        self._opgebouwd = ""  # laatst automatisch gezette tekst, om eigen wijzigingen te herkennen

        kaart = tk.Frame(self, bg=KLEUR["wit"], highlightthickness=1, highlightbackground=KLEUR["lijn"])
        kaart.pack(padx=20, pady=20, fill="both", expand=True)
        links = tk.Frame(kaart, bg=KLEUR["wit"])
        links.pack(side="left", fill="y", padx=(20, 10), pady=16)
        rechts = tk.Frame(kaart, bg=KLEUR["wit"])
        rechts.pack(side="left", fill="both", expand=True, padx=(10, 20), pady=16)

        tekstlabel(links, "Sjabloon", 10, "bold", "ink").pack(anchor="w")
        self.keuze = ttk.Combobox(links, state="readonly", width=34)
        self.keuze.pack(anchor="w", pady=(2, 8))
        self.keuze.bind("<<ComboboxSelected>>", lambda _e: self.kies_sjabloon())

        tekstlabel(links, "Aan (naam en adres)").pack(anchor="w")
        self.aan = self._tekstvak(links, 36, 3)
        self.aan.pack(anchor="w", pady=(2, 6))
        self.datum = self._regel(links, "Datum (dd-mm-jjjj)")
        self.datum.insert(0, datetime.now().strftime("%d-%m-%Y"))
        self.onderwerp = self._regel(links, "Onderwerp")
        self.ondertekenaar = self._regel(links, "Ondertekenaar")

        self.velden_kader = tk.Frame(links, bg=KLEUR["wit"])
        self.velden_kader.pack(anchor="w", fill="x")

        tekstlabel(rechts, "Tekst van de brief (hier kun je alles aanpassen)", 10, "bold", "ink").pack(anchor="w")
        self.tekst = self._tekstvak(rechts, 72, 22)
        self.tekst.pack(fill="both", expand=True, pady=(2, 10))
        knoppen = tk.Frame(rechts, bg=KLEUR["wit"])
        knoppen.pack(fill="x")
        knop(knoppen, "Brief opslaan als PDF", self.opslaan, True).pack(side="left", padx=(0, 8))
        knop(knoppen, "Bewaar als sjabloon", self.bewaar_sjabloon, False).pack(side="left", padx=(0, 8))
        knop(knoppen, "Verwijder sjabloon", self.verwijder_sjabloon, False).pack(side="left")

        self._ververs_keuze(next(iter(self.sjablonen), ""))
        self._bewaard = self.tekst.get("1.0", "end-1c")
        self.protocol("WM_DELETE_WINDOW", self.sluiten)

    def sluiten(self):
        tekst = self.tekst.get("1.0", "end-1c")
        if tekst not in (self._bewaard, self._opgebouwd) and not messagebox.askyesno(
                "Sluiten", "De brief is nog niet opgeslagen. Toch sluiten?", parent=self):
            return
        self.destroy()

    def _tekstvak(self, parent, breedte, hoogte):
        return tk.Text(parent, width=breedte, height=hoogte, wrap="word", undo=True, font=(LETTER, 10),
                       relief="flat", bd=0, padx=4, pady=2, fg=KLEUR["tekst"], highlightthickness=1,
                       highlightbackground=KLEUR["sand"], highlightcolor=KLEUR["cyan"])

    def _regel(self, parent, label):
        tekstlabel(parent, label).pack(anchor="w")
        e = invoerveld(parent, 36)
        e.pack(anchor="w", pady=(2, 6))
        return e

    def _ververs_keuze(self, naam):
        self.keuze.config(values=list(self.sjablonen))
        self.keuze.set(naam)
        if naam:
            self.kies_sjabloon()

    def _zet_tekst(self, tekst):
        self.tekst.delete("1.0", "end")
        self.tekst.insert("1.0", tekst)
        self._opgebouwd = self.tekst.get("1.0", "end-1c")

    def _zelf_gewijzigd(self):
        return self.tekst.get("1.0", "end-1c") != self._opgebouwd

    def kies_sjabloon(self):
        if self._zelf_gewijzigd() and not messagebox.askyesno(
                "Tekst vervangen", "Je hebt de tekst aangepast. Vervangen door het sjabloon?", parent=self):
            return
        sjabloon = self.sjablonen[self.keuze.get()]
        self.onderwerp.delete(0, "end")
        self.onderwerp.insert(0, sjabloon.get("onderwerp", ""))
        for w in self.velden_kader.winfo_children():
            w.destroy()
        self.invoer = {}
        velden = invulvelden(sjabloon["tekst"])
        if velden:
            tekstlabel(self.velden_kader, "Invullen", 10, "bold", "ink").grid(row=0, column=0, sticky="w", pady=(6, 2))
        for rij, naam in enumerate(velden, start=1):
            tekstlabel(self.velden_kader, naam).grid(row=rij, column=0, sticky="w", padx=(0, 6))
            e = invoerveld(self.velden_kader, 22)
            e.grid(row=rij, column=1, sticky="we", pady=1)
            self.invoer[naam] = e
        if velden:
            knop(self.velden_kader, "Zet in de brief", self.opbouwen, False).grid(
                row=len(velden) + 1, column=0, columnspan=2, sticky="we", pady=(6, 0))
        self._zet_tekst(sjabloon["tekst"])

    def opbouwen(self):
        sjabloon = self.sjablonen[self.keuze.get()]["tekst"]
        if self._zelf_gewijzigd():
            # eigen wijzigingen behouden: alleen de nog openstaande invulvelden vervangen
            basis = self.tekst.get("1.0", "end-1c")
        else:
            basis = sjabloon
        nieuw = vul_in(basis, {n: e.get() for n, e in self.invoer.items()})
        gewijzigd = self._zelf_gewijzigd()
        self.tekst.delete("1.0", "end")
        self.tekst.insert("1.0", nieuw)
        if not gewijzigd:
            self._opgebouwd = self.tekst.get("1.0", "end-1c")

    def opslaan(self):
        cfg = laad_config()
        aan = self.aan.get("1.0", "end-1c").strip()
        tekst = self.tekst.get("1.0", "end-1c").strip()
        if not aan or not tekst:
            messagebox.showerror("Fout", "Vul in ieder geval 'Aan' en de tekst in.", parent=self)
            return
        try:
            datum = datetime.strptime(self.datum.get().strip(), "%d-%m-%Y")
        except ValueError:
            messagebox.showerror("Fout", "Datum moet dd-mm-jjjj zijn, bijv. 25-12-2026.", parent=self)
            return
        open_velden = invulvelden(tekst + "\n" + self.onderwerp.get())
        if open_velden:
            messagebox.showerror("Nog niet ingevuld", "Deze velden staan nog open:\n- " + "\n- ".join(open_velden)
                                 + "\n\nVul ze in en klik op 'Zet in de brief', of pas de tekst aan.", parent=self)
            return
        try:
            doel = briefpad(cfg, datum, self.onderwerp.get(), aan)
        except OSError as e:
            messagebox.showerror("Fout", f"De map voor brieven kan niet worden gebruikt:\n{e}\n\n"
                                         "Kies een andere map in Instellingen.", parent=self)
            return
        if doel.exists() and not messagebox.askyesno(
                "Bestaat al", f"Deze brief bestaat al:\n{doel.name}\n\nOverschrijven?", parent=self):
            return
        try:
            maak_brief(doel, cfg, {"geadresseerde": aan, "datum": datum, "onderwerp": self.onderwerp.get(),
                                   "tekst": tekst, "ondertekenaar": self.ondertekenaar.get()})
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Fout", f"Brief kon niet worden gemaakt:\n{e}", parent=self)
            return
        self._bewaard = self.tekst.get("1.0", "end-1c")
        messagebox.showinfo("Klaar", f"Brief opgeslagen:\n{doel}", parent=self)
        if sys.platform == "win32":
            os.startfile(doel)  # venster blijft open, zodat je nog iets kunt verbeteren

    def bewaar_sjabloon(self):
        naam = simpledialog.askstring(
            "Sjabloon bewaren", "Naam van het sjabloon.\n\nLet op: bewaar geen gegevens van een cliënt in een "
            "sjabloon.\nZet daarvoor een invulveld tussen blokhaken, bijv. [naam cliënt].",
            initialvalue=self.keuze.get(), parent=self)
        if not naam or not naam.strip():
            return
        naam = naam.strip()
        if naam in self.sjablonen and not messagebox.askyesno(
                "Bestaat al", f"Sjabloon '{naam}' overschrijven met deze tekst?", parent=self):
            return
        self.sjablonen = laad_sjablonen()
        self.sjablonen[naam] = {"onderwerp": self.onderwerp.get().strip(),
                                "tekst": self.tekst.get("1.0", "end-1c")}
        schrijf_json(SJABLONEN_PAD, self.sjablonen)
        self._opgebouwd = self.tekst.get("1.0", "end-1c")
        self._ververs_keuze(naam)

    def verwijder_sjabloon(self):
        naam = self.keuze.get()
        if not naam or not messagebox.askyesno("Verwijderen", f"Sjabloon '{naam}' verwijderen?", parent=self):
            return
        self.sjablonen = laad_sjablonen()
        self.sjablonen.pop(naam, None)
        schrijf_json(SJABLONEN_PAD, self.sjablonen)
        self._ververs_keuze(next(iter(self.sjablonen), ""))


if __name__ == "__main__":
    App().mainloop()
