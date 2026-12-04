"""Tech-Value (Jakobs Wunsch vom 4.12.2026): Value Investing in wachsende Tech-Firmen, dritte Strategie neben
Wachstums-Momentum (screen.py) und KI-Strategie (ki.py), mit eigenem Depot „Tech-Value“ (DEP, Unterdepot von Jakob).

Regel (nach dem Backtest vom 4.12.2026, Experiment außerhalb des Repos, siehe CLAUDE.md):
- Auswahl: rund 90 große Tech-Firmen (UNIVERSE): Hyperscaler und Cloud, Software, Internet, Chips, Speicher,
  Chip-Ausrüstung, Hardware und Netzwerk, IT-Dienste; USA, Europa und Asien.
- Filter: Umsatz mindestens 10 % über Vorjahr, Gewinn (Gewinn je Aktie und Betriebsmarge positiv), mindestens
  1 Mrd. $ Umsatz im Jahr, mindestens 7 von 10 Punkten der Bewertung (analytics.stock_valuation).
- Rangfolge: PEG = KGV (erwartet, sonst aktuell) geteilt durch das erwartete Gewinnwachstum (analytics.expected_growth),
  das günstigste Wachstum zuerst.
- Ziel: 5 Titel (N_POS), ohne Grenze je Branche (Jakobs Wunsch vom 4.12.2026, PER_BRANCH = None), gleicher Betrag je Titel. Ein gehaltener Titel bleibt,
  solange er die Filter erfüllt und unter den ersten 7 (N_POS + KEEP_EXTRA) steht. Getauscht wird zum Monatsende.
Gleiche Wörter und Beträge in web/app.js (valPlan) und web/views.js. Ergebnis in value.json.

Faustregel, keine Anlageberatung. Im öffentlichen Protokoll stehen keine Ticker, nur Zahlen.
"""
from . import analytics, ki, sources
from .common import asset_key, log, now_iso

UNIVERSE = (
    ("Cloud und Plattformen", ("MSFT", "AMZN", "GOOGL", "META", "ORCL", "BABA", "0700.HK")),
    ("Software", ("CRM", "NOW", "ADBE", "INTU", "SAP", "WDAY", "SNOW", "DDOG", "CRWD", "PANW", "FTNT", "ZS", "NET", "MDB", "TEAM",
                  "ADSK", "CDNS", "SNPS", "PLTR", "HUBS", "VEEV", "TTD", "APP", "DOCU", "TYL")),
    ("Internet", ("NFLX", "UBER", "ABNB", "BKNG", "SHOP", "MELI", "SPOT", "DASH", "PYPL", "PDD")),
    ("Chips", ("NVDA", "AMD", "AVGO", "QCOM", "TXN", "ADI", "MRVL", "ARM", "INTC", "NXPI", "ON", "MCHP", "MPWR", "CRDO", "ALAB",
               "TSM", "IFX.DE")),
    ("Speicher", ("MU", "000660.KS", "005930.KS", "SNDK", "WDC", "STX")),
    ("Chip-Ausrüstung", ("ASML", "AMAT", "LRCX", "KLAC", "TER")),
    ("Hardware und Netzwerk", ("AAPL", "CSCO", "ANET", "DELL", "HPE", "SMCI", "NTAP", "CIEN", "COHR", "LITE", "APH", "GLW")),
    ("IT-Dienste", ("ACN", "IBM")),
)
BRANCH = {sym: name for name, syms in UNIVERSE for sym in syms}
N_POS = 5            # Titel im Ziel (Backtest: 4 / 5 / 6 / 7 = 34,8 / 31,7 / 29,9 / 30,0 % pro Jahr)
KEEP_EXTRA = 2       # gehalten bis Rang N_POS + 2
PER_BRANCH = None    # keine Grenze je Branche (Jakobs Wunsch vom 4.12.2026; mit 2 je Branche 31,5 statt 31,7 % pro Jahr)
MIN_POINTS = 7       # Punkte der Bewertung, 7 = eher unterbewertet
MIN_GROWTH = 10      # Umsatz in % über Vorjahr
MIN_REV = 1e9        # Umsatz im Jahr in Dollar
CAP_EUR = 5000.0     # Startbetrag Depot Tech-Value
DEP = "value"
START = "2026-12-04"
# Dollar je Einheit, nur für die Schwelle beim Umsatz (grob genügt)
USD_PER = dict(ki.USD_PER, CNY=0.14, SEK=0.095, DKK=0.145, NOK=0.093, CAD=0.73, AUD=0.66, INR=0.012, ILS=0.27)


