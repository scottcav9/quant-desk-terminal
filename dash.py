#!/usr/bin/env python3
"""CAV Quant Desk: live PAPER terminal (Textual). READ-ONLY on desk data."""
from __future__ import annotations
import os, sys, threading, time, traceback
from datetime import datetime

from rich.table import Table
from rich.text import Text
from rich.console import Group
from textual.app import App, ComposeResult
from textual.containers import Grid
from textual.widgets import Static, Footer
from textual.binding import Binding

import data as D

GREEN, RED, AMBER, DIM, CYAN, WHITE = "#00ff66", "#ff3355", "#ffb000", "#3f8f5a", "#33d6ff", "#d8ffe4"
REFRESH_S = float(os.environ.get("DASH_REFRESH_S", 5))
PRICE_S = float(os.environ.get("DASH_PRICE_S", 20))
NO_NET = bool(os.environ.get("DASH_NO_NET"))


def money(x, sign=False):
    if x is None:
        return "-"
    s = f"{abs(x):,.2f}"
    pre = ("+" if x >= 0 else "-") if sign else ("-" if x < 0 else "")
    return f"{pre}${s}"


def col(x, zero=GREEN):
    return GREEN if (x or 0) > 0 else RED if (x or 0) < 0 else zero


def trunc(s, n):
    s = str(s or "")
    return s if len(s) <= n else s[: max(0, n - 1)] + "…"


def mk_table(*cols, **kw):
    t = Table(box=None, pad_edge=False, expand=True, show_edge=False, header_style=f"bold {DIM}",
              collapse_padding=True, padding=(0, 1, 0, 0), **kw)
    for name, opts in cols:
        t.add_column(name, **opts)
    return t


STATUS_STYLE = {"TAKEN": f"bold black on {GREEN}", "SKIPPED": f"bold black on {AMBER}", "FILTERED": DIM,
                "HOLDING": CYAN, "RUG-FAIL": f"bold {RED}", "PASSED": f"bold {GREEN}", "EXPIRED": DIM,
                "WATCH": AMBER}
LOG_STYLE = {"info": DIM, "buy": GREEN, "sell": AMBER, "fill": WHITE, "err": f"bold {RED}", "warn": AMBER, "dim": "#2f6b45"}


