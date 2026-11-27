"""
Free NSE price alerts -> Telegram.

Modes:
  python tracker.py live   # 9:15 se 9:50 tak opening-range triggers check karta hai
  python tracker.py eod    # 3:30 ke baad paper trades ka summary bhejta hai
  python tracker.py test   # Telegram test message + abhi ke prices

Data: Yahoo Finance ka public chart endpoint (free, koi key nahi).
"""

import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone

import requests

IST = timezone(timedelta(hours=5, minutes=30))
BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}

# Rules (brief wale hi)
GAP_CANCEL_PCT = 2.0     # bias ke against 2% se zyada gap = cancel
CHASE_LIMIT_PCT = 1.5    # trigger se 1.5% aage nikal gaya = late, alert nahi
MAX_SL_PCT = 1.0         # SL max 1% entry se
STALE_MIN = 10           # price 10 min se purana = alert nahi
LOOP_SECONDS = 60


# ---------------- helpers ----------------

def now_ist():
    return datetime.now(IST)


def at(h, m):
    n = now_ist()
    return n.replace(hour=h, minute=m, second=0, microsecond=0)


def send(text):
    print("[TELEGRAM]", text.replace("\n", " | "))
    if not BOT_TOKEN or not CHAT_ID:
        print("  (token/chat id set nahi, sirf print kiya)")
        return
    try:
        requests.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
            json={"chat_id": CHAT_ID, "text": text},
            timeout=15,
        )
    except Exception as e:
        print("Telegram error:", e)


def fetch(symbol):
    """Yahoo 1-minute candles for today. symbol: NSE symbol (DLF) ya index (^NSEI)."""
    ysym = symbol if symbol.startswith("^") else f"{symbol}.NS"
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ysym}"
    r = requests.get(url, params={"interval": "1m", "range": "1d"}, headers=HEADERS, timeout=15)
    r.raise_for_status()
    res = r.json()["chart"]["result"][0]
    meta = res["meta"]
    q = res["indicators"]["quote"][0]
    candles = []
    for i, ts in enumerate(res.get("timestamp") or []):
        o, h, l, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
        if None in (o, h, l, c):
            continue
        candles.append({"t": datetime.fromtimestamp(ts, IST), "o": o, "h": h, "l": l, "c": c})
    return {
        "price": meta.get("regularMarketPrice"),
        "time": datetime.fromtimestamp(meta.get("regularMarketTime", 0), IST),
        "prev_close": meta.get("chartPreviousClose") or meta.get("previousClose"),
        "candles": candles,
    }


def opening_range(candles):
    """9:15 se 9:29 ki candles ka high/low."""
    orc = [c for c in candles if c["t"].hour == 9 and 15 <= c["t"].minute < 30]
    if not orc:
        return None
    return {"high": max(c["h"] for c in orc), "low": min(c["l"] for c in orc), "open": orc[0]["o"]}


def levels(bias, entry, orr):
    if bias == "BUY":
        sl = max(orr["low"], entry * (1 - MAX_SL_PCT / 100))
        risk = entry - sl
        return sl, entry + 1.5 * risk, entry + 2.5 * risk
    sl = min(orr["high"], entry * (1 + MAX_SL_PCT / 100))
    risk = sl - entry
    return sl, entry - 1.5 * risk, entry - 2.5 * risk


def load_watchlist():
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "watchlist.json")) as f:
        return json.load(f)


# ---------------- core check (pure logic, testable) ----------------

