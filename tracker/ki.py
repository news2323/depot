"""KI-Strategie (die alte Strategie vom 22. bis 26.11.2026, zurückgeholt auf Jakobs Wunsch vom 30.11.2026 als zweite Strategie
neben Wachstums-Momentum, screen.py). Gilt seit dem 30.11.2026 für das Depot Jakob (DEP, depot_plan); daneben läuft das
Musterdepot mit 5.000 € auf Papier ab dem 30.11.2026 (paper).

Der Filter läuft im Tageslauf über eine feste Auswahl von Titeln aus dem KI- und Halbleiterumfeld, den großen Titeln
starker Sektoren (SECTORS) und allen verfolgten Aktien. Je Titel entstehen Bausteine von 0 bis 1, daraus die Passung
(0 bis 100) mit den Antworten, die damals galten (KI_ANS, fest, damit das Profil von Wachstums-Momentum nicht hineinwirkt).
Ideal-Depot: Titel aus dem KI-Umfeld (Thema ab 0,6) und starken Sektoren mit Momentum-Signal, beste Passung zuerst,
gehaltene bleiben nach der Verkaufsregel, Ausnahmen bei extremer Angst oder Halbleiter-Crash. Zum Monatsende (erster
Tageslauf im neuen Monat) schichtet das Papierdepot um und gewichtet gleich. Ergebnis in ki.json.

Faustregel, keine Anlageberatung. Im öffentlichen Protokoll stehen keine Ticker, nur Zahlen.
"""
import datetime
import re

from . import analytics, sources
from .common import asset_key, log, now_iso

# Thema, Gewicht für den Schwerpunkt „KI und Halbleiter“, Titel. Bewusst nur große, gehandelte Firmen.
UNIVERSE = (
    ("Rechenchips", 1.0, ("NVDA", "AMD", "AVGO", "MRVL", "ARM", "QCOM")),
    ("Speicher", 1.0, ("MU", "000660.KS", "005930.KS", "SNDK", "WDC", "STX")),
    ("Chipfertigung", 1.0, ("TSM", "INTC")),
    ("Chip-Ausrüstung", 0.9, ("ASML", "AMAT", "LRCX", "KLAC", "TER")),
    ("Netzwerk und Optik", 0.9, ("ANET", "CRDO", "ALAB", "COHR", "CIEN", "LITE")),
    ("Server und Rechenzentren", 0.8, ("DELL", "SMCI", "VRT", "ETN")),
    ("KI-Rechenzentren", 0.7, ("CRWV", "NBIS")),
    ("Cloud und KI-Plattformen", 0.8, ("GOOGL", "MSFT", "AMZN", "META", "ORCL")),
    ("Strom für KI", 0.6, ("GEV", "CEG", "VST")),
    ("KI-Software", 0.6, ("PLTR", "NOW", "CRWD", "SNOW", "DDOG")),
)
THEME_OF = {sym: (name, w) for name, w, syms in UNIVERSE for sym in syms}

# Andere Sektoren, solange sie stark sind (Jakobs Wunsch vom 26.11.2026: auch außerhalb von KI kaufen, wenn ein Sektor so stark
# läuft). Stark heißt: der Sektor-ETF hat das Momentum-Signal und lief in 12 Monaten (ohne den letzten Monat) mindestens
# SECTOR_MIN Prozentpunkte besser als der S&P 500. Dann zählen seine großen Titel wie KI-Titel (Thema 1,0); fällt der Sektor
# zurück, verkaufen deine Regeln sie zum Monatsende. Frage „sectors“ (Standard: ja). Backtest: tracker/backtest.py (opt_sec).
SECTOR_MIN = 15
SECTORS = (
    ("Finanzen", "XLF", ("JPM", "BAC", "WFC", "GS", "MS", "C", "BRK-B", "V", "MA", "AXP", "SCHW", "BLK", "SPGI", "PGR", "CB", "MMC", "ICE", "CME")),
    ("Gesundheit", "XLV", ("LLY", "UNH", "JNJ", "ABBV", "MRK", "PFE", "TMO", "ABT", "DHR", "AMGN", "ISRG", "BMY", "GILD", "VRTX", "MDT", "SYK", "CVS", "ELV", "REGN", "ZTS")),
    ("Konsum zyklisch", "XLY", ("TSLA", "HD", "MCD", "NKE", "LOW", "SBUX", "TJX", "BKNG", "CMG", "ORLY", "MAR")),
    ("Konsum Basis", "XLP", ("PG", "KO", "PEP", "COST", "WMT", "PM", "MO", "MDLZ", "CL", "KMB")),
    ("Energie", "XLE", ("XOM", "CVX", "COP", "EOG", "SLB", "OXY", "PSX", "MPC")),
    ("Industrie", "XLI", ("CAT", "DE", "HON", "UNP", "UPS", "RTX", "LMT", "BA", "GE", "MMM", "ADP", "WM", "CSX", "ITW")),
    ("Rohstoffe", "XLB", ("LIN", "SHW", "APD", "FCX", "NEM", "ECL")),
    ("Versorger", "XLU", ("NEE", "DUK", "SO", "D", "AEP")),
    ("Immobilien", "XLRE", ("PLD", "AMT", "EQIX", "SPG", "O")),
    ("Kommunikation", "XLC", ("NFLX", "DIS", "CMCSA", "T", "VZ", "TMUS")),
    ("Technik", "XLK", ("AAPL", "CSCO", "ADBE", "CRM", "INTU", "IBM", "TXN", "ADI")),
)
SECTOR_OF = {sym: name for name, etf, syms in SECTORS for sym in syms if sym not in THEME_OF}
# Thema für beobachtete Titel außerhalb der Auswahl, nach Yahoo-Branche
INDUSTRY_THEME = (("Semiconductor Equipment", "Chip-Ausrüstung", 0.9), ("Semiconductors", "Halbleiter", 1.0),
                  ("Software", "Software", 0.5), ("Internet Content", "Internet", 0.5), ("Communication Equipment", "Netzwerk", 0.6),
                  ("Computer Hardware", "Hardware", 0.6), ("Information Technology Services", "IT-Dienste", 0.4))