def header(states, sel, now, err):
    lines = []
    t = Text(no_wrap=True, overflow="ellipsis")
    t.append(" CAV QUANT DESK ", style=f"bold black on {GREEN}")
    t.append(" PAPER TERMINAL ", style=f"bold {GREEN}")
    t.append(" PAPER · SIMULATED · READ-ONLY ", style=f"bold black on {AMBER}")
    t.append(f"   {now.strftime('%a %b %d %H:%M:%S')} ET", style=WHITE)
    t.append(f"   refresh {REFRESH_S:g}s", style=DIM)
    if err:
        t.append(f"   ! {trunc(err, 60)}", style=f"bold {RED}")
    lines.append(t)
    for key in ("fast", "meme"):
        s = states.get(key)
        r = Text(no_wrap=True, overflow="ellipsis")
        if not s:
            r.append(f" {key.upper()} loading…", style=DIM)
            lines.append(r)
            continue
        on = s["key"] == sel
        r.append("▶ " if on else "  ", style=f"bold {GREEN}")
        r.append(f"{s['short']:<4} ", style=f"bold {WHITE if on else DIM}")
        if not s["alive"]:
            r.append(" ✖ LOOP DEAD ", style=f"bold white on {RED}")
        elif s["stale"]:
            r.append(" ● STALE ", style=f"bold white on {RED}")
        else:
            r.append(" ● ALIVE ", style=f"bold black on {GREEN}")
        age = s["age"]
        agetxt = "never" if age is None else (f"{int(age)}s" if age < 120 else f"{int(age/60)}m")
        r.append(f" pid {s['pid'] or '-'}  last log {D.fmt_t(s['last_ts'])} ({agetxt} ago)", style=RED if (s["stale"] or not s["alive"]) else DIM)
        if s["stale"] and s["alive"]:
            r.append("  STALE: no update >10 min", style=f"bold {RED}")
        r.append("   EQUITY ", style=DIM)
        r.append(money(s["equity"]), style=f"bold {WHITE}")
        r.append("  P&L ", style=DIM)
        r.append(f"{money(s['pnl'], True)} ({s['pnl_pct']:+.2f}%)", style=f"bold {col(s['pnl'])}")
        r.append(f"  start {money(s['start'])}", style=DIM)
        if s.get("day_pnl") is not None:
            r.append("  day ", style=DIM)
            r.append(money(s["day_pnl"], True), style=col(s["day_pnl"]))
        r.append(f"  cash {money(s['cash'])}  kill ", style=DIM)
        r.append(str(s["kill"]).upper(), style=GREEN if str(s["kill"]).upper() == "CLEAR" else f"bold {RED}")
        lines.append(r)
    s = states.get(sel)
    if s:
        st = s["stats"]
        n = st["wins"] + st["losses"]
        wr = f"{st['wins']/n*100:.0f}%" if n else "-"
        q = Text()
        q.append(f" {s['short']} SESSION (today ET) ", style=f"bold {GREEN}")
        for k in ("analyzed", "filtered", "passed", "executed"):
            q.append(f" {k} ", style=DIM)
            q.append(str(st[k]), style=f"bold {WHITE}")
            q.append(" ·", style=DIM)
        q.append("  all-time W/L ", style=DIM)
        q.append(f"{st['wins']}", style=f"bold {GREEN}")
        q.append("/", style=DIM)
        q.append(f"{st['losses']}", style=f"bold {RED}")
        q.append(f"  win rate {wr}", style=WHITE)
        if s.get("fees") is not None:
            q.append(f"  fees {money(s['fees'])}  realized {money(s['realized'], True)}", style=DIM)
        q.no_wrap, q.overflow = True, "ellipsis"
        lines.append(q)
    return Group(*lines)


def feed_panel(s, h):
    n = max(1, h - 1)
    t = mk_table(("TIME", {"width": 8, "no_wrap": True}), ("STATUS", {"width": 8, "no_wrap": True}),
                 ("COIN", {"width": 8, "no_wrap": True}), ("REASON", {"no_wrap": True, "overflow": "ellipsis", "ratio": 1}))
    for r in s["feed"][:n]:
        t.add_row(Text(D.fmt_t(r["ts"]), style=DIM), Text(f" {r['st']} " if r["st"] in ("TAKEN", "SKIPPED") else r["st"], style=STATUS_STYLE.get(r["st"], WHITE)),
                  Text(trunc(r["sym"], 8), style=WHITE), Text(r["why"], style=WHITE if r["st"] in ("TAKEN", "SKIPPED", "RUG-FAIL") else DIM))
    if not s["feed"]:
        return Text("no scanner activity found", style=DIM)
    return t


def rug_panel(s, h):
    if s["key"] == "fast":
        g = s["gates"]
        out = [Text("RUG CHECKS: n/a. Fast desk trades 7 Gemini majors; the desk does not log rug checks.", style=AMBER)]
        if g:
            out.append(Text(f"\nlatest entry decision {g.get('symbol')} @ {g.get('ts_et','')}: " + ("TAKEN" if g.get("ok") else "SKIPPED"),
                            style=f"bold {GREEN if g.get('ok') else AMBER}"))
            t = mk_table(("GATE", {"width": 10, "no_wrap": True}), ("", {"width": 4, "no_wrap": True}),
                         ("DETAIL", {"no_wrap": True, "overflow": "ellipsis", "ratio": 1}))
            for c in g.get("checks", []):
                t.add_row(Text(c["name"], style=WHITE), Text("PASS" if c["ok"] else "FAIL", style=GREEN if c["ok"] else f"bold {RED}"),
                          Text(c.get("reason", ""), style=DIM))
            out.append(t)
        return Group(*out)
    rg = s["rug"]
    head = Text(f"rug-checked today: {rg['checked_today']}   top fails: " +
                (", ".join(f"{k}×{v}" for k, v in rg["fail_counts"]) or "none"), style=AMBER)
    t = mk_table(("TIME", {"width": 8, "no_wrap": True}), ("COIN", {"width": 9, "no_wrap": True}),
                 ("RESULT", {"width": 9, "no_wrap": True}), ("FAILED CHECKS", {"no_wrap": True, "overflow": "ellipsis", "ratio": 1}))
    for r in rg["rows"][: max(1, h - 2)]:
        res = Text("PASS*", style=f"bold {GREEN}") if r["ok"] else Text(f"FAIL {len(r['fails'])}", style=f"bold {RED}")
        why = "all rug checks passed (then regime gate blocked)" if r["ok"] else "; ".join(f"{a}: {b}" for a, b in zip(r["fails"], r["detail"]))
        t.add_row(Text(D.fmt_t(r["ts"]), style=DIM), Text(trunc(r["sym"], 9), style=WHITE), res, Text(why, style=WHITE if not r["ok"] else GREEN))
    return Group(head, t) if rg["rows"] else Group(head, Text("no rug-check results logged yet", style=DIM))