def assets():
    return {asset_key("stock", s): {"kind": "stock", "symbol": s, "name": ""} for s in BRANCH}


def fetch(have, yf, market_6m):
    """Kurse (2 Jahre) und Kennzahlen für Titel der Auswahl, die der Tageslauf noch nicht hat (have: Schlüssel → Eintrag)."""
    out = {}
    for key, a in assets().items():
        if key in have:
            continue
        h = sources.stock_history(a["symbol"], "2y")
        if not h or len(h["c"]) < 60:
            continue
        tech = analytics.technicals(h["c"], False)
        own = (h["c"][-1] / h["c"][-127] - 1) * 100 if len(h["c"]) > 127 and h["c"][-127] else None
        if tech and own is not None and market_6m.get("stock") is not None:
            tech["rel_6m"] = own - market_6m["stock"]
        fund = yf.get(a["symbol"]) or {}
        div = analytics.dividend_info(h["div"], h["c"][-1], fund)
        out[key] = {"hist": {"d": h["d"], "c": h["c"]}, "currency": h["currency"], "name": h.get("name") or "", "tech": tech,
                    "fund": fund, "div": div, "valuation": analytics.stock_valuation(h["c"][-1], tech, fund, div)}
    log("Tech-Value: %d zusätzliche Titel geladen" % len(out))
    return out


def _r(x, d=1):
    return round(x, d) if x is not None else None


def row(sym, e):
    """Kennzahlen, Filter und PEG für einen Titel (Eintrag aus daily.json bzw. fetch)."""
    f, v = e.get("fund") or {}, e.get("valuation") or {}
    hist = (e.get("hist") or {}).get("c") or []
    price = hist[-1] if hist else None
    pe, fpe = f.get("pe"), f.get("forward_pe")
    kgv = fpe if fpe and fpe > 0 else pe if pe and pe > 0 else None
    g, src = analytics.expected_growth(f)
    peg = kgv / g if kgv and g and g > 0 else None
    rev_g = f["revenue_growth"] * 100 if f.get("revenue_growth") is not None else None
    rev_usd = f["revenue"] * USD_PER.get(f.get("fin_currency") or "USD", 1.0) if f.get("revenue") else None
    cap = f.get("market_cap")
    cap_usd = cap * USD_PER.get(f.get("quote_currency") or e.get("currency") or "USD", 1.0) if cap else None
    same = not f.get("fin_currency") or not f.get("quote_currency") or f["fin_currency"] == f["quote_currency"]
    fcf_y = f["fcf"] / cap * 100 if f.get("fcf") is not None and cap and same else None
    rating = v.get("rating")
    profit = (f.get("eps") is None or f["eps"] > 0) and (f.get("op_margin") is None or f["op_margin"] > 0) \
        and (f.get("eps") is not None or f.get("op_margin") is not None)
    nopeg = "KGV fehlt" if not kgv else "kein Gewinnwachstum erwartet" if g is not None else "erwartetes Wachstum fehlt"
    checks = [
        ("growth", rev_g is not None and rev_g >= MIN_GROWTH, "Umsatz %s zum Vorjahr" % (("%+.1f %%" % rev_g).replace(".", ",") if rev_g is not None else "unbekannt")),
        ("profit", profit, "macht Gewinn" if profit else "kein Gewinn"),
        ("size", rev_usd is not None and rev_usd >= MIN_REV, "Umsatz %s im Jahr" % (("%.1f" % (rev_usd / 1e9)).replace(".", ",") + " Mrd. $" if rev_usd else "unbekannt")),
        ("points", rating is not None and rating >= MIN_POINTS, "%s Punkte" % (rating if rating is not None else "keine")),
        ("peg", peg is not None, ("PEG %.2f" % peg).replace(".", ",") if peg is not None else "kein PEG: " + nopeg),
    ]
    est = analytics.est_change(f)
    up = (f["target_mean"] / price - 1) * 100 if f.get("target_mean") and price else None
    return {"symbol": sym, "branch": BRANCH.get(sym, "Sonstige"), "price": price, "currency": e.get("currency"),
            "rating": rating, "score": v.get("score"), "pe": _r(pe), "fpe": _r(fpe), "kgv": _r(kgv), "peg": _r(peg, 2),
            "g": _r(g), "g_src": src, "rev_g": _r(rev_g), "rev_usd": round(rev_usd) if rev_usd else None,
            "cap_usd": round(cap_usd) if cap_usd else None, "op_margin": _r(f["op_margin"] * 100) if f.get("op_margin") is not None else None,
            "fcf_y": _r(fcf_y), "est90": _r(est), "upside": _r(up), "from_high": (e.get("tech") or {}).get("from_high"),
            "ok": all(c[1] for c in checks), "checks": [[k, bool(ok), t] for k, ok, t in checks], "c30": [round(x, 4) for x in hist[-30:]]}


