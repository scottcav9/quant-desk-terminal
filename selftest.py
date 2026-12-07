"""Headless smoke test: renders the app at a fixed size and checks panels. READ-ONLY."""
import asyncio, os, sys
os.environ["DASH_NO_NET"] = os.environ.get("DASH_NO_NET", "1")
from dash import Dash
from textual.widgets import Static

async def main(size):
    app = Dash("fast")
    async with app.run_test(size=size) as pilot:
        await pilot.pause(1.5)
        for k in ("fast", "meme"):
            app.sel = k; app.render_all(); await pilot.pause(0.3)
            for pid in ("hdr", "feed", "pos", "rug", "closed", "chart", "log"):
                w = app.query_one(f"#{pid}", Static)
                assert w.size.height > 1, (k, pid, "no height")
            app.save_screenshot(f"/tmp/dash_{k}_{size[0]}x{size[1]}.svg")
        await pilot.press("tab"); await pilot.pause(0.2)
        await pilot.press("r"); await pilot.pause(1.0)
        assert app.err is None, app.err
    print("OK", size, "err=", app.err)

for sz in ((180, 50), (120, 38)):
    asyncio.run(main(sz))
