#!/usr/bin/env python3
"""Daily tracker for Pakistani fixed broadband offers and subscriber counts.

    python scraper.py                 full run, updates site/data.json and data/tracker.db
    python scraper.py --only optix    one operator
    python scraper.py --dry-run       fetch and report, write nothing

How it stays honest
  * Every operator has a list of sources, tried in order. If all fail, the last known
    offers stay on the dashboard with their old date and the operator is marked as failed.
  * A price change is logged only when the SAME source shows a new value. The first time a
    source is read it only sets a baseline, so switching sources never looks like a price cut.
  * Moves above MAX_JUMP are held for review and are not applied.
  * robots.txt is respected, and a "verify you are human" page counts as a failure.
"""
from __future__ import annotations

import argparse, csv, hashlib, io, json, os, re, sqlite3, sys, time, traceback
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent
DATA, DB, SCHEMA, MANUAL = ROOT / "site/data.json", ROOT / "data/tracker.db", ROOT / "schema.sql", ROOT / "manual"
PKT = timezone(timedelta(hours=5))
UA = "pk-broadband-tracker/1.0 (daily price monitor)"
MAX_JUMP = 0.60          # hold any price move larger than this
MAX_BASELINE_GAP = 0.30  # on a source's first read, hold a price this far from the one already on file
MISSES_TO_RETIRE = 3     # runs a package must be absent before it is marked withdrawn
CHALLENGE = re.compile(r"verify you are human|checking your browser|request is being verified|scheduled maintenance", re.I)


class SourceError(Exception):
    """A source could not be read or held no usable offers."""


@dataclass
class Offer:
    name: str
    technology: str
    speed: float
    price: int
    tax_included: bool
    variant: str = ""                 # tells apart two offers at one speed, e.g. "tv"
    cap: Optional[str] = None
    promo: Optional[str] = None
    vas: Optional[str] = None
    install: Optional[int] = None

    def package_id(self, operator: str) -> str:
        parts = [operator, self.technology.lower(), f"{self.speed:g}"] + ([self.variant] if self.variant else [])
        return "-".join(parts)


@dataclass
class Source:
    name: str
    url: str
    parse: Callable[[str], list[Offer]]
    kind: str = "html"                # html | rendered | pdf
    official: bool = True
    min_offers: int = 3               # fewer than this means the layout changed
    partial: bool = False             # shows only some offers, so the next source is read as well


# --------------------------------------------------------------------------- fetching

_robots: dict[str, Optional[RobotFileParser]] = {}


def allowed(url: str) -> bool:
    host = "{0.scheme}://{0.netloc}".format(urlparse(url))
    if host not in _robots:
        rp = RobotFileParser()
        try:
            r = requests.get(host + "/robots.txt", headers={"User-Agent": UA}, timeout=15)
            rp.parse(r.text.splitlines() if r.ok else [])
            _robots[host] = rp
        except requests.RequestException:
            _robots[host] = None      # site unreachable; the page fetch will report it
    rp = _robots[host]
    return rp is None or rp.can_fetch(UA, url)


def http_get(url: str, tries: int = 3) -> requests.Response:
    last: Exception = SourceError("no attempt made")
    for i in range(tries):
        try:
            r = requests.get(url, headers={"User-Agent": UA, "Accept-Language": "en"}, timeout=30)
            if r.status_code < 500 and r.status_code != 429:
                r.raise_for_status()
                return r
            last = SourceError(f"HTTP {r.status_code}")
        except requests.HTTPError as e:
            raise SourceError(f"HTTP {e.response.status_code}") from e
        except requests.RequestException as e:
            last = SourceError(type(e).__name__)
        time.sleep(2 * 2 ** i)
    raise last


def render(url: str) -> str:
    """HTML after JavaScript has run."""
    from playwright.sync_api import Error as PWError, sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(user_agent=UA)
            page.goto(url, wait_until="domcontentloaded", timeout=45_000)
            page.wait_for_timeout(8_000)
            html = page.content()
            browser.close()
            return html
    except PWError as e:
        raise SourceError("browser: " + str(e).splitlines()[0][:120]) from e


