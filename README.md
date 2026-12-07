# Paper trading terminal

A **read-only** live terminal dashboard for paper-only crypto desks. It is a
Textual / Rich TUI over simulated ledgers. It does **not** place orders, hold
API keys, or touch real money.

The dashboard was built to be run by [Grok Bot](https://grok.com) routines
alongside those paper desks. This repository is the terminal and a bundle of
**fake example ledgers**. The desk strategy scripts themselves are not included
(they are not self-contained: they depend on shared modules outside this tree).

The terminal opens two paper desks:

- **FAST** — crypto-fast altcoin breakout desk (Gemini public market data)
- **MEME** — Solana memecoin paper desk

A separate daily scorecard (not in this repo) also covers a stock desk and a
crypto trend desk, for four simulated desks in total.

## Screenshot

A paper-only session on Sunday, December 6, 2026 (America/New_York). Simulated
desks only; not a brokerage or an exchange account.

![Paper trading terminal, December 6, 2026](docs/terminal-paper-session-2026-12-06.png)

Source files: `docs/terminal-paper-session-2026-12-06.png` and the original
`.webp`.

## Setup

Python 3.10+ is enough. `run.sh` creates a local virtualenv and installs
`textual` and `rich` if they are missing.

```bash
git clone <this-repo>
cd quant-desk-terminal
./run.sh          # opens on the FAST desk
# or:  ./run.sh meme
```

To install dependencies yourself:

```bash
python3 -m venv venv
venv/bin/pip install -r requirements.txt
venv/bin/python dash.py        # or: dash.py meme
```

By default the app reads the bundled **example** ledgers in `examples/`. Those
numbers are fake (see `examples/README.md`). To read a live paper-desk tree
instead, set `QUANT_DESK` to the parent folder that contains `crypto-fast/` and
`solana-meme-paper/`.

```bash
export QUANT_DESK=/path/to/your/quant-desk
./run.sh
```

## Keys

| Key | Action |
| --- | --- |
| `Tab`, `1`, `2` | Switch desk |
| `r` | Refresh now |
| `q` | Quit |

Auto-refresh is every 5 seconds (`DASH_REFRESH_S`). The only network use is
Gemini's public `pubticker` endpoint, for marks on the fast desk's open coins,
every 20 seconds (`DASH_PRICE_S`). Set `DASH_NO_NET=1` to disable that.

The app never writes to desk files. SQLite ledgers are opened `mode=ro`. It
does not import desk strategy code.

Headless smoke test:

```bash
DASH_NO_NET=1 venv/bin/python selftest.py
```

## What this is not

- Not a live trading system, broker, or wallet
- Not a promise of profit
- Not the desk strategies, the daily scorecard script, or the loop watchdog
  (those live outside this repo and are not self-contained)

## License

MIT. See [LICENSE](LICENSE).
