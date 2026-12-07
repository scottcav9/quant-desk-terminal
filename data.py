"""READ-ONLY data layer for the CAV paper-desk terminal.

Only ever opens desk files for reading (sqlite via mode=ro). The only network
calls are light public Gemini pubticker fetches (fast desk marks), done by the caller.
Nothing here writes to, or imports code from, either desk.
"""
from __future__ import annotations
import json, os, re, sqlite3, time, urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
    ET = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    ET = timezone(timedelta(hours=-5))

# Default: bundled fake example ledgers in ./examples (see examples/README.md).
# Set QUANT_DESK to a paper-desk tree to read live simulated ledgers instead.
# Expected layout: $QUANT_DESK/crypto-fast/data and $QUANT_DESK/solana-meme-paper/data
_ROOT = Path(__file__).resolve().parent
QD = Path(os.environ.get("QUANT_DESK", _ROOT / "examples"))
FAST = QD / "crypto-fast"
MEME = QD / "solana-meme-paper"
STALE_S = 600

_ET_RE = re.compile(r"(\d{4}-\d{2}-\d{2}) (\d{1,2}):(\d{2})(?::(\d{2}))? ([AP]M)")


def parse_et(s):
    """'2026-12-06 01:24:49 PM ET' -> aware datetime (ET) or None."""
    m = _ET_RE.search(s or "")
    if not m:
        return None
    d, h, mi, se, ap = m.groups()
    h = int(h) % 12 + (12 if ap == "PM" else 0)
    y, mo, da = map(int, d.split("-"))
    return datetime(y, mo, da, h, int(mi), int(se or 0), tzinfo=ET)


def now_et():
    return datetime.now(ET)


def fmt_t(dt, secs=True):
    return dt.astimezone(ET).strftime("%H:%M:%S" if secs else "%H:%M") if dt else "--:--"


def tail_text(path: Path, nbytes=400_000):
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - nbytes))
            data = f.read()
        txt = data.decode("utf-8", "replace")
        if size > nbytes:
            txt = txt.split("\n", 1)[-1]
        return txt
    except OSError:
        return ""


def jsonl_tail(path: Path, nbytes=400_000):
    out = []
    for l in tail_text(path, nbytes).splitlines():
        l = l.strip()
        if not l:
            continue
        try:
            out.append(json.loads(l))
        except Exception:
            pass
    return out


def jload(path: Path, default=None):
    try:
        return json.loads(path.read_text())
    except Exception:
        return default


def pid_status(pidfile: Path):
    """(pid or None, alive bool). Uses /proc only (no signals sent)."""
    try:
        pid = int(pidfile.read_text().strip())
    except Exception:
        return None, False
    try:
        cmd = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode()
        return pid, "loop.sh" in cmd
    except OSError:
        return pid, False


def spark(vals, width):
    bars = "▁▂▃▄▅▆▇█"
    if not vals:
        return ""
    if len(vals) > width:
        step = len(vals) / width
        vals = [vals[int(i * step)] for i in range(width)]
    lo, hi = min(vals), max(vals)
    if hi - lo < 1e-9:
        return bars[3] * len(vals)
    return "".join(bars[min(7, int((v - lo) / (hi - lo) * 7.999))] for v in vals)


def fp(x, nd=None):
    """price formatter that copes with PEPE-sized numbers."""
    if x is None:
        return "-"
    x = float(x)
    if nd is not None:
        return f"{x:.{nd}f}"
    ax = abs(x)
    if ax >= 100:
        return f"{x:,.2f}"
    if ax >= 1:
        return f"{x:.4f}"
    if ax >= 0.01:
        return f"{x:.5f}"
    return f"{x:.4g}" if ax >= 1e-3 else f"{x:.3e}".replace("e-0", "e-")


