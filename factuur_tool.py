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
    "factuurnummer_prefix": "",
    "volgend_nummer": 1,
    "betaaltermijn_dagen": 14,
    "factuurmap": "",          # map waar eigen facturen worden opgeslagen; leeg = map "facturen" naast het programma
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

BEDRAG = r"-?\d{1,3}(?:\.\d{3})*,\d{2}"
REGEL_PATROON = re.compile(rf"^(?P<omschr>.+?)\s+(?P<aantal>\d+)\s+(?P<stuk>{BEDRAG})\s+(?P<btw>{BEDRAG})\s+(?P<totaal>{BEDRAG})$")


def _getal(tekst):
    """Leest een bedrag of getal met komma of punt. Lege invoer telt als 0."""
    tekst = tekst.strip().replace("€", "").replace(" ", "")
    if not tekst:
        return 0.0
    return float(tekst.replace(".", "").replace(",", ".")) if "," in tekst else float(tekst)


def _btw_bedrag(tekst, basisbedrag):
    """
    Geeft het btw-bedrag. "21%" rekent het uit over basisbedrag (aantal x stuksprijs).
    Een gewoon getal, zoals "5,25", is een vast bedrag in euro.
    """
    from decimal import ROUND_HALF_UP, Decimal
    tekst = tekst.strip()
    if tekst.endswith("%"):
        ruw = Decimal(str(basisbedrag)) * Decimal(str(_getal(tekst[:-1]))) / Decimal(100)
    else:
        ruw = Decimal(str(_getal(tekst)))
    return float(ruw.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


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

    return {"klant": klant, "datum": datum, "nummer": nummer, "regels": regels,
            "totaal": totaal, "btw": btw, "waarschuwingen": waarschuwingen}


def maak_factuur(doel, cfg, g):
    """
    Maakt een factuur op het standaardbriefpapier. g bevat klant, datum, nummer, regels
    (omschrijving, aantal, stuksprijs, btw-bedrag, totaal) en de totalen. Bedragen worden letterlijk overgenomen.
    """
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

    c.setFont("Helvetica", 10)
    voet = []
    if b.get("iban"):
        voet.append(f"IBAN: {b['iban']}")
    if b.get("kvk"):
        voet.append(f"KvK: {b['kvk']}")
    if b.get("btw"):
        voet.append(f"BTW-nummer: {b['btw']}")
    voet.append(f"Betaal vóór {vervaldatum.strftime('%d-%m-%Y')} onder vermelding van {g['nummer']}.")
    yv = 46 * mm  # boven de scheidingslijn van het briefpapier (op 21 mm)
    for regel in voet:
        c.drawString(20 * mm, yv, regel)
        yv -= 6 * mm
    c.save()
    buf.seek(0)
    inhoud = PdfReader(buf).pages[0]
    bp = briefpapier_pad(cfg)
    if bp:
        schrijver = PdfWriter(clone_from=str(bp))
        schrijver.pages[0].merge_page(inhoud)
    else:
        schrijver = PdfWriter()
        schrijver.add_page(inhoud)
    with open(doel, "wb") as f:
        schrijver.write(f)


# ---------------------------------------------------------------- register van eigen facturen

FACTUREN_PAD = BASE / "facturen.json"


def laad_facturen():
    if not FACTUREN_PAD.exists():
        return []
    return json.loads(FACTUREN_PAD.read_text(encoding="utf-8"))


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
    FACTUREN_PAD.write_text(json.dumps(lijst, indent=2, ensure_ascii=False), encoding="utf-8")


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


def installeer_update(zip_url, sha_url):
    """
    Downloadt de release-zip, controleert de SHA-256 en zet pas daarna de bestanden neer.
    Klopt de controlesom niet, dan wordt er niets vervangen.
    """
    import hashlib
    import shutil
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
        tekstlabel(kop, "Intramed-facturen voorzien van logo, of eigen facturen maken",
                   10, "normal", "grijs", "mist").pack(pady=(4, 0))

        kaart = tk.Frame(self, bg=KLEUR["wit"], highlightthickness=1, highlightbackground=KLEUR["lijn"])
        kaart.pack(padx=32, pady=24, fill="x")
        knop(kaart, "Intramed-factuur(en) voorzien van logo", self.logo_op_pdf, True).pack(
            padx=24, pady=(24, 10), fill="x")
        knop(kaart, "Intramed-PDF omzetten naar factuur", self.intramed_omzetten, True).pack(
            padx=24, pady=10, fill="x")
        knop(kaart, "Nieuwe factuur maken", self.nieuwe_factuur, True).pack(padx=24, pady=10, fill="x")
        knop(kaart, "Facturen en betalingen", self.facturen_tonen, False).pack(padx=24, pady=10, fill="x")
        knop(kaart, "Instellingen", self.instellingen, False).pack(padx=24, pady=(10, 24), fill="x")

        tekstlabel(self, "Fysiotherapie Rozengracht24 - Harlingen", 9, "normal", "grijs", "mist").pack(
            side="bottom", pady=14)
        self.after(300, self._update_bij_start)

    def _update_bij_start(self):
        maak_snelkoppeling()
        gevonden = zoek_update()
        if not gevonden:
            return
        nieuw, zip_url, sha_url = gevonden
        try:
            installeer_update(zip_url, sha_url)
        except Exception:  # noqa: BLE001
            return  # het huidige programma blijft werken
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
                maak_factuur(uitvoer / f"Factuur_{g['nummer'] or Path(pad).stem}.pdf", cfg, g)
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
        rij = 0
        tekstlabel(inhoud, "Bedrijfsgegevens", 11, "bold", "ink").grid(row=rij, column=0, columnspan=2, sticky="w", pady=(0, 6))
        rij += 1
        for label, sleutel in self.BEDRIJF_VELDEN:
            tekstlabel(inhoud, label).grid(row=rij, column=0, sticky="w", pady=3, padx=(0, 12))
            e = invoerveld(inhoud, 44)
            e.insert(0, str(cfg["bedrijf"].get(sleutel, "")))
            e.grid(row=rij, column=1, sticky="w", pady=3)
            self.velden[("bedrijf", sleutel)] = e
            rij += 1

        tekstlabel(inhoud, "Facturen en logo", 11, "bold", "ink").grid(row=rij, column=0, columnspan=2, sticky="w", pady=(18, 6))
        rij += 1
        for label, sleutel in self.OVERIGE_VELDEN:
            tekstlabel(inhoud, label).grid(row=rij, column=0, sticky="w", pady=3, padx=(0, 12))
            e = invoerveld(inhoud, 44)
            e.insert(0, str(cfg.get(sleutel, "")))
            e.grid(row=rij, column=1, sticky="w", pady=3)
            self.velden[("", sleutel)] = e
            rij += 1

        tekstlabel(inhoud, "Map voor opgeslagen facturen").grid(row=rij, column=0, sticky="w", pady=3, padx=(0, 12))
        mapframe = tk.Frame(inhoud, bg=KLEUR["wit"])
        mapframe.grid(row=rij, column=1, sticky="w", pady=3)
        e = invoerveld(mapframe, 36)
        e.insert(0, str(cfg.get("factuurmap", "")))
        e.pack(side="left")
        self.velden[("", "factuurmap")] = e
        knop(mapframe, "Kies map...", self.kies_map, False).pack(side="left", padx=(8, 0))
        rij += 1
        tekstlabel(inhoud, "Per jaar komt er een eigen map in. Leeg laten = map 'facturen' naast het programma", 9, "normal", "grijs").grid(
            row=rij, column=1, sticky="w", pady=(0, 3))
        rij += 1

        knop(inhoud, "Opslaan", self.opslaan, True).grid(row=rij, column=0, columnspan=2, sticky="we", pady=(22, 0))

    def kies_map(self):
        gekozen = filedialog.askdirectory(parent=self, title="Kies de map voor opgeslagen facturen")
        if gekozen:
            e = self.velden[("", "factuurmap")]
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

        regels = []
        for omschr, aantal, stuk, btw_bedrag in self.regels:
            if not omschr.get().strip():
                continue
            try:
                a_, s_ = _getal(aantal.get()), _getal(stuk.get())
                b_ = _btw_bedrag(btw_bedrag.get(), round(a_ * s_, 2))
            except ValueError:
                messagebox.showerror("Fout", f"Controleer aantal, stuksprijs en btw bij '{omschr.get()}'.", parent=self)
                return
            regels.append((omschr.get().strip(), a_, s_, b_, round(a_ * s_ + b_, 2)))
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


if __name__ == "__main__":
    App().mainloop()