USD_PER = {"USD": 1.0, "EUR": 1.08, "KRW": 1 / 1400.0, "TWD": 1 / 32.0, "JPY": 1 / 150.0, "GBP": 1.27, "HKD": 0.128, "CHF": 1.12}

# Faktoren (Jakobs Vorgabe vom 22.11.2026): Hauptfaktoren Momentum (Kurs und Gewinnschätzungen), Wachstum (beschleunigtes
# zählt extra) und Qualität; dazu relative Stärke innerhalb von KI und Halbleitern; Bewertung nur als Sicherheitsnetz.
# Gewichte je Vorrang (Frage „priority“). Dieselben Zahlen in web/app.js (FIT_W).
# „ev“: Erwartungswert und Chance zu Risiko aus der Spanne der Analystenziele (das Brauchbare aus dem Denken von
# Sam Bankman-Fried; seine Fehler stehen als Leitplanken im Regel-Check der App).
WEIGHTS = {
    "upside": {"momentum": .23, "revisions": .21, "growth": .21, "quality": .14, "rs": .09, "value": .06, "ev": .06},
    "rr":     {"momentum": .17, "revisions": .17, "growth": .15, "quality": .19, "rs": .07, "value": .17, "ev": .08},
    "safe":   {"momentum": .11, "revisions": .15, "growth": .09, "quality": .28, "rs": .04, "value": .25, "ev": .08},
}


# Rangfolge „Kursstärke zuerst“ (Frage „rank“, aus dem Backtest vom 22.11.2026: im KI-Umfeld traf die Kursstärke
# in beiden Hälften der 10 Jahre besser als die heutigen Gewichte). Wachstum und Marge wirken dann nur als Filter.
# Dieselben Zahlen in web/app.js (PRICE_W).
PRICE_W = {"momentum": .45, "rs": .20, "revisions": .25, "value": .05, "ev": .05, "growth": 0.0, "quality": 0.0}

# Kaufstil (Frage „style“, Jakobs Wunsch vom 22.11.2026: weg vom Kauf in fallende Kurse, hin zu Momentum):
# Zu- und Abschlag je Zustand des Momentum-Signals. Dieselben Zahlen in web/app.js (STYLE_MULT).
STYLE_MULT = {
    "first": {"on": 1.06, "down": 0.9},
    "only":  {"on": 1.08, "fade": 0.9, "none": 0.85, "down": 0.75},
}


def _clamp(x, lo=0.0, hi=1.0):
    return max(lo, min(hi, x))


def _lin(v, a, b):
    """v linear von a (0) bis b (1)."""
    return None if v is None else _clamp((v - a) / (b - a))


# Antworten, mit denen die KI-Strategie bis zum 26.11.2026 lief (Jakobs Profil damals; 6 bis 8 Titel, Startbetrag 5.000 €)
KI_ANS = {"positions": "6-8", "capital": 5000, "min_pos": 500, "max_dd": 50, "themes": "ai", "priority": "upside", "rank": "mix",
          "style": "first", "sell": "signal", "regime": "half", "fear": "buy", "crash": "buy", "sectors": "strong",
          "spec": "wenig", "defensive": "reduce", "horizon": "lt2", "region": "all", "push": "important"}
BASE_EUR = 5000.0
START = "2026-11-30"


def answers(pf=None):
    return dict(KI_ANS)


def universe_assets(more=()):
    """Titel der Auswahl (KI und Halbleiter) plus `more` (Titel starker Sektoren)."""
    return {asset_key("stock", s): {"kind": "stock", "symbol": s, "name": ""} for s in list(THEME_OF) + list(more)}


def sectors_on(ans):
    return (ans.get("sectors") or "strong") != "ai"


def sector_strength(hists, sp):
    """Stärke je Sektor aus dem Sektor-ETF. hists: ETF -> Tageskurse {d, c}; sp: Tageskurse des S&P 500 (gleicher letzter Tag).
    Wie im Backtest: Momentum-Signal des ETF und 12 Monate ohne den letzten Monat gegen den S&P 500."""
    out = []
    s12, s6 = _ret(sp or [], 252, 21), _ret(sp or [], 126)
    for name, etf, syms in SECTORS:
        c = (hists.get(etf) or {}).get("c") or []
        if len(c) < 273 or s12 is None:
            continue
        m12, m6 = _ret(c, 252, 21), _ret(c, 126)
        if m12 is None or m6 is None:
            continue
        mom = analytics.momentum(c, sp) or {}
        r12, r6 = m12 - s12, m6 - s6
        on = mom.get("state") == "on"
        out.append({"name": name, "etf": etf, "r12": round(r12, 1), "r6": round(r6, 1), "on": on, "state": mom.get("state"),
                    "strong": bool(on and r12 >= SECTOR_MIN), "n": len(syms)})
    out.sort(key=lambda x: -x["r12"])
    return out