# --------------------------------------------------------------------------- fast desk
_PASS_HDR = re.compile(r"^=== (\d{4}-\d{2}-\d{2} \d{1,2}:\d{2}:\d{2} [AP]M) ET ===")
_EQ = re.compile(r"Equity \$([\d,.]+)\s+cash \$([\d,.]+)\s+kill switch: (.*)")
_SYM = re.compile(r"^\s{2}([A-Z0-9]{2,6})\s+(HOLDING|no setup:|BUY signal:|SKIP|BLOCKED)(.*)")


def parse_fast_log(text):
    """-> list of passes: {ts, equity, cash, kill, lines[], syms[]}"""
    passes, cur = [], None
    for line in text.splitlines():
        m = _PASS_HDR.match(line)
        if m:
            cur = {"ts": parse_et(m.group(1) + " ET"), "equity": None, "cash": None,
                   "kill": None, "lines": [], "syms": [], "err": []}
            passes.append(cur)
            continue
        if cur is None:
            continue
        m = _EQ.search(line)
        if m:
            cur["equity"] = float(m.group(1).replace(",", ""))
            cur["cash"] = float(m.group(2).replace(",", ""))
            cur["kill"] = m.group(3).strip()
            continue
        m = _SYM.match(line)
        if m:
            cur["syms"].append((m.group(1), m.group(2).rstrip(":"), m.group(3).strip(), line.strip()))
        if "rror" in line or "Traceback" in line:
            cur["err"].append(line.strip())
        cur["lines"].append(line.rstrip())
    return passes


_PRIO = {"TAKEN": 0, "SKIPPED": 0, "RUG-FAIL": 0, "PASSED": 0, "FILTERED": 1, "EXPIRED": 1, "HOLDING": 2}


def _feed_key(r):
    ts = r["ts"].timestamp() if r["ts"] else 0
    return (-ts, _PRIO.get(r["st"], 1))


def fast_trades():
    rows = []
    for l in (FAST / "data" / "trades.jsonl").read_text().splitlines() if (FAST / "data" / "trades.jsonl").exists() else []:
        try:
            rows.append(json.loads(l))
        except Exception:
            pass
    return rows


def pair_closed(trades):
    """Match each sell to the latest earlier buy of the same symbol -> closed trade rows."""
    open_buys, closed = {}, []
    for t in trades:
        s = t["symbol"]
        if t["side"] == "buy":
            open_buys.setdefault(s, []).append(t)
        else:
            b = open_buys.get(s, []).pop(0) if open_buys.get(s) else None
            fee = float(t.get("fee_usd", 0)) + (float(b.get("fee_usd", 0)) if b else 0)
            closed.append({
                "sym": s, "entry": float(b["price"]) if b else None,
                "exit": float(t["price"]), "alloc": float(b["notional_usd"]) if b else None,
                "pnl": float(t.get("realized_pnl_usd", 0)), "fees": fee,
                "slip": max(float(t.get("slippage_vs_mid", 0) or 0),
                            float(b.get("slippage_vs_mid", 0) or 0) if b else 0),
                "why": t.get("reason_code", ""), "ts": parse_et(t.get("ts_et")),
            })
    return closed