def html_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for t in soup(["script", "style", "noscript"]):
        t.decompose()
    return soup.get_text("\n", strip=True)


def fetch(src: Source) -> str:
    if not allowed(src.url):
        raise SourceError("robots.txt does not allow this page")
    if src.kind == "pdf":
        from pypdf import PdfReader
        body = http_get(src.url).content
        return "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(body)).pages)
    text = html_text(render(src.url) if src.kind == "rendered" else http_get(src.url).text)
    if len(text) < 3000 and CHALLENGE.search(text):
        raise SourceError("site returned a maintenance or verification page")
    return text


# --------------------------------------------------------------------------- normalising

def money(s: str) -> int:
    return int(float(s.replace(",", "")))


PRICE = r"(?:Rs|PKR)\s*\.?\s*([\d,]{3,})"
SPEED = r"(\d+(?:\.\d+)?)\s*Mbps"


# --------------------------------------------------------------------------- parsers, one per layout

def parse_transworld(text: str) -> list[Offer]:
    """Cards read: 50 / Mbps / Rs 3,099 / +Tax / 100 Mbps Speed / Pay for 50Mbps & enjoy / cap / Order Now"""
    out: dict[tuple, Offer] = {}
    for card in re.split(r"Order Now", text, flags=re.I):
        flat = " ".join(card.split())
        m = re.search(rf"{SPEED}\s+{PRICE}\s*\+\s*Tax(.*)$", flat, re.I)
        if not m:
            continue
        speed, price, rest = float(m[1]), money(m[2]), m[3]
        screens = re.search(r"(\d)\s*Screens", rest, re.I)
        bundle = bool(re.search(r"Live TV", rest, re.I)) or (screens and speed < 300)
        # The first card at each speed is the plain internet price; later duplicates repeat it.
        variant = f"tv{screens[1]}" if bundle and screens else ""
        boost = re.match(r"\s*(\d+)\s*(?:Mbps)?\s*(?:Speed)?\s*Pay", rest, re.I)
        cap = re.search(r"volume up to\s*(\d+)\s*GB", rest, re.I)
        promo = None
        if boost and cap:
            promo = f"Runs at {boost[1]} Mbps for the first {cap[1]} GB"
        elif boost:
            promo = f"{boost[1]} Mbps when paying 3 months in advance"
        elif re.search(r"Free My TruTV", rest, re.I):
            promo = "Free My TruTV app for a year"
        out.setdefault((speed, variant), Offer(
            f"Transworld {speed:g} Mbps" + (f" + My TruTV ({screens[1]} screens)" if variant else ""),
            "FTTH", speed, price, False, variant, "Unlimited", promo,
            f"My TruTV app, {screens[1]} screens" if variant else None))
    return list(out.values())


def parse_optix(text: str) -> list[Offer]:
    """Cards read: name / PKR 3,199 / Speed: 30Mbps / Monthly: PKR 3,199 / Activation Charges: 4,999"""
    flat, out = " ".join(text.split()), {}
    pat = rf"{PRICE}\s+Speed:\s*(?:Up to\s*)?{SPEED}\s+Monthly:\s*{PRICE}(?:\s+Activation Charges:\s*([\d,]+))?"
    for head, speed, monthly, act in re.findall(pat, flat, re.I):
        if money(head) != money(monthly):
            continue                  # the page contradicts itself (seen Dec 2026), so skip the card
        s = float(speed)
        out[s] = Offer(f"Optix {s:g} Mbps", "FTTH", s, money(monthly), True, "", "Fair-use policy", None,
                       "IPTV box", money(act) if act else None)
    return list(out.values())