def strong_members(sectors, ans):
    """Titel der starken Sektoren (nur mit der Antwort „ja“ auf die Frage sectors)."""
    if not sectors_on(ans):
        return []
    strong = {x["name"] for x in sectors or [] if x.get("strong")}
    return [sym for sym, name in SECTOR_OF.items() if name in strong]


def fetch(tracked, yf, market_6m, more=()):
    """Kurse und Kennzahlen für die Titel der Auswahl, die nicht ohnehin verfolgt werden (2 Jahre Verlauf reichen).
    more: Titel starker Sektoren."""
    out = {}
    for key, a in universe_assets(more).items():
        if key in tracked:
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
    log("Strategie: %d zusätzliche Titel geladen" % len(out))
    return out


def theme_of(sym, fund):
    if sym in THEME_OF:
        return THEME_OF[sym]
    ind = (fund or {}).get("industry") or ""
    for part, name, w in INDUSTRY_THEME:
        if part in ind:
            return name, w
    return ((fund or {}).get("sector") or "Sonstiges"), 0.15


def _ret(c, back, skip=0):
    """Rendite in % von vor `back` bis vor `skip` Handelstagen."""
    if len(c) <= back or not c[-1 - back]:
        return None
    return (c[-1 - skip] / c[-1 - back] - 1) * 100


def _mean(xs, default):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else default


def parts(sym, e, sp):
    """Bausteine 0 bis 1 und Merkmale für einen Titel (Eintrag aus daily.json bzw. fetch). sp = Tageskurse des S&P 500."""
    f, t, v = e.get("fund") or {}, e.get("tech") or {}, e.get("valuation") or {}
    hist = (e.get("hist") or {}).get("c") or []
    price = hist[-1] if hist else None
    theme, tw = theme_of(sym, f)
    # Momentum: 12 Monate ohne den letzten Monat (klassisch) und 6 Monate, jeweils gegen den S&P 500
    m12, m6 = _ret(hist, 252, 21), _ret(hist, 126)
    s12, s6 = _ret(sp, 252, 21), _ret(sp, 126)
    r12 = m12 - s12 if m12 is not None and s12 is not None else None
    r6 = m6 - s6 if m6 is not None and s6 is not None else None
    momentum = _mean([_lin(r12, -30, 50), _lin(r6, -20, 35)], 0.4)
    # Gewinn-Momentum: Änderung der Schätzungen, Verhältnis von Anhebungen zu Senkungen, Überraschungen bei den Zahlen
    est = f.get("est_chg_90d")
    up30, dn30 = f.get("est_up_30d") or 0, f.get("est_down_30d") or 0
    breadth = (up30 - dn30) / (up30 + dn30) if up30 + dn30 else None
    revisions = _mean([_lin(est, -15, 15), (breadth + 1) / 2 if breadth is not None else None, _lin(f.get("surprise_avg"), -10, 15)], 0.45)
    # Wachstum: heute und erwartet; beschleunigt es sich, gibt es einen Zuschlag
    rev = f.get("revenue_growth")
    eps_g, rg1, rg0 = f.get("est_g_1y"), f.get("rev_g_1y"), f.get("rev_g_0y")
    growth = _mean([_lin(rev * 100 if rev is not None else None, 0, 50), _lin(eps_g, 0, 60), _lin(rg1, 0, 40)], 0.4)
    accel = None
    if rg1 is not None and rg0 is not None and rg0 > 0:
        accel = "schneller" if rg1 >= rg0 * 0.9 else "langsamer" if rg1 < rg0 * 0.5 else "etwas langsamer"
        growth = _clamp(growth + (0.15 if accel == "schneller" else -0.1 if accel == "langsamer" else 0))
    # Qualität: Marge, Kapitalrendite, freier Geldfluss, Verschuldung
    opm, roe, de = f.get("op_margin"), f.get("roe"), f.get("debt_equity")
    fcf_m = None
    if f.get("fcf") is not None and f.get("market_cap") and f.get("fin_currency", "x") == f.get("quote_currency", "x"):
        fcf_m = f["fcf"] / f["market_cap"] * 100
    quality = _mean([_lin(opm, 0, 0.35), _lin(roe, 0, 0.3), _lin(fcf_m, -1, 5), 1 - _lin(de, 50, 200) if de is not None else None], 0.4)
    if opm is not None and opm < 0:
        quality = min(quality, 0.15)
    # Bewertung als Sicherheitsnetz: Punkte, eingepreistes Wachstum, Analystenziel
    vis = v.get("vision") or {}
    up = (f["target_mean"] / price - 1) * 100 if f.get("target_mean") and price else None
    rating = v.get("rating")
    value = _mean([(rating - 1) / 9.0 if rating else None, _lin(vis.get("diff"), -15, 15), _lin(up, -10, 50)], 0.5)
    # Erwartungswert: schwaches (tiefstes Ziel), mittleres und starkes Szenario (höchstes Ziel) mit 25/50/25 %
    th, tl = f.get("target_high"), f.get("target_low")
    ev_ret = asym = None
    if th and tl and f.get("target_mean") and price:
        ev_ret = (0.25 * (tl / price - 1) + 0.5 * (f["target_mean"] / price - 1) + 0.25 * (th / price - 1)) * 100
        asym = max(0.0, th / price - 1) / max(0.05, 1 - tl / price)
    ev = _mean([_lin(ev_ret, -5, 40), _lin(asym, 0.5, 4)], 0.45)
    pricey = (vis.get("diff") is not None and vis["diff"] <= -15) or (f.get("forward_pe") or 0) > 60
    cut = est is not None and est <= -10
    cap = f.get("market_cap")
    cap_usd = cap * USD_PER.get(f.get("quote_currency") or e.get("currency") or "USD", 1.0) if cap else None
    spec = (cap_usd is not None and cap_usd < 10e9) or (opm is not None and opm < 0) or (f.get("eps") is not None and f["eps"] < 0)
    defensive = rev is not None and rev < 0.08 and tw < 0.9 and (t.get("vol") or 30) < 35
    chg5 = _ret(hist, 5)
    mom = e.get("mom") or analytics.momentum(hist, sp)      # Signal: Trend, Jahreshoch, stärker als der S&P 500
    c = {"theme": tw, "momentum": momentum, "revisions": revisions, "growth": growth, "quality": quality, "value": value, "rs": 0.5, "ev": ev}
    return {"theme": theme, "c": {k: round(x, 3) for k, x in c.items()},
            "flags": {"spec": bool(spec), "def": bool(defensive), "cut": bool(cut), "us": "." not in sym, "pricey": bool(pricey)},
            "price": price, "currency": e.get("currency"), "chg5": round(chg5, 2) if chg5 is not None else None,
            "m6": round(m6, 1) if m6 is not None else None, "m12": round(m12, 1) if m12 is not None else None,
            "r6": round(r6, 1) if r6 is not None else None, "r12": round(r12, 1) if r12 is not None else None,
            "from_high": t.get("from_high"), "est90": round(est, 1) if est is not None else None, "breadth": [up30, dn30],
            "surprise": f.get("surprise_avg"), "beats": [f.get("beats"), f.get("beats_n")] if f.get("beats_n") else None,
            "rating": rating, "upside": round(up, 1) if up is not None else None,
            "ev": round(ev_ret, 1) if ev_ret is not None else None, "asym": round(asym, 1) if asym is not None else None,
            "down": round((tl / price - 1) * 100, 1) if tl and price else None, "cap_usd": cap_usd, "vol": t.get("vol"),
            "implied": vis.get("implied"), "expected": vis.get("expected"), "plan_ok": (vis.get("plan") or {}).get("realistic"),
            "earnings": e.get("earnings_date"), "rev_g": round(rev * 100, 1) if rev is not None else None, "eps_g": eps_g,
            "rev_g1": rg1, "accel": accel, "op_margin": opm, "roe": roe, "fpe": f.get("forward_pe"),
            "mom": mom, "c30": [round(x, 4) for x in hist[-30:]]}