def pos_panel(s, h):
    if not s["positions"]:
        return Text("no open positions (flat, 100% cash)", style=DIM)
    t = mk_table(("COIN", {"no_wrap": True}), ("SIDE", {"no_wrap": True}), ("ENTRY", {"justify": "right", "no_wrap": True}),
                 ("SIZE $", {"justify": "right", "no_wrap": True}), ("PRICE", {"justify": "right", "no_wrap": True}),
                 ("uP&L $", {"justify": "right", "no_wrap": True}), ("uP&L %", {"justify": "right", "no_wrap": True}),
                 ("STOP", {"justify": "right", "no_wrap": True}), ("TP", {"justify": "right", "no_wrap": True}))
    tot, totc = 0.0, 0.0
    for p in s["positions"][: max(1, h - 3)]:
        c = col(p["upnl"])
        tot += p["upnl"]
        totc += p["cost"]
        t.add_row(Text(p["sym"], style=f"bold {WHITE}"), Text(p["side"], style=GREEN), D.fp(p["entry"]), f"{p['cost']:.2f}",
                  Text(D.fp(p["px"]) + ("" if p["src"] == "live" else "·"), style=WHITE), Text(money(p["upnl"], True), style=c),
                  Text(f"{p['pct']:+.2f}%", style=c), Text(D.fp(p["sl"]), style=RED), Text(D.fp(p["tp"]), style=GREEN))
    foot = Text(f"open {len(s['positions'])}  deployed {money(totc)}  uP&L ", style=DIM)
    foot.append(money(tot, True), style=f"bold {col(tot)}")
    pts = s.get("price_ts")
    srcs = {p["src"] for p in s["positions"]}
    foot.append("   prices: " + ("live Gemini public " + D.fmt_t(pts) if "live" in srcs else "from desk log (· = 5-min old)" if "log" in srcs else "desk"), style=DIM)
    return Group(t, foot)


def closed_panel(s, h):
    if not s["closed"]:
        return Text("no closed trades yet" + (" — memecoin desk has taken 0 paper trades; every candidate was filtered/rejected." if s["key"] == "meme" else ""), style=DIM)
    t = mk_table(("CLOSED", {"no_wrap": True, "width": 11}), ("COIN", {"no_wrap": True}), ("ENTRY", {"justify": "right", "no_wrap": True}),
                 ("EXIT", {"justify": "right", "no_wrap": True}), ("ALLOC $", {"justify": "right", "no_wrap": True}),
                 ("P&L $", {"justify": "right", "no_wrap": True}), ("SLIP", {"justify": "right", "no_wrap": True}),
                 ("FEES $", {"justify": "right", "no_wrap": True}), ("WHY", {"no_wrap": True, "overflow": "ellipsis"}))
    for c in s["closed"][: max(1, h - 1)]:
        ts = c["ts"].strftime("%m-%d %H:%M") if c["ts"] else "-"
        slip = f"{c['slip']*100:.2f}%" if c.get("slip") is not None else "-"
        t.add_row(Text(ts, style=DIM), Text(c["sym"], style=WHITE), D.fp(c["entry"]), D.fp(c["exit"]),
                  f"{c['alloc']:.2f}" if c["alloc"] is not None else "-", Text(money(c["pnl"], True), style=col(c["pnl"])),
                  slip, f"{c['fees']:.2f}", Text(str(c["why"]).replace("fast:", ""), style=DIM))
    return t


