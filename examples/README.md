# EXAMPLE DATA ONLY

The files in this folder are a **small, invented sample** so the terminal can
render without a live paper desk.

They are **not** a copy of a running ledger, **not** a performance record, and
**not** trading advice. Symbols such as `EXAMPLE` and `SAMPLE`, the
`EXAMPLEMINT…` / `EXAMPLEPOOL…` identifiers, and the dollar amounts were made
up for this demo.

To point the terminal at a real paper-desk tree instead:

```bash
export QUANT_DESK=/path/to/your/quant-desk
./run.sh
```

Expected layout:

```
$QUANT_DESK/crypto-fast/data/{ledger.json,trades.jsonl,events.jsonl,decisions.jsonl,loop.log}
$QUANT_DESK/solana-meme-paper/config.json
$QUANT_DESK/solana-meme-paper/data/{ledger.db,loop.log,rejections.jsonl,scan.jsonl,shadow.jsonl,decisions.jsonl,events.jsonl}
```
