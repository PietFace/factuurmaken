"""
Factuurtool: voorziet Intramed-facturen van het logo en maakt nieuwe facturen.

Gebruik:
  - "Intramed-factuur(en) voorzien van logo": kies één of meer PDF's.
    Er komt een map "met_logo" naast de bronbestanden met de aangepaste PDF's.
  - "Nieuwe factuur maken": vul het formulier in, je krijgt een PDF met logo.
  - "Instellingen": opent config.json (logo, positie, bedrijfsgegevens).
"""

import io
import json
import re
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
import tkinter as tk

import pdfplumber
from PIL import Image, ImageTk
from pypdf import PdfReader, PdfWriter
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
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
    "standaard_btw_pct": 0,
    # Tekst die op een factuur zonder btw komt. Laat dit controleren door jullie accountant.
    "btw_vrijstelling_tekst": "Vrijgesteld van btw (artikel 11 Wet OB).",
    "factuurnummer_prefix": "",
    "volgend_nummer": 1,
    "betaaltermijn_dagen": 14,
}


def laad_config():
    """Leest config.json opnieuw in. Ontbrekende velden krijgen de standaardwaarde."""
    if not CONFIG_PAD.exists():
        CONFIG_PAD.write_text(json.dumps(STANDAARD_CONFIG, indent=2, ensure_ascii=False), encoding="utf-8")
    cfg = json.loads(CONFIG_PAD.read_text(encoding="utf-8"))
    for sleutel, waarde in STANDAARD_CONFIG.items():
        if isinstance(waarde, dict):
            huidig = cfg.get(sleutel) if isinstance(cfg.get(sleutel), dict) else {}
            cfg[sleutel] = {**waarde, **huidig}
        else:
            cfg.setdefault(sleutel, waarde)
    return cfg


def sla_config_op(cfg):
    CONFIG_PAD.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")


def logo_pad(cfg):
    pad = Path(cfg["logo"])
    return pad if pad.is_absolute() else BASE / pad


def briefpapier_pad(cfg):
    """Pad naar het briefpapier-PDF, of None als er geen (bestaand) briefpapier is."""
    naam = (cfg.get("briefpapier") or "").strip()
    if not naam:
        return None
    pad = Path(naam)
    pad = pad if pad.is_absolute() else BASE / pad
    return pad if pad.exists() else None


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
    schrijver = PdfWriter()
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

        pagina.merge_page(PdfReader(buf).pages[0])
        schrijver.add_page(pagina)

    with open(doel, "wb") as f:
        schrijver.write(f)
    return waarschuwingen


# ---------------------------------------------------------------- nieuwe factuur maken