def check_stock(item, data, nifty_chg, state, now):
    """Returns alert text or None. state dict me cancelled/alerted track hota hai."""
    sym, bias = item["symbol"], item["bias"].upper()
    if sym in state["done"]:
        return None
    orr = opening_range(data["candles"])
    prev = data["prev_close"]
    price, ptime = data["price"], data["time"]
    if not orr or not prev or not price:
        return None

    # Gap cancel
    gap = (orr["open"] - prev) / prev * 100
    if (bias == "BUY" and gap < -GAP_CANCEL_PCT) or (bias == "SELL" and gap > GAP_CANCEL_PCT):
        state["done"].add(sym)
        return f"{sym} CANCEL: {gap:+.1f}% gap bias ke against."

    if now < at(9, 30):
        return None
    if (now - ptime) > timedelta(minutes=STALE_MIN):
        return None  # purana price, alert nahi

    if bias == "BUY":
        trig = orr["high"]
        hit = price > trig and price > prev
        too_late = price > trig * (1 + CHASE_LIMIT_PCT / 100)
        nifty_against = nifty_chg is not None and nifty_chg < -0.7
    else:
        trig = orr["low"]
        hit = price < trig and price < prev
        too_late = price < trig * (1 - CHASE_LIMIT_PCT / 100)
        nifty_against = nifty_chg is not None and nifty_chg > 0.7

    if not hit:
        return None
    if too_late:
        state["done"].add(sym)
        return f"{sym}: trigger ho chuka, lekin price {CHASE_LIMIT_PCT}% se zyada aage nikal gaya. Chase mat karo."
    if nifty_against:
        return None

    sl, t1, t2 = levels(bias, price, orr)
    state["done"].add(sym)
    state["triggered"].append(sym)
    action = "BUY" if bias == "BUY" else "SELL-SHORT"
    return (
        f"{action} {sym} @ {price:.2f}\n"
        f"SL: {sl:.2f} | T1: {t1:.2f} | T2: {t2:.2f}\n"
        f"OR: {orr['low']:.2f} - {orr['high']:.2f} | Prev close: {prev:.2f}\n"
        f"Price time: {ptime:%H:%M} | Broker app pe live price check karke hi order lagao."
    )


# ---------------- modes ----------------

def summarize(sym, d):
    """Ek stock ka compact snapshot (Claude ke padhne ke liye)."""
    today = [c for c in d["candles"] if c["t"].date() == now_ist().date()]
    orr = opening_range(today)
    out = {
        "price": round(d["price"], 2) if d["price"] else None,
        "price_time": d["time"].strftime("%H:%M:%S"),
        "prev_close": round(d["prev_close"], 2) if d["prev_close"] else None,
        "chg_pct": round((d["price"] - d["prev_close"]) / d["prev_close"] * 100, 2) if d["price"] and d["prev_close"] else None,
    }
    if today:
        out.update(
            day_open=round(today[0]["o"], 2),
            day_high=round(max(c["h"] for c in today), 2),
            day_low=round(min(c["l"] for c in today), 2),
        )
    if orr:
        out.update(or_high=round(orr["high"], 2), or_low=round(orr["low"], 2))
    return out


def snapshot(symbols, extra=None):
    """Saare symbols ka live data live/<date>/<HHMM>.json + live/latest.json mein save karke push."""
    now = now_ist()
    snap = {"taken_at": now.strftime("%Y-%m-%d %H:%M:%S IST"), "stocks": {}}
    for s in symbols:
        try:
            snap["stocks"][s] = summarize(s, fetch(s))
        except Exception as e:
            snap["stocks"][s] = {"error": str(e)[:120]}
    if extra:
        snap.update(extra)
    base = os.path.join(os.path.dirname(os.path.abspath(__file__)), "live")
    day_dir = os.path.join(base, now.strftime("%Y-%m-%d"))
    os.makedirs(day_dir, exist_ok=True)
    for path in (os.path.join(day_dir, now.strftime("%H%M") + ".json"), os.path.join(base, "latest.json")):
        with open(path, "w") as f:
            json.dump(snap, f, indent=1)
    git_push(f"prices {now:%H:%M}")
    return snap


def git_push(msg):
    if not os.environ.get("GITHUB_ACTIONS"):
        return  # local run pe push nahi
    os.system(
        'git add live && git commit -qm "%s" && '
        "(git push -q || (git pull -q --rebase && git push -q))" % msg
    )


UNIVERSE_TIMES = {"0920", "0931", "0938", "0945"}
NIFTY500_URLS = [
    "https://archives.nseindia.com/content/indices/ind_nifty500list.csv",
    "https://niftyindices.com/IndexConstituent/ind_nifty500list.csv",
]