def parse_stormfiber_pdf(text: str) -> list[Offer]:
    """City price list, Single Play block: 'Hurricane 115 Mbps 6,899 1,345 1,129 9,373 ...' (base price first)"""
    m = re.search(r"Single Play(.*?)(?:Double Play|Triple Play Promos|$)", text, re.S | re.I)
    flat, out = " ".join((m[1] if m else "").split()), {}
    for name, speed, price in re.findall(rf"([A-Z][A-Za-z ]+?)\s*[\(\-,]?\s*{SPEED}\)?\s+(?:Rs\.?\s*)?([\d,]{{4,}})", flat):
        s = float(speed)
        out.setdefault(s, Offer(f"StormFiber {name.strip()}", "FTTH", s, money(price), False, "", "Unlimited"))
    return list(out.values())


def parse_listing(brand: str, operator_words: str, tax_included: bool, cap: str) -> Callable[[str], list[Offer]]:
    """ProPakistani package tables: '<Brand> 40 Mbps Package Unlimited 30 Days Rs.4999'"""
    def parse(text: str) -> list[Offer]:
        flat, out = " ".join(text.replace("|", " ").split()), {}
        pat = rf"((?:{operator_words})[^|]{{0,70}}?{SPEED}[^|]{{0,40}}?)\s+(Unlimited|[\d.]+\s*TB)\s+(\d+)\s*Days\s+{PRICE}"
        for name, speed, data, days, price in re.findall(pat, flat, re.I):
            if days != "30" or re.search(r"discontinued|advance|offer|double|triple|voice|add-on", name, re.I):
                continue
            s = float(speed)
            out.setdefault(s, Offer(f"{brand} {s:g} Mbps", "FTTH", s, money(price), tax_included, "",
                                    data if "TB" in data.upper() else cap))
        return list(out.values())
    return parse


def parse_generic(brand: str, technology: str, tax_included: bool) -> Callable[[str], list[Offer]]:
    """For simple pages: each speed followed by the first price near it."""
    def parse(text: str) -> list[Offer]:
        flat, out = " ".join(text.split()), {}
        for speed, price in re.findall(rf"{SPEED}(?:(?!Mbps).){{0,120}}?{PRICE}", flat, re.I):
            s = float(speed)
            if 500 <= money(price) <= 100_000:
                out.setdefault(s, Offer(f"{brand} {s:g} Mbps", technology, s, money(price), tax_included))
        return list(out.values())
    return parse


# --------------------------------------------------------------------------- operators

PP = "https://propakistani.pk/packages/"


def parse_ptcl_terms(text: str) -> list[Offer]:
    """The package cards are images. Only the terms give prices as text: '40 Mbps at Rs.4,999/month inclusive of tax'"""
    flat = " ".join(text.split())
    return list({s: Offer(f"Flash Fiber {float(s):g} Mbps", "FTTH", float(s), money(p), True, "", "Fair-use policy")
                 for s, p in re.findall(rf"{SPEED}[^.]{{0,60}}?Rs\.?\s*([\d,]{{4,}})\s*/\s*month", flat, re.I)}.values())


def sources_ptcl() -> list[Source]:
    return [Source("PTCL Flash Fiber site", "https://ptclflashfiber.com/", parse_ptcl_terms, "rendered", min_offers=1, partial=True),
            Source("ProPakistani listing", PP + "ptcl-flash-fiber-packages/",
                   parse_listing("Flash Fiber", "PTCL Flash Fiber", True, "Fair-use policy"), official=False)]


def sources_nayatel() -> list[Source]:
    return [Source("Nayatel site", "https://nayatel.com/city-selection-internet", parse_generic("Nayatel", "FTTH", False), "rendered"),
            Source("ProPakistani listing", PP + "internet-packages/nayatel-packages/",
                   parse_listing("Nayatel", "Nayatel Home Unlimited", False, "Unlimited"), official=False)]


# StormFiber publishes city price lists as PDFs whose address changes with each issue. The newest Karachi list
# we could find dates from August 2025, so it is off. Paste the address of a current list here to use it first.
STORMFIBER_PDF = ""


def sources_stormfiber() -> list[Source]:
    pdf = [Source("StormFiber price list", STORMFIBER_PDF, parse_stormfiber_pdf, "pdf")] if STORMFIBER_PDF else []
    return pdf + [Source("ProPakistani listing", PP + "internet-packages/stormfiber-packages/",
                   parse_listing("StormFiber", "StormFiber", False, "Unlimited"), official=False)]


