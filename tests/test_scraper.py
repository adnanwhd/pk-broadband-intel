"""Run with: python -m pytest -q      Text samples follow the pages as seen in December 2026."""
import copy, json, sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import scraper as s
BASE = Path(__file__).parent / "fixtures/baseline.json"   # frozen copy, so live price changes never break the tests

TW = """Internet Offers\n50\nMbps\nRs 3,099\n+Tax\n100\nMbps Speed\nPay for 50Mbps & enjoy\nOn volume up to 250 GB\nOrder Now
100\nMbps\nRs 4,599\n+Tax\n150\nMbps Speed\nPay 3 months in Advance & Enjoy\nUnlimited Downloads\nOrder Now
150\nMbps\nRs 6,249\n+Tax\n200\nPay 3 months in Advance & Enjoy\nUnlimited Downloads\nOrder Now
500\nMbps\nRs 36,550\n+Tax\nFree My TruTV App for a year\n2 Screens\nOrder Now
50\nMbps\nRs 3,099\n+Tax\n100\nMbps Speed\nPay for 50Mbps & enjoy\nOn volume up to 250 GB\nOrder Now
50\nMbps\nRs 3,548\n+Tax\n100\nMbps speed\nPay for 50Mbps & enjoy\nOn volume up to 250GB\n2 Screens\nOrder Now
100\nMbps\nRs 5,048\n+Tax\n150\nMbps Speed\nPay 3 months in Advance & Enjoy\nLive TV + VOD\n2 Screens\nOrder Now"""


def test_transworld():
    got = {o.package_id("transworld"): o for o in s.parse_transworld(TW)}
    assert got["transworld-ftth-50"].price == 3099 and got["transworld-ftth-50"].promo == "Runs at 100 Mbps for the first 250 GB"
    assert got["transworld-ftth-150"].promo.startswith("200 Mbps") and got["transworld-ftth-500"].price == 36550
    assert got["transworld-ftth-50-tv2"].price == 3548 and got["transworld-ftth-100-tv2"].price == 5048 and len(got) == 6


def test_optix_skips_card_that_contradicts_itself():
    t = "Super Sonic\nPKR 6,399\nSpeed: 100Mbps\nMonthly: PKR 6,399\nActivation Charges: 6,999\nHyper Sonic\nPKR 10,999\nSpeed: 100Mbps\nMonthly: PKR 6,399\nActivation Charges: 6,999"
    (o,) = s.parse_optix(t)
    assert (o.speed, o.price, o.install, o.tax_included) == (100, 6399, 6999, True)


def test_listings():
    t = "PTCL Flash Fiber 40 Mbps Package Unlimited 30 Days\nRs.4999\nPTCL Flash Fiber 75 Mbps Azaadi Offer Unlimited 30 Days\nRs.4999\nPTCL Flash Fiber 30 Mbps Three-Month Advance Package Unlimited 3 Months\nRs.7999\nPTCL Flash Fiber 100 Mbps Package Unlimited 30 Days\nRs.9449"
    assert {o.speed: o.price for o in s.sources_ptcl()[1].parse(t)} == {40: 4999, 100: 9449}
    t = "Nayatel Home Unlimited 10 MBPS (Discontinued) Unlimited 30 Days\nRs.1330\nNayatel Home Unlimited 30 Mbps 2TB 30 Days\nRs.2150"
    (o,) = s.sources_nayatel()[1].parse(t)
    assert (o.speed, o.price, o.cap) == (30, 2150, "2TB")


def test_stormfiber_pdf():
    t = "Single Play Packages Base Price Tax\nHurricane 115 Mbps 6,899 1,345 1,129 9,373\nTornado 70 Mbps 5,499 1,072 878 7,449\nDouble Play Packages\nTyphoon 25 Mbps 2,474"
    assert {o.speed: o.price for o in s.parse_stormfiber_pdf(t)} == {115: 6899, 70: 5499}


@pytest.mark.parametrize("points", [
    "data:[{name:'PTCL',y:1000626},{name:'Cyber Internet Services',y:740044},{name:'Nayatel',y:254078}]",
    "labels:['PTCL','Cyber Internet Services','Nayatel'], datasets:[{data:[1000626,740044,254078]}]"])
def test_pta(points):
    period, got = s.parse_pta(f"title:'FTTH Subscribers - Operator wise (October 2026)', {points}")
    assert period == "2026-10" and got == {"ptcl": 1000626, "stormfiber": 740044, "nayatel": 254078}


@pytest.fixture
def run(tmp_path):
    return s.Run(json.loads(BASE.read_text(encoding="utf-8")), s.open_db(tmp_path / "t.db"), "2026-12-24T08:00:00+05:00")


def offer(speed, price, **k): return s.Offer(f"Test {speed}", "FTTH", speed, price, False, **k)
SRC = s.Source("T", "https://x.test/a", None)
LIST = s.Source("L", "https://x.test/b", None, official=False)
def pkg(run, i): return next(p for p in run.state["packages"] if p["id"] == i)