def maak_factuur(doel, cfg, klant, regels, nummer, factuurdatum):
    """
    klant: dict met naam, adres, postcode_plaats
    regels: lijst van (omschrijving, aantal, prijs_per_stuk, btw_percentage)
    """
    b = cfg["bedrijf"]
    vervaldatum = factuurdatum.date() + timedelta(days=cfg["betaaltermijn_dagen"])
    w, h = A4
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)

    # Met briefpapier: logo en kop komen van het briefpapier, dus die tekenen we niet.
    bp = briefpapier_pad(cfg)
    if not bp:
        logo = ImageReader(str(logo_pad(cfg)))
        iw, ih = logo.getSize()
        logo_w = cfg["logo_breedte_mm"] * mm
        logo_h = logo_w * ih / iw
        c.drawImage(logo, cfg["logo_x_mm"] * mm, h - cfg["logo_top_mm"] * mm - logo_h,
                    width=logo_w, height=logo_h, mask="auto")
        c.setFont("Helvetica", 9)
        y = h - 15 * mm
        for regel in [b.get("naam"), b.get("adres"), b.get("postcode_plaats"), b.get("telefoon"), b.get("email")]:
            if regel:
                c.drawRightString(w - 20 * mm, y, regel)
                y -= 4 * mm

    # Klant
    c.setFont("Helvetica", 10)
    y = h - 60 * mm
    for regel in [klant.get("naam", ""), klant.get("adres", ""), klant.get("postcode_plaats", "")]:
        if regel:
            c.drawString(20 * mm, y, regel)
            y -= 5 * mm

    # Titel en factuurgegevens
    c.setFont("Helvetica-Bold", 16)
    c.drawString(20 * mm, h - 95 * mm, "Factuur")
    c.setFont("Helvetica", 10)
    c.drawString(120 * mm, h - 95 * mm, "Factuurnummer:")
    c.drawRightString(w - 20 * mm, h - 95 * mm, nummer)
    c.drawString(120 * mm, h - 101 * mm, "Factuurdatum:")
    c.drawRightString(w - 20 * mm, h - 101 * mm, factuurdatum.strftime("%d-%m-%Y"))
    c.drawString(120 * mm, h - 107 * mm, "Vervaldatum:")
    c.drawRightString(w - 20 * mm, h - 107 * mm, vervaldatum.strftime("%d-%m-%Y"))

    # Tabel
    y = h - 120 * mm
    c.setFont("Helvetica-Bold", 9)
    c.drawString(20 * mm, y, "Omschrijving")
    c.drawRightString(125 * mm, y, "Aantal")
    c.drawRightString(150 * mm, y, "Prijs")
    c.drawRightString(170 * mm, y, "BTW")
    c.drawRightString(w - 20 * mm, y, "Totaal")
    c.line(20 * mm, y - 2 * mm, w - 20 * mm, y - 2 * mm)

    c.setFont("Helvetica", 9)
    totaal_excl = 0.0
    btw_per_tarief = {}
    y -= 8 * mm
    for omschrijving, aantal, prijs, btw_pct in regels:
        regeltotaal = round(aantal * prijs, 2)
        btw_bedrag = round(regeltotaal * btw_pct / 100, 2)
        totaal_excl += regeltotaal
        btw_per_tarief[btw_pct] = btw_per_tarief.get(btw_pct, 0) + btw_bedrag
        c.drawString(20 * mm, y, omschrijving[:70])
        c.drawRightString(125 * mm, y, f"{aantal:g}".replace(".", ","))
        c.drawRightString(150 * mm, y, euro(prijs))
        c.drawRightString(170 * mm, y, f"{btw_pct:g}%".replace(".", ","))
        c.drawRightString(w - 20 * mm, y, euro(regeltotaal))
        y -= 6 * mm

    # Totalen: alleen BTW-tarieven boven 0% worden als BTW-regel getoond
    belast = [(pct, round(btw_per_tarief[pct], 2)) for pct in sorted(btw_per_tarief) if pct]
    totaal_btw = round(sum(bedrag for _, bedrag in belast), 2)

    y -= 4 * mm
    c.line(120 * mm, y + 3 * mm, w - 20 * mm, y + 3 * mm)
    c.drawString(120 * mm, y, "Totaal excl. BTW")
    c.drawRightString(w - 20 * mm, y, euro(totaal_excl))
    for pct, bedrag in belast:
        y -= 6 * mm
        c.drawString(120 * mm, y, f"BTW {pct:g}%".replace(".", ","))
        c.drawRightString(w - 20 * mm, y, euro(bedrag))
    y -= 6 * mm
    c.setFont("Helvetica-Bold", 10)
    c.drawString(120 * mm, y, "Totaal te betalen")
    c.drawRightString(w - 20 * mm, y, euro(round(totaal_excl + totaal_btw, 2)))

    # Voettekst
    c.setFont("Helvetica", 8)
    voet = []
    if not belast:
        voet.append(cfg["btw_vrijstelling_tekst"])
    if b.get("iban"):
        voet.append(f"IBAN: {b['iban']}")
    if b.get("kvk"):
        voet.append(f"KvK: {b['kvk']}")
    if b.get("btw"):
        voet.append(f"BTW-nummer: {b['btw']}")
    voet.append(f"Betaal vóór {vervaldatum.strftime('%d-%m-%Y')} onder vermelding van {nummer}.")
    yv = 30 * mm
    for regel in voet:
        c.drawString(20 * mm, yv, regel)
        yv -= 4 * mm
    c.save()
    buf.seek(0)
    inhoud = PdfReader(buf).pages[0]
    if bp:
        achtergrond = PdfReader(str(bp)).pages[0]
        achtergrond.merge_page(inhoud)
        inhoud = achtergrond
    schrijver = PdfWriter()
    schrijver.add_page(inhoud)
    with open(doel, "wb") as f:
        schrijver.write(f)


# ---------------------------------------------------------------- Intramed-PDF uitlezen en omzetten