def nifty500_symbols():
    """Nifty 500 list: pehle repo ki nifty500.csv, phir NSE se download, phir watchlist.json ka 'universe'."""
    local = os.path.join(os.path.dirname(os.path.abspath(__file__)), "nifty500.csv")
    if os.path.exists(local):
        with open(local) as f:
            lines = f.read().strip().splitlines()
        head = [h.strip().lower() for h in lines[0].split(",")]
        if "symbol" in head:
            i = head.index("symbol")
            syms = [ln.split(",")[i].strip() for ln in lines[1:] if ln.strip()]
            if syms:
                return syms
    for url in NIFTY500_URLS:
        try:
            r = requests.get(url, headers=HEADERS, timeout=20)
            r.raise_for_status()
            lines = r.text.strip().splitlines()
            head = [h.strip().lower() for h in lines[0].split(",")]
            i = head.index("symbol")
            syms = [ln.split(",")[i].strip() for ln in lines[1:] if ln.strip()]
            if len(syms) > 400:
                return syms
        except Exception as e:
            print("Nifty500 list error:", url, e)
    return load_watchlist().get("universe", [])


def candles_5m(candles):
    """Aaj ki 1-min candles ko 5-min mein compress: [HHMM, open, high, low, close]."""
    today = [c for c in candles if c["t"].date() == now_ist().date()]
    out, cur = [], None
    for c in today:
        key = c["t"].strftime("%H") + "%02d" % (c["t"].minute // 5 * 5)
        if cur is None or cur[0] != key:
            if cur:
                out.append(cur)
            cur = [key, round(c["o"], 2), round(c["h"], 2), round(c["l"], 2), round(c["c"], 2)]
        else:
            cur[2] = max(cur[2], round(c["h"], 2))
            cur[3] = min(cur[3], round(c["l"], 2))
            cur[4] = round(c["c"], 2)
    if cur:
        out.append(cur)
    return out


def fetch_many(symbols, workers=8, candle_dir=None):
    """Parallel fetch with retry on rate-limit. candle_dir diya toh har stock ki 5-min candles bhi save."""
    from concurrent.futures import ThreadPoolExecutor

    def one(s):
        for attempt in range(3):
            try:
                d = fetch(s)
                if candle_dir:
                    fname = s.replace("^", "IDX_").replace("&", "_") + ".json"
                    with open(os.path.join(candle_dir, fname), "w") as f:
                        json.dump({"symbol": s, "prev_close": d["prev_close"], "c5": candles_5m(d["candles"])}, f, separators=(",", ":"))
                return s, summarize(s, d)
            except requests.HTTPError as e:
                if e.response is not None and e.response.status_code == 429:
                    time.sleep(3 * (attempt + 1))
                    continue
                return s, {"error": str(e)[:80]}
            except Exception as e:
                return s, {"error": str(e)[:80]}
        return s, {"error": "rate limited"}

    with ThreadPoolExecutor(max_workers=workers) as ex:
        return dict(ex.map(one, symbols))


def universe_snapshot(symbols, label):
    now = now_ist()
    candle_dir = None
    if label == "eod":
        candle_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "live", now.strftime("%Y-%m-%d"), "candles")
        os.makedirs(candle_dir, exist_ok=True)
    data = fetch_many(symbols, candle_dir=candle_dir)
    ok = sum(1 for v in data.values() if "error" not in v)
    snap = {"taken_at": now.strftime("%Y-%m-%d %H:%M:%S IST"), "count": len(symbols), "ok": ok, "stocks": data}
    base = os.path.join(os.path.dirname(os.path.abspath(__file__)), "live")
    day_dir = os.path.join(base, now.strftime("%Y-%m-%d"))
    os.makedirs(day_dir, exist_ok=True)
    for path in (os.path.join(day_dir, f"universe_{label}.json"), os.path.join(base, "universe.json")):
        with open(path, "w") as f:
            json.dump(snap, f, separators=(",", ":"))
    git_push(f"universe {label} ({ok}/{len(symbols)})")
    print(f"Universe {label}: {ok}/{len(symbols)} ok")