def sources_transworld() -> list[Source]:
    return [Source("Transworld Home site", "https://transworld-home.com/internet/", parse_transworld, "rendered", min_offers=5)]


def sources_optix() -> list[Source]:
    return [Source("Optix site", "https://www.optix.pk/best-internet-packages/", parse_optix, "rendered")]


def sources_connect() -> list[Source]:
    return [Source("Connect site", "https://www.connect.net.pk/en/service-residential", parse_generic("Connect", "FTTH", False), "rendered")]


OPERATORS: dict[str, Callable[[], list[Source]]] = {
    "ptcl": sources_ptcl, "nayatel": sources_nayatel, "stormfiber": sources_stormfiber,
    "transworld": sources_transworld, "optix": sources_optix, "connect": sources_connect,
}
# WorldCall, Wateen and Wancom publish no stable price page we could confirm: use manual/prices.csv.
# Cybernet's enterprise circuits are priced by quote.


# --------------------------------------------------------------------------- PTA telecom indicators

PTA_URL = "https://www.pta.gov.pk/category/telecom-indicators/164"
PTA_NAMES = {"ptcl": r"PTCL|Pakistan Telecommunication", "stormfiber": r"Cyber\s*(?:Internet|net)", "nayatel": r"Nayatel",
             "connect": r"Connect Comm", "transworld": r"Trans\s?world", "wancom": r"Wancom", "optix": r"Optix",
             "wateen": r"Wateen", "worldcall": r"World\s?call"}
MONTHS = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}