def rel_strength(rows):
    """Relative Stärke innerhalb von KI und Halbleitern: Rang der 6-Monats-Rendite unter den Titeln des Themas (0 bis 1)."""
    peers = sorted(r["m6"] for r in rows if r["c"]["theme"] >= 0.6 and r.get("m6") is not None)
    if len(peers) < 5:
        return
    for r in rows:
        if r.get("m6") is not None:
            r["c"]["rs"] = round(sum(1 for x in peers if x < r["m6"]) / float(len(peers)), 3)


def fit(row, ans):
    """Passung für dich, 0 bis 100 (None = passt nach deinen Antworten nicht). Gleiche Rechnung in web/app.js (fitOf)."""
    w = PRICE_W if ans.get("rank") == "price" else WEIGHTS.get(ans.get("priority") or "upside", WEIGHTS["upside"])
    c, fl = row["c"], row["flags"]
    if ans.get("region") == "usa" and not fl["us"]:
        return None
    if fl["spec"] and ans.get("spec") == "nein":
        return None
    x = sum(c[k] * w[k] for k in w) * 100
    if ans.get("rank") == "price" and ((row.get("rev_g") is not None and row["rev_g"] < 0) or (row.get("op_margin") is not None and row["op_margin"] < 0)):
        x *= 0.7                                  # Wachstum und Marge als Filter: schrumpfender Umsatz oder Verlust
    theme = c["theme"] if (ans.get("themes") or "ai") == "ai" else max(c["theme"], 0.7) if ans.get("themes") == "tech" else 1.0
    x *= 0.55 + 0.45 * theme                      # Schwerpunkt KI und Halbleiter
    if c["quality"] < 0.3:
        x *= 0.85                                 # Qualität als Filter
    if fl["pricey"]:
        x *= 0.85                                 # Sicherheitsnetz: extrem teuer
    if fl["spec"] and ans.get("spec") != "ja":
        x *= 0.85
    if fl["def"] and (ans.get("defensive") or "reduce") == "reduce":
        x *= 0.8
    if fl["cut"]:
        x = min(x, 45)
    if (ans.get("horizon") or "lt2") == "lt2" and (row.get("vol") or 0) > 70:
        x *= 0.9
    x *= STYLE_MULT.get(ans.get("style"), {}).get((row.get("mom") or {}).get("state"), 1.0)
    return int(round(min(100, x)))