def chart_panel(s, w, h):
    cur = s["curve"]
    if len(cur) < 2:
        return Text("not enough equity samples yet", style=DIM)
    vals = [v for _, v in cur]
    lab = 10
    cw, ch = max(10, w - lab - 1), max(2, h - 2)
    if len(vals) > cw:
        step = len(vals) / cw
        vals = [vals[min(len(vals) - 1, int(i * step))] for i in range(cw)]
    lo, hi = min(vals), max(vals)
    base = s["start"]
    lo, hi = min(lo, base), max(hi, base)
    if hi - lo < 1e-9:
        hi, lo = hi + 1, lo - 1
    up = vals[-1] >= vals[0]
    color = GREEN if vals[-1] >= base else RED
    bars = " ▁▂▃▄▅▆▇█"
    rows = []
    for r in range(ch):  # r=0 top
        top_lvl = (ch - r) * 8
        line = Text()
        label = f"{hi:>9,.0f} " if r == 0 else f"{lo:>9,.0f} " if r == ch - 1 else f"{(hi+lo)/2:>9,.0f} " if r == ch // 2 else " " * lab
        line.append(label, style=DIM)
        for v in vals:
            lvl = int((v - lo) / (hi - lo) * ch * 8)
            frac = max(0, min(8, lvl - (ch - r - 1) * 8))
            line.append(bars[frac], style=color)
        rows.append(line)
    foot = Text(f"{cur[0][0].strftime('%m-%d %H:%M')} → {cur[-1][0].strftime('%m-%d %H:%M')} ET · n={len(cur)} · lo ${min(v for _, v in cur):,.0f} hi ${max(v for _, v in cur):,.0f}", style=DIM, no_wrap=True, overflow="ellipsis")
    today = [v for t, v in cur if t.date() == D.now_et().date()]
    foot2 = Text(f"   today {D.spark(today, max(10, w-12))}", style=color) if len(today) > 1 else Text("")
    return Group(*rows, foot) if h < 8 else Group(*rows, foot, foot2)


def log_panel(s, h):
    n = max(1, h)
    lines = s["log"][-n:]
    out = []
    for ts, lvl, txt in lines:
        r = Text(no_wrap=True, overflow="ellipsis")
        r.append(ts.strftime("%H:%M:%S ") if ts else "         ", style=DIM)
        r.append(f"{lvl.upper():<4} ", style=LOG_STYLE.get(lvl, DIM))
        r.append(txt, style=LOG_STYLE.get(lvl, WHITE) if lvl in ("buy", "sell", "fill", "err", "warn") else DIM)
        out.append(r)
    return Group(*out) if out else Text("no log lines", style=DIM)