def test_first_read_is_baseline_then_change_is_logged(run):
    s.apply_offers(run, "transworld", SRC, [offer(100, 4500)])
    assert run.found == [] and pkg(run, "transworld-ftth-100")["price_pkr"] == 4500
    s.apply_offers(run, "transworld", SRC, [offer(100, 4050)])
    assert [(c["type"], c["old_value"], c["new_value"]) for c in run.found] == [("price_drop", 4500, 4050)]


def test_stale_listing_does_not_undo_a_newer_price(run):
    s.apply_offers(run, "nayatel", LIST, [offer(40, 3350)])     # listing still has the pre-July price
    s.apply_offers(run, "nayatel", LIST, [offer(40, 3350)])
    assert run.found == [] and pkg(run, "nayatel-ftth-40")["price_pkr"] == 3450


def test_huge_jump_is_held(run):
    s.apply_offers(run, "optix", SRC, [offer(100, 3999)])
    for _ in range(2):
        s.apply_offers(run, "optix", SRC, [offer(100, 399)])
    assert len(run.found) == 1 and run.found[0]["status"] == "review" and pkg(run, "optix-ftth-100")["price_pkr"] == 3999


def test_same_price_faster_tier_becomes_speed_upgrade(run):
    s.apply_offers(run, "connect", SRC, [offer(20, 2000), offer(50, 4000)])
    for _ in range(3):
        s.apply_offers(run, "connect", SRC, [offer(30, 2000), offer(50, 4000)])
    assert "speed_upgrade" in [c["type"] for c in run.found] and not pkg(run, "connect-ftth-20")["active"]


def test_all_sources_down_keeps_old_data(run, monkeypatch):
    def down(src): raise s.SourceError("HTTP 503")
    monkeypatch.setattr(s, "fetch", down)
    before = copy.deepcopy(run.state["packages"])
    assert s.scrape_operator(run, "ptcl")["status"] == "failed" and run.state["packages"] == before


def test_ptcl_terms_ignore_installation_fee():
    t = "15% off on 30, 40, 50, 100 and 300 Mbps. Only PKR 5000 installation charges. After 3 months it moves to 40 Mbps at Rs.4,999/month inclusive of tax."
    assert {o.speed: o.price for o in s.parse_ptcl_terms(t)} == {40: 4999}


def test_listing_catching_up_is_not_a_new_change(run):
    s.apply_offers(run, "nayatel", LIST, [offer(40, 3350)])
    s.apply_offers(run, "nayatel", LIST, [offer(40, 3450)])
    assert run.found == []


def test_odd_first_read_is_held(run):
    s.apply_offers(run, "ptcl", SRC, [offer(300, 5000)])
    assert run.found[0]["status"] == "review" and pkg(run, "ptcl-ftth-300")["price_pkr"] == 25999


def test_partial_source_is_followed_by_the_next(run, monkeypatch):
    texts = {"PTCL Flash Fiber site": "40 Mbps at Rs.4,999/month",
             "ProPakistani listing": "".join(f"PTCL Flash Fiber {a} Mbps Package Unlimited 30 Days Rs.{b} " for a, b in [(40, 4999), (50, 5999), (100, 9449)])}
    monkeypatch.setattr(s, "fetch", lambda src: texts[src.name])
    assert s.scrape_operator(run, "ptcl")["status"] == "fallback" and run.found == []


def test_full_run_writes_json_and_database(tmp_path, monkeypatch):
    data = tmp_path / "data.json"; data.write_text(BASE.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(s, "DATA", data); monkeypatch.setattr(s, "DB", tmp_path / "t.db")
    monkeypatch.setattr(s, "MANUAL", tmp_path); monkeypatch.setattr(s, "scrape_pta", lambda r: dict(status="failed", message=""))
    monkeypatch.setattr(s, "OPERATORS", {"transworld": s.OPERATORS["transworld"]})
    monkeypatch.setattr(s, "fetch", lambda src: TW)
    (tmp_path / "prices.csv").write_text("date,package_id,price_pkr,source_url\n2026-12-30,worldcall-ftth-10,2100,\n")
    assert s.main([]) == 0 and s.main([]) == 0
    monkeypatch.setattr(s, "fetch", lambda src: TW.replace("Rs 4,599", "Rs 4,199"))
    s.main([])
    out = json.loads(data.read_text(encoding="utf-8"))
    new = [(c["package_id"], c["type"]) for c in out["changes"] if c["origin"] == "tracker"]
    assert sorted(new) == [("transworld-ftth-100", "price_drop"), ("worldcall-ftth-10", "price_drop")]
    db = s.sqlite3.connect(tmp_path / "t.db")
    assert db.execute("SELECT COUNT(*) FROM price_history WHERE package_id='transworld-ftth-100'").fetchone()[0] in (1, 2)