def fetch_fast_prices(symbols, timeout=5):
    """Light public Gemini pubticker (last) for held symbols. Returns {SYM: price}."""
    out = {}
    for s in symbols:
        try:
            req = urllib.request.Request(f"https://api.gemini.com/v1/pubticker/{s.lower()}usd",
                                         headers={"User-Agent": "cav-terminal/1.0"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                out[s] = float(json.loads(r.read())["last"])
        except Exception:
            pass
    return out


def load_fast(live_prices=None, price_ts=None):
    d = FAST / "data"
    led = jload(d / "ledger.json", {}) or {}
    cfg = led.get("config", {})
    start = float(led.get("starting_cash", 5000))
    cash = float(led.get("cash", 0))
    pid, alive = pid_status(d / "loop.pid")
    text = tail_text(d / "loop.log", 600_000)
    passes = parse_fast_log(text)
    last = passes[-1] if passes else None
    last_ts = last["ts"] if last else None
    age = (now_et() - last_ts).total_seconds() if last_ts else None
    stale = age is None or age > STALE_S

    # equity curve since the $5,000 rescale
    resc = None
    for e in jsonl_tail(d / "events.jsonl", 2_000_000):
        if e.get("kind") == "RESCALE":
            resc = parse_et(e.get("ts_et"))
    curve = [(p["ts"], p["equity"]) for p in passes if p["equity"] and p["ts"] and (not resc or p["ts"] >= resc)]

    # positions
    last_syms = {s[0]: s for s in (last["syms"] if last else [])}
    live_prices = live_prices or {}
    positions, mv = [], 0.0
    for sym, p in (led.get("positions") or {}).items():
        qty, entry = float(p["qty"]), float(p["entry_px"])
        px, src = None, "-"
        if sym in live_prices:
            px, src = live_prices[sym], "live"
        elif sym in last_syms:
            m = re.search(r"last ([\d.eE+-]+)", last_syms[sym][2])
            if m:
                px, src = float(m.group(1)), "log"
        if px is None:
            px = entry
        mv += qty * px
        positions.append({"sym": sym, "side": "LONG", "entry": entry, "qty": qty, "cost": float(p["cost_basis"]),
                          "px": px, "src": src, "upnl": qty * px - float(p["cost_basis"]),
                          "pct": (px / entry - 1) * 100,
                          "sl": entry * (1 - float(cfg.get("stop_loss_pct", 0.025))),
                          "tp": entry * (1 + float(cfg.get("take_profit_pct", 0.05))),
                          "opened": p.get("opened_utc"), "px_src": src})
    equity = cash + mv if led else (last["equity"] if last else start)
    if not live_prices and last and last["equity"]:
        equity = last["equity"]  # until first live mark arrives, trust desk's own number
    pnl = equity - start
    daily = led.get("daily_state") or {}
    day_start = float(daily.get("start_equity", start)) if daily else start

    trades = fast_trades()
    closed = pair_closed(trades)
    today = now_et().date()
    # session stats = today ET
    analyzed = filtered = 0
    for p in passes:
        if p["ts"] and p["ts"].date() == today:
            for s in p["syms"]:
                if s[1] in ("no setup", "BUY signal", "SKIP", "BLOCKED"):
                    analyzed += 1
                    if s[1] == "no setup":
                        filtered += 1
    decisions = jsonl_tail(d / "decisions.jsonl", 2_000_000)
    dec_today = [x for x in decisions if (parse_et(x.get("ts_et")) or now_et()).date() == today]
    passed = len(dec_today)
    executed = sum(1 for t in trades if t["side"] == "buy" and (parse_et(t.get("ts_et")) or now_et()).date() == today)
    wins = sum(1 for c in closed if c["pnl"] > 0)
    losses = sum(1 for c in closed if c["pnl"] <= 0)

    # scanner feed
    feed = []
    for x in decisions:
        feed.append({"ts": parse_et(x.get("ts_et")), "sym": x.get("symbol"),
                     "st": "TAKEN" if x.get("ok") else "SKIPPED", "why": x.get("reason", "")})
    if last:
        for s in last["syms"]:
            st = {"no setup": "FILTERED", "HOLDING": "HOLDING"}.get(s[1], s[1])
            if s[1] in ("BUY signal",):
                continue
            feed.append({"ts": last["ts"], "sym": s[0], "st": st, "why": s[2].lstrip(": ").strip()})
    feed.sort(key=_feed_key)

    # gate checks of latest decision (stand-in for 'rug' panel)
    gates = decisions[-1] if decisions else None

    # decision log
    log = []
    for p in passes[-40:]:
        if not p["ts"]:
            continue
        n_hold = sum(1 for s in p["syms"] if s[1] == "HOLDING")
        n_ns = sum(1 for s in p["syms"] if s[1] == "no setup")
        n_buy = sum(1 for s in p["syms"] if s[1] == "BUY signal")
        fills = [l.strip() for l in p["lines"] if "FILL (SIMULATED)" in l]
        sells = [s for s in p["syms"] if "SELL" in s[3]]
        txt = f"pass eq ${p['equity']:.2f} cash ${p['cash']:.2f} kill={p['kill']} | hold {n_hold} nosetup {n_ns} buy-signals {n_buy}" if p["equity"] else "pass (no equity line)"
        log.append((p["ts"], "info", txt))
        for s in p["syms"]:
            if s[1] == "BUY signal" or "SELL" in s[3]:
                log.append((p["ts"], "buy" if s[1] == "BUY signal" else "sell", f"{s[0]} {s[3][len(s[0]):].strip()[:200]}"))
        for f in fills:
            log.append((p["ts"], "fill", f.replace("FILL (SIMULATED) ", "")[:220]))
        for e in p["err"][:2]:
            log.append((p["ts"], "err", e[:200]))
        for l in p["lines"]:
            if "BLOCKED" in l or "Gate blocked" in l or "kill switch: " in l and "CLEAR" not in l:
                log.append((p["ts"], "warn", l.strip()[:200]))
    log.sort(key=lambda r: r[0])

    return {
        "key": "fast", "name": "CRYPTO FAST (altcoin breakout)", "short": "FAST",
        "start": start, "equity": equity, "pnl": pnl, "pnl_pct": pnl / start * 100,
        "day_pnl": equity - day_start, "cash": cash, "mv": mv,
        "realized": float(led.get("realized_pnl", 0)), "fees": float(led.get("fees_paid", 0)),
        "trade_count": led.get("trade_count"), "kill": last["kill"] if last else "?",
        "pid": pid, "alive": alive, "last_ts": last_ts, "age": age, "stale": stale,
        "price_ts": price_ts, "curve": curve, "positions": positions, "closed": closed[-12:][::-1],
        "feed": feed[:60], "gates": gates, "rug": None, "log": log[-120:],
        "stats": {"analyzed": analyzed, "filtered": filtered, "passed": passed, "executed": executed,
                  "wins": wins, "losses": losses, "scope": "today ET; W/L all-time"},
        "cfg": f"stop -{float(cfg.get('stop_loss_pct', .025))*100:.1f}% / TP +{float(cfg.get('take_profit_pct', .05))*100:.1f}% / {cfg.get('max_hold_hours', 24)}h max hold",
    }


# --------------------------------------------------------------------------- meme desk
def meme_db(sql, args=()):
    try:
        c = sqlite3.connect(f"file:{MEME / 'data' / 'ledger.db'}?mode=ro", uri=True, timeout=1.5)
        c.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in c.execute(sql, args).fetchall()]
        finally:
            c.close()
    except Exception:
        return []


def short_filters(filters):
    fails = [k for k, v in (filters or {}).items() if str(v).startswith("FAIL")]
    passes = [k for k, v in (filters or {}).items() if str(v).startswith("pass")]
    return passes, fails


def load_meme():
    d = MEME / "data"
    cfg = jload(MEME / "config.json", {}) or {}
    start = float(cfg.get("start_cash_usd", 5000))
    pid, alive = pid_status(d / "loop.pid")
    text = tail_text(d / "loop.log", 300_000)
    hdrs = re.findall(r"^=== (\d{4}-\d{2}-\d{2} \d{1,2}:\d{2}:\d{2} [AP]M) ET", text, re.M)
    last_ts = parse_et(hdrs[-1] + " ET") if hdrs else None
    age = (now_et() - last_ts).total_seconds() if last_ts else None
    stale = age is None or age > STALE_S
    eqm = re.findall(r"^equity \$([\d,.]+) \| cash \$([\d,.]+) \| open (\d+) \| kill switches: ([^|]*)", text, re.M)
    cash = start
    kill = "?"
    if eqm:
        e = eqm[-1]
        cash, kill = float(e[1].replace(",", "")), e[3].strip()
    eqrows = meme_db("select ts,equity,cash from equity order by ts desc limit 600")[::-1]
    curve = [(datetime.fromtimestamp(r["ts"], ET), r["equity"]) for r in eqrows]
    equity = eqrows[-1]["equity"] if eqrows else (float(eqm[-1][0].replace(",", "")) if eqm else start)
    if eqm and not eqrows:
        equity = float(eqm[-1][0].replace(",", ""))
    pnl = equity - start
    cfgx = cfg.get("exits", {})

    open_p = meme_db("select * from positions where closed_at is null")
    positions = []
    for p in open_p:
        left = (p["tokens_left"] if p["tokens_left"] is not None else p["tokens"])
        px = p["last_price"] or p["entry_price"]
        cost = p["cost_usd"] * (left / p["tokens"] if p["tokens"] else 1)
        positions.append({"sym": p["symbol"], "side": "LONG", "entry": p["entry_price"], "qty": left, "cost": p["cost_usd"],
                          "px": px, "src": "desk", "upnl": left * px - cost, "pct": (px / p["entry_price"] - 1) * 100,
                          "sl": p["entry_price"] * (1 - cfgx.get("stop_pct", 25) / 100),
                          "tp": p["entry_price"] * cfgx.get("tp_multiple", 2.0), "opened": None, "px_src": "desk"})
    cl = meme_db("select * from positions where closed_at is not null order by closed_at desc limit 12")
    closed = [{"sym": r["symbol"], "entry": r["entry_price"], "exit": (r["proceeds_usd"] / r["tokens"]) if r["tokens"] else None,
               "alloc": r["cost_usd"], "pnl": r["pnl_usd"] or 0.0, "fees": r["fees_usd"] or 0.0,
               "slip": (r["slippage_usd"] or 0.0) / r["cost_usd"] if r["cost_usd"] else 0.0,
               "slip_usd": r["slippage_usd"] or 0.0, "why": r["exit_reason"],
               "ts": datetime.fromtimestamp(r["closed_at"], ET)} for r in cl]
    allc = meme_db("select pnl_usd from positions where closed_at is not null")
    wins = sum(1 for r in allc if (r["pnl_usd"] or 0) > 0)
    losses = sum(1 for r in allc if (r["pnl_usd"] or 0) <= 0)
    fills_today = meme_db("select count(*) n from fills where side='buy' and ts>=?", (datetime.now(ET).replace(hour=0, minute=0, second=0).timestamp(),))
    executed = fills_today[0]["n"] if fills_today else 0
    n_fills = (meme_db("select count(*) n from fills") or [{"n": 0}])[0]["n"]

    today = now_et().date()
    rej = jsonl_tail(d / "rejections.jsonl", 1_500_000)
    scan = jsonl_tail(d / "scan.jsonl", 500_000)
    decisions = jsonl_tail(d / "decisions.jsonl", 500_000)
    rej_t = [r for r in rej if (parse_et(r.get("ts_et")) or now_et()).date() == today]
    scan_t = [r for r in scan if (parse_et(r.get("ts_et")) or now_et()).date() == today]
    filtered = sum(1 for r in rej_t if r["stage"] in ("prefilter", "rug_filters", "expired"))
    passed_gate = sum(1 for r in rej_t if r["stage"] == "regime") + sum(1 for x in decisions if (parse_et(x.get("ts_et")) or now_et()).date() == today)
    n_rug = sum(1 for r in rej_t if r["stage"] in ("rug_filters", "regime"))
    analyzed = len({r.get("mint") for r in rej_t} | {r.get("mint") for r in scan_t})

    # scanner feed: scan verdicts + rejections + decisions
    feed = []
    for r in scan[-250:]:
        v = r["verdict"]
        if v == "expired":
            continue
        why = r.get("reason", "")
        st = {"kill": "FILTERED", "pass": "PASSED", "expired": "EXPIRED"}.get(v, v.upper())
        if v == "kill" and re.match(r"^[a-z_0-9:]+: ", why):
            st = "RUG-FAIL"
        feed.append({"ts": parse_et(r.get("ts_et")), "sym": r.get("symbol") or (r.get("mint") or "?")[:6],
                     "st": st, "why": why})
    for x in decisions[-30:]:
        feed.append({"ts": parse_et(x.get("ts_et")), "sym": x.get("symbol"),
                     "st": "TAKEN" if x.get("ok") else "SKIPPED", "why": x.get("reason", "")})
    for r in rej[-250:]:
        if r["stage"] == "regime":
            feed.append({"ts": parse_et(r.get("ts_et")), "sym": r.get("symbol"), "st": "SKIPPED", "why": r.get("reason", "")})
        elif r["stage"] == "expired":
            feed.append({"ts": parse_et(r.get("ts_et")), "sym": r.get("symbol"), "st": "EXPIRED", "why": r.get("reason", "")})
    feed.sort(key=_feed_key)

    # rug results
    rug = []
    for r in rej[::-1]:
        if r["stage"] in ("rug_filters", "regime"):
            ps, fs = short_filters(r.get("filters"))
            rug.append({"ts": parse_et(r.get("ts_et")), "sym": r.get("symbol"), "ok": r["stage"] == "regime",
                        "np": len([k for k in ps if not k.startswith(("veto:", "gate:"))]),
                        "fails": [k for k in fs], "detail": [str(r["filters"][k]).split("| ", 1)[-1] for k in fs]})
        if len(rug) >= 40:
            break
    from collections import Counter
    fc = Counter(f for r in rej_t if r["stage"] == "rug_filters" for f in short_filters(r.get("filters"))[1])

    # decision log
    log = []
    for r in rej[-120:]:
        st = r["stage"]
        if st == "prefilter":
            continue
        lvl = "warn" if st == "rug_filters" else "info"
        log.append((parse_et(r.get("ts_et")), lvl, f"{st.upper():<11} {r.get('symbol')}: {r.get('reason','')[:170]}"))
    for x in decisions[-10:]:
        log.append((parse_et(x.get("ts_et")), "buy" if x.get("ok") else "warn", f"DECISION {x.get('symbol')}: {x.get('reason','')[:170]}"))
    for r in jsonl_tail(d / "shadow.jsonl", 60_000)[-25:]:
        log.append((parse_et(r.get("ts_et")), "dim", f"shadow {r.get('symbol')} (rejected@{r.get('stage')}): would have {r.get('exit_reason')} {r.get('ret_pct')}%"))
    blocks = re.split(r"^(?==== \d{4})", text, flags=re.M)[-25:]
    for b in blocks:
        m = re.match(r"=== (\d{4}-\d{2}-\d{2} \d{1,2}:\d{2}:\d{2} [AP]M) ET", b)
        if not m:
            continue
        sc = re.search(r"^scan: (.*)", b, re.M)
        eq = re.search(r"^equity (.*)", b, re.M)
        log.append((parse_et(m.group(1) + " ET"), "info",
                    f"pass | {sc.group(1) if sc else ''} | {(eq.group(1)[:60] if eq else '')}"))
    log = [x for x in log if x[0]]
    log.sort(key=lambda r: r[0])

    return {
        "key": "meme", "name": "SOLANA MEMECOIN (pump.fun -> PumpSwap)", "short": "MEME",
        "start": start, "equity": equity, "pnl": pnl, "pnl_pct": pnl / start * 100, "day_pnl": None,
        "cash": cash, "mv": equity - cash, "realized": sum((r["pnl_usd"] or 0) for r in allc), "fees": None,
        "trade_count": n_fills, "kill": kill, "pid": pid, "alive": alive, "last_ts": last_ts, "age": age, "stale": stale,
        "price_ts": None, "curve": curve, "positions": positions, "closed": closed, "feed": feed[:80],
        "gates": None, "rug": {"rows": rug, "checked_today": n_rug, "fail_counts": fc.most_common(5)},
        "log": log[-120:],
        "stats": {"analyzed": analyzed, "filtered": filtered, "passed": passed_gate, "executed": executed,
                  "wins": wins, "losses": losses, "scope": "today ET; W/L all-time"},
        "cfg": f"stop -{cfgx.get('stop_pct',25)}% / TP {cfgx.get('tp_multiple',2)}x / {cfgx.get('time_stop_h',2)}h time stop",
    }