def semis_stats(h=None):
    """Halbleiter-ETF (SOXX) über 5 Jahre: größter Rückgang, wie lange die Erholung dauerte, Abstand zum Hoch heute.
    h = Verlauf (d, c), sonst wird er geholt."""
    h = h or sources.stock_history("SOXX", "5y")
    if not h or len(h["c"]) < 250:
        return None
    d, c = h["d"], h["c"]
    peak_i, best = 0, (0.0, 0, 0)
    for i, x in enumerate(c):
        if x > c[peak_i]:
            peak_i = i
        dd = x / c[peak_i] - 1
        if dd < best[0]:
            best = (dd, peak_i, i)
    dd, pi, ti = best
    rec = next((j for j in range(ti, len(c)) if c[j] >= c[pi]), None)
    hi = max(c)
    return {"dd": round(dd * 100, 1), "peak": d[pi], "trough": d[ti], "recovered": d[rec] if rec is not None else None,
            "months_down": round((d[ti] - d[pi]) / 30.4, 1), "months_back": round((d[rec] - d[ti]) / 30.4, 1) if rec is not None else None,
            "from_high": round((c[-1] / hi - 1) * 100, 1),
            "above200": c[-1] >= sum(c[-200:]) / 200.0,      # Marktfilter (Frage „regime“): unter der Linie halb Reserve
            "ma200": round((c[-1] / (sum(c[-200:]) / 200.0) - 1) * 100, 1)}


def alias_sources(pf):
    """Titel, die per `alias` als eine andere Aktie zählen (z. B. Hinterlegungsschein): nie eigene Kandidaten."""
    return {asset_key(t.get("kind"), str(t.get("symbol") or "").upper()) for t in pf.get("transactions") or [] if t.get("alias")}


FEAR = 25   # Angst und Gier unter 25: extreme Angst (wie bei CNN und alternative.me)


# ----------------------------------------------------------------- Ideal-Depot Jakob und Wort je Titel
# Gleiche Rechnung wie idealBook und ruleOf in web/app.js: beide Stellen ändern. Hier nur für die Hinweise aufs Handy
# (die App rechnet mit den aktuellen Antworten und Beträgen selbst).
SHARE_BY_DD = {15: 30, 25: 50, 35: 75, 50: 100}
FEAR_LIMIT = 25


def exception(ans, semis, fg):
    """Ausnahme von „Momentum zuerst“: extreme Angst am Aktienmarkt (Frage fear) oder Halbleiter 20 % unter dem Hoch (Frage crash)."""
    v, dd = (fg or {}).get("stocks"), (semis or {}).get("from_high")
    fear = ans.get("fear") == "buy" and v is not None and v < FEAR_LIMIT
    crash = (ans.get("crash") or ans.get("on_loss")) == "buy" and dd is not None and dd <= -20
    return fear or crash


# Toleranz (Jakobs Wunsch vom 23.11.2026: nur wechseln, wenn ein Unterschied da ist). Ein Titel im Ideal-Depot wird erst
# ersetzt, wenn ein anderer mindestens KEEP_MARGIN von 100 Punkten besser passt (Jakobs Vorgabe: 2 Punkte). Mit Signal
# aufgenommen bleibt er vorn, solange das Signal nur nachlässt (fade) und der Kurs über der 200-Tage-Linie liegt.
# Gleiche Regel in web/app.js (idealBook).
KEEP_MARGIN = 2