def ideal(rows, held):
    """Ziel: gehaltene Titel bleiben bis Rang N_POS + KEEP_EXTRA, solange sie die Filter erfüllen; freie Plätze bekommen die
    Titel mit dem niedrigsten PEG (höchstens PER_BRANCH je Branche, wenn gesetzt). Gleiche Regel in web/app.js (valPlan, nur Anzeige)."""
    ok = sorted([r for r in rows if r["ok"]], key=lambda r: (r["peg"], -(r["score"] or 0)))
    for i, r in enumerate(ok):
        r["rank"] = i + 1
    pick = []

    def room(r):
        return not PER_BRANCH or sum(1 for p in pick if p["branch"] == r["branch"]) < PER_BRANCH
    for r in ok:
        if r["key"] in held and r["rank"] <= N_POS + KEEP_EXTRA and len(pick) < N_POS:
            pick.append({"key": r["key"], "via": "halten", "branch": r["branch"]})
    for r in ok:
        if len(pick) >= N_POS:
            break
        if not any(p["key"] == r["key"] for p in pick) and room(r):
            pick.append({"key": r["key"], "via": "neu", "branch": r["branch"]})
    return {"n": N_POS, "keep": N_POS + KEEP_EXTRA, "items": pick, "ok": len(ok)}


def words(rows, held, ib):
    """Wort je Titel im Depot oder im Ziel: Kaufen, Halten, Verkaufen (zum Monatsende)."""
    inid = {x["key"] for x in ib["items"]}
    out = {}
    for k in set(held) | inid:
        out[k] = ("Halten" if k in inid else "Verkaufen") if k in held else "Kaufen"
    return out


def why_out(r, ib):
    """Warum ein gehaltener Titel nicht mehr im Ziel ist (kurz)."""
    if r is None:
        return "keine Kennzahlen mehr"
    bad = [t for k, ok, t in r["checks"] if not ok]
    if bad:
        return "Filter nicht erfüllt: " + ", ".join(bad)
    return "nur noch Rang %s, gehalten wird bis Rang %d" % (r.get("rank") or "–", ib["keep"])


def build(store, pf, have, extra, push, fx=None):
    """value.json schreiben. have = Tagesdaten (daily.json und KI-Abruf), extra = fetch, fx = Einheiten je Euro."""
    prev = store.get("value.json") or {}
    rows = []
    alias = ki.alias_sources(pf)
    for key in assets():
        e = extra.get(key) or have.get(key)
        if not e or not e.get("fund") or key in alias:
            continue
        r = row(key.split(":", 1)[1], e)
        r.update(key=key, name=ki.SHORT.get(r["symbol"]) or e.get("name") or "")
        rows.append(r)
    hd = ki.held_dep(pf, dict(fx or {}), DEP)
    ib = ideal(rows, set(hd))
    rs = words(rows, set(hd), ib)
    byk = {r["key"]: r for r in rows}
    why = {k: why_out(byk.get(k), ib) for k, w in rs.items() if w == "Verkaufen"}
    rows.sort(key=lambda r: (not r["ok"], r.get("rank") or 999, -(r["score"] or -9)))
    doc = {"updated": now_iso(), "start": prev.get("start") or START, "list": rows, "ideal": ib,
           "depot": {"id": DEP, "held": sorted(hd), "rules": rs, "why": why},
           "rule": {"n": N_POS, "keep": N_POS + KEEP_EXTRA, "per_branch": PER_BRANCH, "min_points": MIN_POINTS,
                    "min_growth": MIN_GROWTH, "min_rev": MIN_REV, "cap": CAP_EUR}}
    store.put("value.json", doc)
    old = (prev.get("depot") or {}).get("rules")
    if hd and old is not None:      # nur mit Bestand: Wort springt auf Kaufen oder Verkaufen
        names = {r["key"]: r["name"] or r["symbol"] for r in rows}
        for k, w in rs.items():
            if w in ("Kaufen", "Verkaufen") and old.get(k) != w:
                push(pf, "Tech-Value: %s" % ki.short_name(names.get(k, k.split(":", 1)[-1])),
                     "Depot Tech-Value: %s zum Monatsende nach der Regel.\nKeine Anlageberatung." % w)
    log("Tech-Value: %d Titel bewertet, %d erfüllen die Filter, %d im Ziel" % (len(rows), ib["ok"], len(ib["items"])))
    return doc