class Dash(App):
    CSS = f"""
    Screen {{ background: #000000; color: {WHITE}; }}
    #hdr {{ height: 7; border: heavy {GREEN}; background: #020a04; padding: 0 1; }}
    #grid {{ layout: grid; grid-size: 2 3; grid-rows: 1fr 1fr 1fr; grid-gutter: 0; height: 1fr; }}
    .panel {{ border: round #1f7a3a; background: #030603; padding: 0 1; overflow: hidden; height: 100%; width: 100%; }}
    Footer {{ background: #020a04; color: {GREEN}; }}
    """
    BINDINGS = [Binding("tab", "toggle", "switch desk"), Binding("1", "pick('fast')", "FAST"),
                Binding("2", "pick('meme')", "MEME"), Binding("r", "refresh_now", "refresh"), Binding("q", "quit", "quit")]

    PANELS = [("feed", "SCANNER FEED"), ("pos", "OPEN POSITIONS"), ("rug", "RUG CHECKS"),
              ("closed", "RECENT CLOSED TRADES"), ("chart", "EQUITY CURVE"), ("log", "DECISION LOG")]

    def __init__(self, start="fast"):
        super().__init__()
        self.sel = start
        self.states: dict = {}
        self.err = None
        self.live_prices: dict = {}
        self.price_ts = None
        self._lock = threading.Lock()

    def compose(self) -> ComposeResult:
        yield Static(id="hdr")
        with Grid(id="grid"):
            for pid, title in self.PANELS:
                w = Static(id=pid, classes="panel")
                w.border_title = title
                yield w
        yield Footer()

    def on_mount(self):
        self.theme = "textual-dark"
        self.set_interval(REFRESH_S, self.action_refresh_now)
        self.set_interval(1.0, self.tick_clock)
        self.set_interval(PRICE_S, self.price_poll)
        self.action_refresh_now()
        self.price_poll()

    # ---- actions
    def action_toggle(self):
        self.sel = "meme" if self.sel == "fast" else "fast"
        self.render_all()

    def action_pick(self, k):
        self.sel = k
        self.render_all()

    def action_refresh_now(self):
        self.run_worker(self._load, thread=True, exclusive=True, group="load")

    def price_poll(self):
        if NO_NET:
            return
        self.run_worker(self._prices, thread=True, exclusive=True, group="px")

    # ---- workers
    def _prices(self):
        s = self.states.get("fast")
        syms = [p["sym"] for p in s["positions"]] if s else []
        if not syms:
            return
        px = D.fetch_fast_prices(syms)
        if px:
            with self._lock:
                self.live_prices.update(px)
                self.price_ts = D.now_et()

    def _load(self):
        err = None
        new = {}
        for key, fn in (("fast", lambda: D.load_fast(dict(self.live_prices), self.price_ts)), ("meme", D.load_meme)):
            try:
                new[key] = fn()
            except Exception as e:  # keep last good state
                err = f"{key}: {type(e).__name__}: {e}"
                if key in self.states:
                    new[key] = self.states[key]
        self.call_from_thread(self._apply, new, err)

    def _apply(self, new, err):
        first = "fast" not in self.states
        self.states.update(new)
        self.err = err
        self.render_all()
        if first:
            self.price_poll()

    # ---- rendering
    def tick_clock(self):
        self.query_one("#hdr", Static).update(header(self.states, self.sel, D.now_et(), self.err))

    def on_resize(self, event):
        self.call_after_refresh(self.render_all)

    def render_all(self):
        self.tick_clock()
        s = self.states.get(self.sel)
        for pid, title in self.PANELS:
            w = self.query_one(f"#{pid}", Static)
            nm = s["short"] if s else self.sel
            sub = {"feed": f"{nm} · taken/skipped/filtered + reason · rules: {s['cfg'] if s else ''}", "pos": f"{nm} · open", "closed": f"{nm} · last trades",
                   "chart": f"{nm} · since start", "log": f"{nm} · tail",
                   "rug": ("GATE CHECKS" if self.sel == "fast" else "RUG CHECKS") + f" · {nm}"}[pid]
            w.border_title = f" {sub} " if pid != "rug" else f" {sub} "
            if not s:
                w.update(Text("loading…", style=DIM))
                continue
            h = max(1, w.size.height - 2)
            width = max(20, w.size.width - 4)
            try:
                if pid == "feed":
                    w.update(feed_panel(s, h))
                elif pid == "pos":
                    w.update(pos_panel(s, h))
                elif pid == "rug":
                    w.update(rug_panel(s, h))
                elif pid == "closed":
                    w.update(closed_panel(s, h))
                elif pid == "chart":
                    w.update(chart_panel(s, width, h))
                elif pid == "log":
                    w.update(log_panel(s, h))
            except Exception as e:
                w.update(Text(f"render error: {e}\n{traceback.format_exc()[-300:]}", style=RED))


if __name__ == "__main__":
    start = "meme" if (len(sys.argv) > 1 and sys.argv[1] in ("meme", "2")) else "fast"
    Dash(start).run()