def ideal(rows, held, ans, semis, fg, prev=()):
    lo_hi = [int(x) for x in str(ans.get("positions") or "6-8").split("-")]
    N = int(round(sum(lo_hi) / float(len(lo_hi))))
    minp = float(ans.get("min_pos") or 500)
    ex = exception(ans, semis, fg)
    filt = ans.get("regime") == "half" and (semis or {}).get("above200") is False and not ex
    share = SHARE_BY_DD.get(int(ans.get("max_dd") or 35), 75) / 100.0 * (0.5 if filt else 1.0)
    base = float(ans.get("capital") or 5000)      # Startbetrag Depot Jakob (Frage capital)
    n = max(1, min(N, int(base * share // minp)))
    tmin = {"ai": 0.6, "tech": 0.4, "none": 0.0}.get(ans.get("themes") or "ai", 0.6)
    allr = [r for r in rows if r.get("fit") is not None]
    rank = {r["key"]: i for i, r in enumerate(sorted(allr, key=lambda r: -r["fit"]))}
    ok = [r for r in allr if r["c"]["theme"] >= tmin and not r["flags"]["cut"] and not (r.get("est90") is not None and r["est90"] <= -5)]
    st = lambda r: (r.get("mom") or {}).get("state")
    sell = ans.get("sell") or "better"
    was = {x["key"]: x.get("via") for x in prev or [] if x.get("key")}
    order = lambda r: (-(r["fit"] + (KEEP_MARGIN if r["key"] in was else 0)), r["key"] in was)   # gleich: der Bessere wechselt ein

    def keep(r):
        return {"signal": st(r) == "on", "trend": st(r) != "down", "better": rank[r["key"]] < 2 * N}.get(sell, st(r) != "down")
    pick = []

    def take(r, via):        # keine Grenze je Thema: kostete im Backtest Rendite (22.11.2026)
        if len(pick) >= n or any(p["key"] == r["key"] for p in pick):
            return
        pick.append({"key": r["key"], "via": via})
    for r in sorted([r for r in ok if r["key"] in held and (keep(r) or ex)], key=lambda r: -r["fit"]):
        take(r, "halten")
    for r in sorted([r for r in ok if st(r) == "on" or (was.get(r["key"]) == "signal" and st(r) == "fade")], key=order):
        take(r, "signal")
    if ex:
        for r in sorted([r for r in ok if (r.get("est90") is None or r["est90"] > -2) and not (r.get("rev_g") is not None and r["rev_g"] < 0)],
                        key=lambda r: order(r) + (-(r["c"].get("rs") or 0),)):
            take(r, "ausnahme")
    return {"n": n, "share": round(share, 3), "filt": filt, "ex": ex, "items": pick}


def rule_words(rows, held, ans, ib):
    """Wort je Aktie für das Ideal-Depot: Kaufen, Halten, Verkaufen, Warten (zum nächsten Monatsende)."""
    inid = {x["key"] for x in ib["items"]}
    sell, out = ans.get("sell") or "better", {}
    for r in rows:
        k = r["key"]
        if k not in held and k not in inid:
            continue
        st = (r.get("mom") or {}).get("state")
        cut = r["flags"]["cut"] or (r.get("est90") is not None and r["est90"] <= -10)
        dip = r.get("chg5") is not None and r["chg5"] <= -8 and st and st != "down" and not (r.get("est90") is not None and r["est90"] < -2)
        if cut:
            w = "Verkaufen" if k in held else "Warten"
        elif k in held:
            if k in inid:
                w = "Nachkaufen" if dip else "Halten"
            elif sector_out(r, ans):
                w = "Verkaufen"        # Sektor nicht mehr stark: zum Monatsende raus (wie im Backtest)
            elif ib["ex"]:
                w = "Halten"
            else:
                w = "Verkaufen" if sell in ("signal", "trend", "better") else "Halten"
        else:
            w = "Kaufen" if k in inid else "Warten"
        out[k] = w
    return out


def _last_weekday_of_month(d):
    nxt = (d.replace(day=28) + datetime.timedelta(days=4)).replace(day=1)
    last = nxt - datetime.timedelta(days=1)
    while last.weekday() >= 5:
        last -= datetime.timedelta(days=1)
    return last


def apply_sector(r, sym, strong, use):
    """Titel aus einem anderen Sektor: Sektor merken; ist er stark (und die Antwort ja), zählt der Titel wie ein KI-Titel.
    tw0 = Thema ohne Sektor-Regel (für die App, wenn die Antwort umgestellt wird)."""
    name = SECTOR_OF.get(sym)
    if not name or r["c"]["theme"] >= 0.6:
        return                             # zählt schon nach seiner Branche zum KI-Umfeld (z. B. Chips in „Technik“)
    r["sector"], r["sector_on"], r["tw0"] = name, name in strong, r["c"]["theme"]
    if name in strong and use:
        r["theme"], r["c"]["theme"] = name, 1.0
        r["flags"]["def"] = False          # im Backtest kein Abzug als defensiver Titel (Thema 1,0)


def sector_out(r, ans):
    """Gehaltener Titel aus einem Sektor, der nicht mehr stark ist: zum Monatsende verkaufen, auch bei einer Ausnahme."""
    return bool(r.get("sector")) and not (r.get("sector_on") and sectors_on(ans))


def _price_eur(r, fx):
    """Kurs in Euro (fx = Einheiten je Euro wie market.json → fx; fehlt eine Währung, wird sie geholt und gemerkt)."""
    p, cur = r.get("price"), r.get("currency") or "USD"
    if not p:
        return None
    rate = 1.0 if cur == "EUR" else fx.get(cur) or sources.fx_rate(cur)
    if rate and cur not in fx:
        fx[cur] = rate
    return p / rate if rate else None


def paper(prev, rows, ib, fx, today):
    """Papierdepot mit 5.000 € ab START. Beim ersten Lauf und zum Monatsende (erster Lauf im neuen Monat, mit den
    Schlusskursen des alten): Titel außerhalb des Ideal-Depots verkaufen, alle Titel des Ideal-Depots gleich gewichten
    (je Anteil share ÷ n, der Rest bleibt Reserve). Kosten bleiben außen vor."""
    byk = {r["key"]: r for r in rows}
    p = dict(prev) if prev and prev.get("start") else {"start": today, "base": BASE_EUR, "cash": BASE_EUR, "items": [], "hist": [],
                                                      "trades": [], "month": None}
    items = {x["key"]: dict(x) for x in p["items"]}
    for k, x in items.items():
        pe = _price_eur(byk[k], fx) if k in byk else None
        if pe:
            x["p_eur"] = round(pe, 6)
    value = p["cash"] + sum(x["units"] * x["p_eur"] for x in items.values())
    trades = []
    if p.get("month") != today[:7]:
        want = [x["key"] for x in ib["items"] if x["key"] in byk and _price_eur(byk[x["key"]], fx)]
        cash = p["cash"]
        for k in [k for k in items if k not in want]:
            x = items.pop(k)
            cash += x["units"] * x["p_eur"]
            trades.append({"day": today, "key": k, "act": "Verkauf", "eur": round(x["units"] * x["p_eur"], 2)})
        each = value * ib.get("share", 1.0) / max(1, ib.get("n") or len(want) or 1)
        for k in want:
            pe = _price_eur(byk[k], fx)
            x = items.get(k)
            if x is None:
                x = items[k] = {"key": k, "units": 0.0, "since": today, "entry_eur": round(pe, 6)}
                trades.append({"day": today, "key": k, "act": "Kauf", "eur": round(each, 2)})
            x["p_eur"] = round(pe, 6)
            cash -= each - x["units"] * pe
            x["units"] = each / pe
        p["cash"], p["month"] = round(cash, 4), today[:7]
    p["items"] = list(items.values())
    value = p["cash"] + sum(x["units"] * x["p_eur"] for x in p["items"])
    p["hist"] = ([h for h in p["hist"] if h[0] != today] + [[today, round(value, 2)]])[-800:]
    p["value"] = round(value, 2)
    p["trades"] = (trades + list(p.get("trades") or []))[:200]
    return p, trades


DEP = "jakob"     # Depot Jakob folgt der KI-Strategie (Jakobs Wunsch vom 30.11.2026), Wachstums-Momentum hat ein eigenes Depot


def held_dep(pf, fx):
    """Gehaltene Titel im Depot Jakob mit Einstand in Euro (Durchschnitt, zum heutigen Wechselkurs). Eine Buchung mit `alias`
    zählt als die Aktie mit diesem Kürzel (wie screen._held)."""
    qty, cost = {}, {}
    txs = sorted((t for t in pf.get("transactions") or [] if (t.get("depot") or "main") == DEP), key=lambda t: str(t.get("date") or ""))
    for t in txs:
        if t.get("type") not in ("buy", "sell"):
            continue
        k = asset_key(t.get("kind"), str(t.get("alias") or t.get("symbol") or "").upper())
        try:
            q, px = float(t.get("qty") or 0), float(t.get("price") or 0)
        except (TypeError, ValueError):
            continue
        if t["type"] == "buy":
            qty[k] = qty.get(k, 0) + q
            cost[k] = cost.get(k, 0) + q * px / (fx.get(t.get("currency") or "EUR") or 1.0)
        elif qty.get(k, 0) > 1e-9:
            cost[k] -= cost[k] / qty[k] * min(q, qty[k])
            qty[k] -= min(q, qty[k])
    return {k: cost[k] for k in qty if qty[k] > 1e-9}


def depot_plan(rows, pf, ans, semis, fg, fx, prev):
    """Depot Jakob nach der KI-Strategie: gehaltene Titel haben Vorrang (wie in der Regel), Betrag = Startbetrag 5.000 €
    (KI_ANS capital, Jakobs Wunsch vom 30.11.2026: noch nicht alles angelegt) oder der Einstand, wenn er größer ist. None ohne Bestand."""
    hd = held_dep(pf, fx)
    if not hd:
        return None
    ib = ideal(rows, set(hd), dict(ans, capital=max(float(ans.get("capital") or BASE_EUR), sum(hd.values()))), semis, fg, (prev.get("ideal") or {}).get("items"))
    return {"id": DEP, "ideal": ib, "rules": rule_words(rows, set(hd), ans, ib), "held": sorted(hd)}


def build(store, pf, out, extra, push, sp, fg=None, semis=None, mfg=None, sectors=None, fx=None, today=None):
    """ki.json schreiben. out = Tagesdaten der verfolgten Titel (daily.json), extra = fetch, sp = Tageskurse des S&P 500,
    fg = Angst und Gier heute, semis = semis_stats, sectors = sector_strength (sonst vom letzten Lauf), fx = Einheiten je Euro."""
    ans = answers()
    sp = sp or []
    today = today or datetime.date.today().isoformat()
    prev = store.get("ki.json") or {}
    if sectors is None:
        sectors = ((prev.get("sectors") or {}).get("list")) or []
    strong, use = {x["name"] for x in sectors if x.get("strong")}, sectors_on(ans)
    rows, alias = [], alias_sources(pf)
    for key, e in list(out.items()) + list(extra.items()):
        kind, sym = key.split(":", 1)
        if kind != "stock" or not e.get("fund") or not (e.get("valuation") or {}).get("rating"):
            continue    # ETFs, ETCs und Titel ohne Kennzahlen bleiben draußen
        if key in alias:
            continue    # Hinterlegungsschein im Depot: zählt als seine Aktie
        r = parts(sym, e, sp)
        r.update(key=key, symbol=sym, name=SHORT.get(sym) or e.get("name") or "", universe=sym in THEME_OF)
        apply_sector(r, sym, strong, use)
        rows.append(r)
    rel_strength(rows)
    for r in rows:
        r["fit"] = fit(r, ans)
        r["pros"], r["cons"] = reasons(r)
    rows.sort(key=lambda r: -(r["fit"] if r["fit"] is not None else -1))
    semis = semis or prev.get("semis") or semis_stats()
    pp = prev.get("paper")
    held = {x["key"] for x in (pp or {}).get("items") or []}
    ib = ideal(rows, held, ans, semis, fg, (prev.get("ideal") or {}).get("items"))
    fx = dict(fx or {})
    pap, trades = paper(pp, rows, ib, fx, today)
    held = {x["key"] for x in pap["items"]}
    words = rule_words(rows, held, ans, ib)
    dep = depot_plan(rows, pf, ans, semis, fg, fx, prev.get("depot") or {})
    doc = {"updated": now_iso(), "start": pap["start"], "list": rows, "semis": semis, "ideal": ib, "rules": words, "paper": pap,
           "fg": {k: v for k, v in (fg or {}).items() if v is not None}, "sectors": {"min": SECTOR_MIN, "list": sectors}, "depot": dep}
    store.put("ki.json", doc)
    names = {r["key"]: SHORT.get(r["symbol"]) or short_name(r["name"]) or r["symbol"] for r in rows}
    old = (prev.get("depot") or {}).get("rules")
    if dep and old is not None:      # Depot Jakob: Wort springt auf Kaufen oder Verkaufen (zum Monatsende)
        for k, w in dep["rules"].items():
            if w in ("Kaufen", "Verkaufen") and old.get(k) != w:
                push(pf, "KI-Strategie: %s" % names.get(k, k.split(":", 1)[-1]),
                     "Depot Jakob: %s zum Monatsende nach der KI-Strategie.\nKeine Anlageberatung." % w)
    if trades and pp:          # Umschichtung zum Monatsende (nicht beim Start)
        nm = lambda act: ", ".join(names.get(t["key"], t["key"].split(":", 1)[1]) for t in trades if t["act"] == act)
        body = "Musterdepot umgeschichtet und gleich gewichtet." + (" Verkauft: %s." % nm("Verkauf") if nm("Verkauf") else "") \
            + (" Gekauft: %s." % nm("Kauf") if nm("Kauf") else "")
        push(pf, "KI-Strategie: Monatsende", body + "\nKeine Anlageberatung.")
    log("KI-Strategie: %d Titel bewertet, %d im Ideal-Depot" % (len(rows), len(ib["items"])))
    return doc


SHORT = {"000660.KS": "SK Hynix", "005930.KS": "Samsung", "TSM": "TSMC", "GOOGL": "Google"}


def short_name(name):
    """Firmenname ohne Zusätze, wie man ihn sagt (grob wie shortName in web/app.js)."""
    n = name or ""
    for _ in range(4):
        n = re.sub(r"[,.]?\s+(Inc\.?|Incorporated|Corporation|Corp\.?|Company|Co\.?|Ltd\.?|Limited|plc|SE|AG|N\.V\.|NV|Holdings?|Holding|Technologies|Technology|Platforms|Group)$", "", n.strip(), flags=re.I)
    return n.strip()


def reasons(r):
    """Was für und was gegen den Titel spricht, in einfachen Worten, nach den Faktoren geordnet."""
    pros, cons = [], []
    c, fl = r["c"], r["flags"]
    side = lambda good, bad: pros if good else cons if bad else []
    if c["theme"] >= 0.9:
        pros.append("Kernthema: " + r["theme"])
    if r.get("r12") is not None or r.get("r6") is not None:
        rr = r["r12"] if r.get("r12") is not None else r["r6"]
        side(rr >= 15, rr <= -15).append("Kursstärke: %+.0f %% gegenüber dem S&P 500 in %s" % (rr, "12 Monaten ohne den letzten" if r.get("r12") is not None else "6 Monaten"))
    m = r.get("mom") or {}
    if m.get("state") == "on":
        pros.insert(0, "Momentum-Signal an%s: Aufwärtstrend, nahe am Jahreshoch, stärker als der S&P 500" % (
            " seit %d Handelstagen" % m["since"] if m.get("since", 0) < 60 else ""))
    elif m.get("state") == "down":
        cons.append("Momentum-Signal aus: Kurs unter der 200-Tage-Linie, %.0f %% unter dem Jahreshoch" % -(m.get("from_high") or 0))
    elif m.get("state") == "fade":
        cons.append("Momentum lässt nach: Kurs unter die 50-Tage-Linie gefallen")
    if c["rs"] >= 0.75:
        pros.append("relativ stark: besser als %.0f %% der KI- und Halbleitertitel in 6 Monaten" % (c["rs"] * 100))
    elif c["rs"] <= 0.25 and r.get("m6") is not None:
        cons.append("relativ schwach: hinter %.0f %% der KI- und Halbleitertitel in 6 Monaten" % ((1 - c["rs"]) * 100))
    if r.get("est90") is not None:
        side(r["est90"] >= 5, r["est90"] <= -5).append("Gewinnschätzung in 90 Tagen %+.0f %%" % r["est90"])
    if r.get("beats") and r.get("surprise") is not None:
        b, n = r["beats"]
        side(b >= n - 1 and r["surprise"] > 3, b <= n / 2.0).append("Erwartungen %d von %d Mal übertroffen, im Schnitt %+.0f %%" % (b, n, r["surprise"]))
    if r.get("rev_g") is not None:
        side(r["rev_g"] >= 20, r["rev_g"] < 5).append("Umsatz %+.0f %% zum Vorjahr" % r["rev_g"]
                                                      + ({"schneller": ", Wachstum beschleunigt sich", "langsamer": ", Wachstum lässt nach"}.get(r.get("accel"), "")))
    if r.get("op_margin") is not None:
        side(r["op_margin"] >= 0.3, r["op_margin"] < 0.05).append("Betriebsmarge %.0f %%" % (r["op_margin"] * 100))
    if r.get("ev") is not None and r.get("asym") is not None:
        ratio = "Kurs unter dem tiefsten Analystenziel" if r.get("down") is not None and r["down"] >= 0 else \
            "Chance zu Risiko %s : 1" % (("%.1f" % r["asym"]).replace(".", ",") if r["asym"] < 10 else "über 10")
        side(r["ev"] >= 20 and r["asym"] >= 2, r["ev"] < 0 or r["asym"] < 0.8).append(
            "Erwartungswert %+.0f %%, %s (Spanne der Analystenziele)" % (r["ev"], ratio))
    if r.get("implied") is not None and r.get("expected") is not None:
        d = r["expected"] - r["implied"]
        side(d >= 3, d <= -10).append("Kurs setzt %+.0f %% Gewinnwachstum pro Jahr voraus, erwartet werden %+.0f %%" % (r["implied"], r["expected"]))
    if r.get("plan_ok") in ("ja", "nein"):
        side(r["plan_ok"] == "ja", True).append("Plan der Firma laut Recherche " + ("realistisch" if r["plan_ok"] == "ja" else "kaum realistisch"))
    if fl["pricey"]:
        cons.append("sehr teuer: Sicherheitsnetz Bewertung greift")
    if fl["spec"]:
        cons.append("spekulativ: klein oder noch ohne Gewinn")
    if fl["def"]:
        cons.append("eher defensiv: wenig Wachstum")
    if (r.get("vol") or 0) > 60:
        cons.append("schwankt stark (%.0f %% pro Jahr)" % r["vol"])
    return pros[:6], cons[:4]