def parse_pta(html: str) -> tuple[Optional[str], dict[str, int]]:
    """Operator-wise FTTH chart. Handles {name:'X', y:123} points and parallel categories/data arrays."""
    at = re.search(r"FTTH Subscribers\W+Operator\s*wise", html, re.I)
    if not at:
        raise SourceError("operator-wise FTTH chart not found")
    block = html[max(0, at.start() - 1500): at.start() + 8000]
    pairs = re.findall(r"name['\"]?\s*:\s*['\"]([^'\"]+)['\"]\s*,\s*['\"]?y['\"]?\s*:\s*([\d,.]+)", block)
    if not pairs:
        cats = re.search(r"(?:categories|labels)['\"]?\s*:\s*\[([^\]]+)\]", block)
        vals = re.search(r"data['\"]?\s*:\s*\[([\d,.\s'\"]+)\]", block)
        if cats and vals:
            names = re.findall(r"['\"]([^'\"]+)['\"]", cats[1])
            nums = re.findall(r"\d+(?:\.\d+)?", vals[1])
            pairs = list(zip(names, nums)) if len(names) == len(nums) else []
    found = {}
    for op, pat in PTA_NAMES.items():
        for name, value in pairs:
            if re.search(pat, name, re.I):
                found[op] = int(float(value.replace(",", "")))
                break
    if len(found) < 3:
        raise SourceError("chart found but its numbers could not be read")
    when = re.search(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*[\s,'\-]*(20\d\d)", block, re.I)
    return (f"{when[2]}-{MONTHS[when[1].lower()]:02d}" if when else None), found


# --------------------------------------------------------------------------- state

def now() -> datetime:
    return datetime.now(PKT).replace(microsecond=0)


def open_db(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.executescript(SCHEMA.read_text())
    return db


@dataclass
class Run:
    state: dict
    db: sqlite3.Connection
    stamp: str
    found: list[dict] = field(default_factory=list)

    def log(self, op: str, pkg: Optional[str], kind: str, title: str, old, new, url: str, status: str = "applied"):
        key = hashlib.sha1(f"{self.stamp[:10]}|{op}|{pkg}|{kind}|{new}".encode()).hexdigest()[:12]
        if any(c["id"] == key or (status == "review" and c["status"] == "review" and c["package_id"] == pkg and c["new_value"] == new)
               for c in self.state["changes"]):
            return                                            # already reported
        c = dict(id=key, date=self.stamp[:10], operator_id=op, package_id=pkg, type=kind, title=title,
                 old_value=old, new_value=new, origin="tracker", status=status, source_url=url)
        self.state["changes"].insert(0, c)
        self.found.append(c)


def upsert_package(run: Run, op: str, src: Source, o: Offer, pid: str) -> dict:
    p = next((x for x in run.state["packages"] if x["id"] == pid), None)
    if p is None:
        p = dict(id=pid, operator_id=op, name=o.name, technology=o.technology, download_mbps=o.speed, upload_mbps=None,
                 price_pkr=o.price, tax_included=o.tax_included, install_pkr=o.install, install_note=None, vas=o.vas,
                 data_cap=o.cap, promo=o.promo, active=True)
        run.state["packages"].append(p)
    p.update(confidence="Confirmed" if src.official else "Estimated", source_name=src.name, source_url=src.url,
             source_date=run.stamp[:10], last_updated=run.stamp)
    return p


def apply_offers(run: Run, op: str, src: Source, offers: list[Offer]) -> None:
    db, seen = run.db, set()
    known_before = db.execute("SELECT COUNT(*) FROM observations WHERE source=?", (src.url,)).fetchone()[0] > 0
    for o in offers:
        pid = o.package_id(op)
        seen.add(pid)
        prev = db.execute("SELECT price_pkr, promo FROM observations WHERE source=? AND package_id=?", (src.url, pid)).fetchone()
        cur = next((x for x in run.state["packages"] if x["id"] == pid), None)
        held = False
        if prev is None:
            if known_before:
                # Same source, new speed tier. If a tier vanished at the same price, call it a speed change.
                run.log(op, pid, "new_offer", f"{o.name}: new offer", None, o.price, src.url)
                upsert_package(run, op, src, o, pid)
            elif cur is None:
                upsert_package(run, op, src, o, pid)          # first read of this source: baseline only
            elif src.official and abs(o.price - cur["price_pkr"]) / cur["price_pkr"] > MAX_BASELINE_GAP:
                held = True
                run.log(op, pid, "price_check", f"{o.name}: site shows a very different price, please check",
                        cur["price_pkr"], o.price, src.url, "review")
            elif src.official:
                upsert_package(run, op, src, o, pid).update(price_pkr=o.price, tax_included=o.tax_included,
                                                            promo=o.promo or cur.get("promo"))
        else:
            old, old_promo = prev
            if o.price != old and cur and o.price == cur["price_pkr"]:
                pass                                          # a slow source catching up with a price already on file
            elif o.price != old:
                move = (o.price - old) / old
                kind = "price_drop" if move < 0 else "price_rise"
                title = f"{o.name}: price {'down' if move < 0 else 'up'} {abs(move):.1%}"
                held = abs(move) > MAX_JUMP
                run.log(op, pid, kind, title, old, o.price, src.url, "review" if held else "applied")
                if not held:
                    upsert_package(run, op, src, o, pid).update(price_pkr=o.price, tax_included=o.tax_included, active=True)
            elif cur and (src.official or cur["source_name"] == src.name):
                upsert_package(run, op, src, o, pid)["active"] = True
            if o.promo and o.promo != old_promo:
                run.log(op, pid, "promo", f"{o.name}: new promotion", old_promo, o.promo, src.url)
                if cur:
                    cur["promo"] = o.promo
        if not held:                                          # a held value stays "new" until it is confirmed
            db.execute("INSERT INTO observations VALUES (?,?,?,?,?,0,?) ON CONFLICT(source,package_id) DO UPDATE SET "
                       "price_pkr=excluded.price_pkr, download_mbps=excluded.download_mbps, promo=excluded.promo, misses=0, seen_at=excluded.seen_at",
                       (src.url, pid, o.price, o.speed, o.promo, run.stamp))
    for pid, misses in db.execute("SELECT package_id, misses FROM observations WHERE source=?", (src.url,)).fetchall():
        if pid in seen:
            continue
        db.execute("UPDATE observations SET misses=misses+1 WHERE source=? AND package_id=?", (src.url, pid))
        p = next((x for x in run.state["packages"] if x["id"] == pid), None)
        if p and p.get("active") and misses + 1 >= MISSES_TO_RETIRE:
            p["active"] = False
            run.log(op, pid, "withdrawn", f"{p['name']}: no longer listed", p["price_pkr"], None, src.url)
    detect_speed_upgrades(run, op)


def detect_speed_upgrades(run: Run, op: str) -> None:
    """An old tier withdrawn and a faster one added at the same price is one event: a speed upgrade."""
    gone = [c for c in run.found if c["operator_id"] == op and c["type"] == "withdrawn"]
    for g in gone:
        old = next(p for p in run.state["packages"] if p["id"] == g["package_id"])
        for p in run.state["packages"]:
            if (p["operator_id"], p["technology"], p["price_pkr"], p["active"]) == (op, old["technology"], old["price_pkr"], True) \
                    and p["download_mbps"] > old["download_mbps"]:
                g.update(type="speed_upgrade", title=f"{old['name']}: now {p['download_mbps']:g} Mbps at the same price",
                         old_value=old["download_mbps"], new_value=p["download_mbps"])
                break


def scrape_operator(run: Run, op: str) -> dict:
    good, problems, official = [], [], False
    for src in OPERATORS[op]():
        try:
            offers = src.parse(fetch(src))
            if len(offers) < src.min_offers:
                raise SourceError(f"only {len(offers)} offers readable, layout may have changed")
            apply_offers(run, op, src, offers)
            good.append(f"{src.name}: {len(offers)} offers")
            official = official or (src.official and not src.partial)
            if not src.partial:
                break
        except SourceError as e:
            problems.append(f"{src.name}: {e}")
        except Exception as e:                                # one broken parser must not stop the others
            traceback.print_exc()
            problems.append(f"{src.name}: {type(e).__name__}")
    status = "ok" if official else "fallback" if good else "failed"
    return dict(status=status, checked_at=run.stamp, source=good[-1].split(":")[0] if good else None, message="; ".join(good + problems))


# --------------------------------------------------------------------------- subscribers

def put_subscribers(run: Run, op: str, tech: str, product: str, period: str, value: int, name: str, url: str, conf="Confirmed"):
    rows = run.state["subscribers"]
    row = next((r for r in rows if (r["operator_id"], r["technology"], r["period"]) == (op, tech, period)), None)
    new = dict(operator_id=op, product=product, technology=tech, period=period, value=value, confidence=conf,
               source_name=name, source_url=url, note=None, last_updated=run.stamp)
    if row is None:
        rows.append(new)
    elif row["value"] != value:
        row.update(new)


def scrape_pta(run: Run) -> dict:
    try:
        if not allowed(PTA_URL):
            raise SourceError("robots.txt does not allow this page")
        period, found = parse_pta(http_get(PTA_URL).text)
        if not period:
            raise SourceError("numbers found but no month next to them")
        for op, v in found.items():
            product = next((r["product"] for r in run.state["subscribers"] if r["operator_id"] == op and r["technology"] == "FTTH"), "FTTH")
            put_subscribers(run, op, "FTTH", product, period, v, "PTA telecom indicators", PTA_URL)
        return dict(status="ok", checked_at=run.stamp, message=f"{len(found)} operators for {period}")
    except SourceError as e:
        return dict(status="failed", checked_at=run.stamp, message=str(e))


def apply_manual(run: Run) -> None:
    """manual/*.csv lets you enter what no scraper can read. Rows stay in the files and are safe to re-apply."""
    f = MANUAL / "subscribers.csv"
    if f.exists():
        for r in csv.DictReader(f.open(encoding="utf-8-sig")):
            put_subscribers(run, r["operator_id"].strip(), r["technology"].strip(), r["product"].strip(), r["period"].strip(),
                            int(r["value"].replace(",", "")), r["source_name"], r["source_url"], r["confidence"].strip() or "Confirmed")
    f = MANUAL / "prices.csv"
    if f.exists():
        for r in csv.DictReader(f.open(encoding="utf-8-sig")):
            p = next((x for x in run.state["packages"] if x["id"] == r["package_id"].strip()), None)
            if not p:
                print(f"manual/prices.csv: unknown package_id {r['package_id']}", file=sys.stderr)
                continue
            new = int(r["price_pkr"].replace(",", ""))
            # The date decides: a manual row never overrides something the scraper read later.
            if r["date"].strip() >= (p.get("source_date") or "") and new != p["price_pkr"]:
                move = new - p["price_pkr"]
                run.log(p["operator_id"], p["id"], "price_drop" if move < 0 else "price_rise",
                        f"{p['name']}: price {'down' if move < 0 else 'up'} {abs(move) / p['price_pkr']:.1%}", p["price_pkr"], new, r.get("source_url") or "")
                p.update(price_pkr=new, confidence="Confirmed", source_name="Entered by hand", source_url=r.get("source_url"),
                         source_date=r["date"].strip(), last_updated=run.stamp)


# --------------------------------------------------------------------------- saving

def save_db(run: Run, detail: dict) -> None:
    db, s = run.db, run.state
    def fill(table, rows):
        cols = [c[1] for c in db.execute(f"PRAGMA table_info({table})")]
        db.executemany(f"INSERT OR REPLACE INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                       [[json.dumps(r.get(c)) if isinstance(r.get(c), (list, dict)) else r.get(c) for c in cols] for r in rows])
    fill("operators", s["operators"]); fill("subscribers", s["subscribers"]); fill("packages", s["packages"]); fill("changes", s["changes"])
    for p in s["packages"]:                                   # history grows only when something moved
        last = db.execute("SELECT price_pkr, download_mbps FROM price_history WHERE package_id=? ORDER BY observed_at DESC LIMIT 1", (p["id"],)).fetchone()
        if last != (p["price_pkr"], p["download_mbps"]):
            db.execute("INSERT OR REPLACE INTO price_history VALUES (?,?,?,?)", (p["id"], run.stamp, p["price_pkr"], p["download_mbps"]))
    ok = sum(d["status"] in ("ok", "fallback") for d in detail.values())
    db.execute("INSERT OR REPLACE INTO runs VALUES (?,?,?,?,?)", (run.stamp, ok, len(detail), len(run.found), json.dumps(detail)))
    db.commit()


def write_json(path: Path, state: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")
    json.loads(tmp.read_text(encoding="utf-8"))               # never publish a broken file
    tmp.replace(path)


def report(run: Run, detail: dict) -> str:
    lines = [f"## Broadband tracker, {run.stamp}", "", "| Source | Status | Detail |", "|---|---|---|"]
    lines += [f"| {k} | {v['status']} | {v['message']} |" for k, v in detail.items()]
    lines += ["", f"**{len(run.found)} changes**"] + [f"- {c['title']} ({c['old_value']} to {c['new_value']}) [{c['status']}]" for c in run.found]
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", choices=sorted(OPERATORS)); ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    run = Run(json.loads(DATA.read_text(encoding="utf-8")), open_db(DB), now().isoformat())
    detail = {}
    for op in [a.only] if a.only else OPERATORS:
        detail[op] = scrape_operator(run, op)
        next(o for o in run.state["operators"] if o["id"] == op)["scrape"] = detail[op]
    if not a.only:
        detail["pta"] = scrape_pta(run)
        run.state["pta"] = detail["pta"]
    apply_manual(run)
    run.state.update(last_run=run.stamp, tracking_since=run.state.get("tracking_since") or run.stamp)
    if any(d["status"] in ("ok", "fallback") for d in detail.values()) or run.found:
        run.state["last_updated"] = run.stamp                 # a run where everything failed does not look fresh
    text = report(run, detail)
    print(text)
    if a.dry_run:
        run.db.rollback()
        return 0
    save_db(run, detail)
    write_json(DATA, run.state)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(text + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