BEDRAG = r"-?\d{1,3}(?:\.\d{3})*,\d{2}"
REGEL_PATROON = re.compile(rf"^(?P<omschr>.+?)\s+(?P<aantal>\d+)\s+(?P<stuk>{BEDRAG})\s+(?P<btw>{BEDRAG})\s+(?P<totaal>{BEDRAG})$")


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
    """
    with pdfplumber.open(str(pad)) as pdf:
        rijen = _rijen_op_hoogte(pdf.pages[0])
    waarschuwingen = []

    klant_regels = [" ".join(w["text"] for w in r["woorden"] if w["x0"] < 300)
                    for r in rijen if 140 <= r["top"] <= 200 and r["woorden"][0]["x0"] < 300]
    klant_regels = [k for k in klant_regels if k]
    if len(klant_regels) < 3:
        waarschuwingen.append("klantgegevens niet volledig gevonden, controleer de factuur.")
    klant = {
        "naam": klant_regels[0] if len(klant_regels) > 0 else "",
        "adres": klant_regels[1] if len(klant_regels) > 1 else "",
        "postcode_plaats": klant_regels[2] if len(klant_regels) > 2 else "",
    }

    datum, nummer = None, None
    for r in rijen:
        for w in r["woorden"]:
            if datum is None and w["x0"] > 400 and r["top"] < 200 and re.fullmatch(r"\d{2}-\d{2}-\d{4}", w["text"]):
                datum = datetime.strptime(w["text"], "%d-%m-%Y")
            if nummer is None and w["x0"] > 400 and 200 <= r["top"] < 240 and re.fullmatch(r"\d+", w["text"]):
                nummer = w["text"]
    if datum is None:
        waarschuwingen.append("factuurdatum niet gevonden.")
        datum = datetime.now()
    if nummer is None:
        waarschuwingen.append("factuurnummer niet gevonden.")
        nummer = ""

    start = next((r["top"] for r in rijen if r["tekst"].startswith("Omschrijving")), None)
    eind = next((r["top"] for r in rijen if r["tekst"].startswith("Betaling binnen")), None)
    regels = []
    if start is not None and eind is not None:
        for r in rijen:
            if start < r["top"] < eind:
                m = REGEL_PATROON.match(r["tekst"])
                if m:
                    regels.append((m["omschr"], float(m["aantal"]), _bedrag(m["stuk"]),
                                   _bedrag(m["btw"]), _bedrag(m["totaal"])))
                else:
                    waarschuwingen.append(f"regel niet herkend: '{r['tekst']}'")
    if not regels:
        waarschuwingen.append("geen factuurregels gevonden.")

    def zoek_bedrag(label):
        for r in rijen:
            m = re.search(label + r"\s+(" + BEDRAG + ")", r["tekst"])
            if m:
                return _bedrag(m.group(1))
        return None

    totaal = zoek_bedrag("Totaal bedrag")
    btw = zoek_bedrag("BTW:")
    if totaal is None or btw is None:
        waarschuwingen.append("totaal of btw-bedrag niet gevonden.")
    else:
        if abs(sum(r[4] for r in regels) - totaal) > 0.01:
            waarschuwingen.append("som van de regels klopt niet met het totaalbedrag.")
        for omschr, aantal, stuk, btw_regel, _ in regels:
            if abs(btw_regel - round(stuk * 0.21, 2)) > 0.02:
                waarschuwingen.append(
                    f"btw bij '{omschr}' ({btw_regel:.2f}) is niet 21% van de stuksprijs ({stuk:.2f}). "
                    "Dit is als Intramed het aanlevert overgenomen. Laat de btw controleren.")
                break

    return {"klant": klant, "datum": datum, "nummer": nummer, "regels": regels,
            "totaal": totaal, "btw": btw, "waarschuwingen": waarschuwingen}


def maak_factuur_intramed(doel, cfg, g):
    """Maakt een factuur op het standaardbriefpapier met de bedragen uit de Intramed-factuur."""
    b = cfg["bedrijf"]
    factuurdatum = g["datum"]
    vervaldatum = factuurdatum.date() + timedelta(days=cfg["betaaltermijn_dagen"])
    w, h = A4
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)

    c.setFont("Helvetica", 10)
    y = h - 60 * mm
    for regel in [g["klant"]["naam"], g["klant"]["adres"], g["klant"]["postcode_plaats"]]:
        if regel:
            c.drawString(20 * mm, y, regel)
            y -= 5 * mm

    c.setFont("Helvetica-Bold", 16)
    c.drawString(20 * mm, h - 95 * mm, "Factuur")
    c.setFont("Helvetica", 10)
    for i, (label, waarde) in enumerate([("Factuurnummer:", g["nummer"]),
                                        ("Factuurdatum:", factuurdatum.strftime("%d-%m-%Y")),
                                        ("Vervaldatum:", vervaldatum.strftime("%d-%m-%Y"))]):
        c.drawString(120 * mm, h - (95 + 6 * i) * mm, label)
        c.drawRightString(w - 20 * mm, h - (95 + 6 * i) * mm, waarde)

    y = h - 120 * mm
    c.setFont("Helvetica-Bold", 9)
    c.drawString(20 * mm, y, "Omschrijving")
    c.drawRightString(125 * mm, y, "Aantal")
    c.drawRightString(150 * mm, y, "Stuksprijs")
    c.drawRightString(170 * mm, y, "BTW")
    c.drawRightString(w - 20 * mm, y, "Totaal")
    c.line(20 * mm, y - 2 * mm, w - 20 * mm, y - 2 * mm)

    c.setFont("Helvetica", 9)
    y -= 8 * mm
    for omschr, aantal, stuk, btw_bedrag, totaal in g["regels"]:
        c.drawString(20 * mm, y, omschr[:70])
        c.drawRightString(125 * mm, y, f"{aantal:g}".replace(".", ","))
        c.drawRightString(150 * mm, y, euro(stuk))
        c.drawRightString(170 * mm, y, euro(btw_bedrag))
        c.drawRightString(w - 20 * mm, y, euro(totaal))
        y -= 6 * mm

    y -= 4 * mm
    c.line(120 * mm, y + 3 * mm, w - 20 * mm, y + 3 * mm)
    c.drawString(120 * mm, y, "Waarvan BTW")
    c.drawRightString(w - 20 * mm, y, euro(g["btw"]))
    y -= 6 * mm
    c.setFont("Helvetica-Bold", 10)
    c.drawString(120 * mm, y, "Totaal te betalen")
    c.drawRightString(w - 20 * mm, y, euro(g["totaal"]))

    c.setFont("Helvetica", 8)
    voet = []
    if b.get("iban"):
        voet.append(f"IBAN: {b['iban']}")
    if b.get("kvk"):
        voet.append(f"KvK: {b['kvk']}")
    if b.get("btw"):
        voet.append(f"BTW-nummer: {b['btw']}")
    voet.append(f"Betaal vóór {vervaldatum.strftime('%d-%m-%Y')} onder vermelding van {g['nummer']}.")
    yv = 30 * mm
    for regel in voet:
        c.drawString(20 * mm, yv, regel)
        yv -= 4 * mm
    c.save()
    buf.seek(0)
    inhoud = PdfReader(buf).pages[0]
    bp = briefpapier_pad(cfg)
    if bp:
        achtergrond = PdfReader(str(bp)).pages[0]
        achtergrond.merge_page(inhoud)
        inhoud = achtergrond
    schrijver = PdfWriter()
    schrijver.add_page(inhoud)
    with open(doel, "wb") as f:
        schrijver.write(f)


# ---------------------------------------------------------------- automatische update

GITHUB_RAW = "https://raw.githubusercontent.com/PietFace/factuurmaken/main/"
UPDATE_BESTANDEN = ["factuur_tool.py", "requirements.txt", "start.bat", "LEESMIJ.md",
                    "logo.png", "briefpapier.pdf", "VERSIE.txt"]
VERSIE_PAD = BASE / "VERSIE.txt"


def _versie(tekst):
    return tuple(int(deel) for deel in tekst.strip().split("."))


def zoek_update():
    """Geeft het versienummer van een nieuwere versie op GitHub, of None. Zonder internet: None."""
    import urllib.request
    try:
        with urllib.request.urlopen(GITHUB_RAW + "VERSIE.txt", timeout=4) as r:
            nieuw = r.read().decode("utf-8").strip()
        huidig = VERSIE_PAD.read_text(encoding="utf-8").strip() if VERSIE_PAD.exists() else "0.0.0"
        return nieuw if _versie(nieuw) > _versie(huidig) else None
    except Exception:  # noqa: BLE001  geen internet of onleesbaar versienummer: gewoon doorgaan
        return None


def installeer_update():
    """Downloadt alle bestanden eerst naar .nieuw. Pas als alles binnen is, worden ze vervangen."""
    import urllib.request
    try:
        for naam in UPDATE_BESTANDEN:
            with urllib.request.urlopen(GITHUB_RAW + naam, timeout=30) as r:
                (BASE / (naam + ".nieuw")).write_bytes(r.read())
    except Exception:
        for naam in UPDATE_BESTANDEN:
            (BASE / (naam + ".nieuw")).unlink(missing_ok=True)
        raise
    for naam in UPDATE_BESTANDEN:
        (BASE / (naam + ".nieuw")).replace(BASE / naam)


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
        tekstlabel(kop, "Intramed-facturen voorzien van logo, of eigen facturen maken",
                   10, "normal", "grijs", "mist").pack(pady=(4, 0))

        kaart = tk.Frame(self, bg=KLEUR["wit"], highlightthickness=1, highlightbackground=KLEUR["lijn"])
        kaart.pack(padx=32, pady=24, fill="x")
        knop(kaart, "Intramed-factuur(en) voorzien van logo", self.logo_op_pdf, True).pack(
            padx=24, pady=(24, 10), fill="x")
        knop(kaart, "Intramed-PDF omzetten naar factuur", self.intramed_omzetten, True).pack(
            padx=24, pady=10, fill="x")
        knop(kaart, "Nieuwe factuur maken", self.nieuwe_factuur, True).pack(padx=24, pady=10, fill="x")
        knop(kaart, "Instellingen", self.instellingen, False).pack(padx=24, pady=(10, 24), fill="x")

        tekstlabel(self, "Fysiotherapie Rozengracht24 - Harlingen", 9, "normal", "grijs", "mist").pack(
            side="bottom", pady=14)
        self.after(300, self._update_bij_start)

    def _update_bij_start(self):
        nieuw = zoek_update()
        if not nieuw:
            return
        try:
            installeer_update()
        except Exception:  # noqa: BLE001
            return  # geen update, het huidige programma blijft werken
        messagebox.showinfo("Update",
                            f"Factuurtool is bijgewerkt naar versie {nieuw}.\n"
                            "Sluit het programma en start het opnieuw om de nieuwe versie te gebruiken.")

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
                maak_factuur_intramed(uitvoer / f"Factuur_{g['nummer'] or Path(pad).stem}.pdf", cfg, g)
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

    def instellingen(self):
        laad_config()  # maakt config.json aan als die ontbreekt
        if sys.platform == "win32":
            subprocess.Popen(["notepad", str(CONFIG_PAD)])
        else:
            subprocess.Popen(["xdg-open", str(CONFIG_PAD)])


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

        for j, tekst in enumerate(["Omschrijving", "Aantal", "Prijs (€)", "BTW %"]):
            tekstlabel(inhoud, tekst, 9, "bold", "ink").grid(row=4, column=j, sticky="w", pady=(18, 4), padx=(0, 8))
        self.regels = []
        for i in range(self.AANTAL_REGELS):
            rij = [invoerveld(inhoud, 34), invoerveld(inhoud, 6), invoerveld(inhoud, 10), invoerveld(inhoud, 6)]
            rij[1].insert(0, "1")
            rij[3].insert(0, str(cfg["standaard_btw_pct"]))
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

        regels = []
        for omschr, aantal, prijs, btw in self.regels:
            if not omschr.get().strip():
                continue
            try:
                regels.append((omschr.get().strip(),
                               float(aantal.get().replace(",", ".")),
                               float(prijs.get().replace(",", ".")),
                               float(btw.get().replace(",", "."))))
            except ValueError:
                messagebox.showerror("Fout", f"Controleer aantal, prijs en BTW bij '{omschr.get()}'.", parent=self)
                return
        if not regels:
            messagebox.showerror("Fout", "Vul minstens één regel in.", parent=self)
            return

        nummer = self.nummer.get().strip()
        if not nummer:
            messagebox.showerror("Fout", "Vul een factuurnummer in.", parent=self)
            return
        standaardnaam = f"Factuur_{nummer}.pdf".replace("/", "-")
        doel = filedialog.asksaveasfilename(parent=self, defaultextension=".pdf", initialfile=standaardnaam,
                                            filetypes=[("PDF", "*.pdf")])
        if not doel:
            return
        try:
            maak_factuur(doel, cfg, klant, regels, nummer, factuurdatum)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Fout", f"Factuur kon niet worden gemaakt:\n{e}", parent=self)
            return

        # Teller ophogen als het het automatische nummer was (met verse config)
        auto = f"{cfg['factuurnummer_prefix']}{cfg['volgend_nummer']}"
        if nummer == auto:
            cfg["volgend_nummer"] += 1
            sla_config_op(cfg)
        messagebox.showinfo("Klaar", f"Factuur opgeslagen:\n{doel}", parent=self)
        self.destroy()


if __name__ == "__main__":
    App().mainloop()