def all_symbols():
    data = load_watchlist()
    syms = ["^NSEI", "^NSEBANK"]
    syms += [i["symbol"] for i in data.get("intraday", [])]
    syms += [p["symbol"] for p in data.get("paper", [])]
    syms += data.get("track", [])
    return list(dict.fromkeys(syms))


def run_live():
    wl = load_watchlist()["intraday"]
    state = {"done": set(), "triggered": []}
    end = at(9, 50)

    while now_ist() < at(9, 16):
        time.sleep(20)

    # Holiday / market-closed check: aaj ki candles nahi hain toh chup-chaap exit
    try:
        nifty = fetch("^NSEI")
        if not nifty["candles"] or nifty["candles"][-1]["t"].date() != now_ist().date():
            print("Aaj market data nahi mila (holiday?). Exit.")
            return
    except Exception as e:
        print("Nifty fetch error:", e)

    if wl:
        send("Live tracking shuru. Watchlist: " + ", ".join(f"{i['symbol']} ({i['bias']})" for i in wl))

    syms = all_symbols()
    universe = nifty500_symbols()
    done_universe = set()
    while now_ist() < end:
        now = now_ist()
        snap = snapshot(syms, {"triggered": state["triggered"]})
        label = now.strftime("%H%M")
        due = [t for t in UNIVERSE_TIMES if t <= label and t not in done_universe]
        if universe and due:
            done_universe.update(due)
            universe_snapshot(universe, label)
        n = snap["stocks"].get("^NSEI", {})
        nifty_chg = n.get("chg_pct")
        for item in wl:
            try:
                msg = check_stock(item, fetch(item["symbol"]), nifty_chg, state, now)
                if msg:
                    send(msg)
            except Exception as e:
                print(item["symbol"], "error:", e)
        time.sleep(max(5, LOOP_SECONDS - (now_ist() - now).seconds))

    if not wl:
        return
    if state["triggered"]:
        send("9:45 status: triggered = " + ", ".join(state["triggered"]) + ". Ab naya trade nahi. SL follow karo, 3:15 tak square off.")
    else:
        send("Aaj 9:45 tak koi clean trigger nahi aaya. No trade bhi ek decision hai.")


def run_eod():
    data = load_watchlist()
    lines = []
    try:
        n = fetch("^NSEI")
        lines.append(f"Nifty close: {n['price']:.2f} ({(n['price']-n['prev_close'])/n['prev_close']*100:+.2f}%)")
    except Exception:
        pass
    for p in data.get("paper", []):
        try:
            d = fetch(p["symbol"])
            price = d["price"]
            day_low = min((c["l"] for c in d["candles"]), default=price)
            day_high = max((c["h"] for c in d["candles"]), default=price)
            pnl = (price - p["entry"]) * p["qty"]
            pct = (price - p["entry"]) / p["entry"] * 100
            status = ""
            if day_low <= p["sl"]:
                status = " | STOP-LOSS HIT! Paper pe exit karo."
            elif day_high >= p["target"]:
                status = " | TARGET HIT!"
            lines.append(
                f"[PAPER] {p['symbol']}: {price:.2f} vs entry {p['entry']:.2f} = {pct:+.2f}% (Rs {pnl:+.0f}){status}"
            )
        except Exception as e:
            lines.append(f"[PAPER] {p['symbol']}: data nahi mila ({e})")
    snapshot(all_symbols(), {"type": "eod"})
    u = list(dict.fromkeys(all_symbols() + nifty500_symbols()))
    universe_snapshot(u, "eod")
    if lines:
        send("Market close summary\n" + "\n".join(lines))


def run_test():
    send("Test: Market alerts bot kaam kar raha hai.")
    for sym in ["^NSEI"] + [i["symbol"] for i in load_watchlist()["intraday"]]:
        try:
            d = fetch(sym)
            print(f"{sym}: {d['price']} @ {d['time']:%d %b %H:%M} | prev close {d['prev_close']} | candles {len(d['candles'])}")
        except Exception as e:
            print(sym, "error:", e)


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "test"
    {"live": run_live, "eod": run_eod, "test": run_test}[mode]()
