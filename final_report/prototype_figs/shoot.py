"""Headless-Chrome screenshots of the mode prototype via CDP.
usage: python3 shoot.py URL OUTDIR
"""
import asyncio, base64, json, subprocess, sys, time, urllib.request, tempfile
import websockets

URL, OUT = sys.argv[1], sys.argv[2]
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
W, H, SCALE = 1760, 900, 2

CLICK = """(t => { const els=[...document.querySelectorAll('li,button,[role=tab],a,div')]
  .filter(e => e.textContent.trim().startsWith(t) || e.textContent.includes(t));
  els.sort((a,b)=>a.textContent.length-b.textContent.length);
  if(!els.length) return 'none'; els[0].click(); return els[0].tagName+':'+els[0].textContent.trim().slice(0,40); })(%s)"""


async def main():
    prof = tempfile.mkdtemp()
    p = subprocess.Popen([CHROME, "--headless=new", "--remote-debugging-port=9333", f"--user-data-dir={prof}",
                          "--hide-scrollbars", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                tabs = json.load(urllib.request.urlopen("http://127.0.0.1:9333/json"))
                ws_url = [t for t in tabs if t["type"] == "page"][0]["webSocketDebuggerUrl"]; break
            except Exception:
                time.sleep(0.2)
        async with websockets.connect(ws_url, max_size=2**28) as ws:
            n = 0
            async def cmd(method, **params):
                nonlocal n; n += 1; my = n
                await ws.send(json.dumps({"id": my, "method": method, "params": params}))
                while True:
                    m = json.loads(await ws.recv())
                    if m.get("id") == my:
                        return m.get("result", m)
            async def js(code):
                r = await cmd("Runtime.evaluate", expression=code, awaitPromise=True)
                return r.get("result", {}).get("value")
            async def shot(name):
                await asyncio.sleep(0.8)
                r = await cmd("Page.captureScreenshot", format="png")
                open(f"{OUT}/{name}.png", "wb").write(base64.b64decode(r["data"]))
                print("wrote", name)
            await cmd("Emulation.setDeviceMetricsOverride", width=W, height=H, deviceScaleFactor=SCALE, mobile=False)
            await cmd("Page.enable")
            await cmd("Page.navigate", url=URL)
            await asyncio.sleep(2.5)
            await js("localStorage.clear()"); await cmd("Page.reload"); await asyncio.sleep(2.5)
            await shot("overview_dialog")
            await js("document.getElementById('toggle-research').click()")
            print(await js("document.querySelector('#scenarios li:nth-child(7) button').click()"))
            await shot("release_default")
            for mode in ["Dialog", "Approval", "Checking", "Workflow", "Monitor", "Command", "Selection"]:
                print(mode, await js("(t=>{const b=[...document.querySelectorAll('#tabs button')].find(b=>b.textContent.includes(t)); if(!b) return 'none'; b.click(); return b.textContent})(%s)" % json.dumps(mode)))
                await shot(f"release_{mode.lower()}")
                rects = await js("JSON.stringify(['stage','surfacing','tabs'].map(id=>{const r=document.getElementById(id).closest('.research-block')||document.getElementById(id); const b=(id==='surfacing'?document.getElementById(id).closest('.research-block'):document.getElementById(id)).getBoundingClientRect(); return [id,b.x,b.y,b.width,b.height]}))")
                open(f"{OUT}/release_{mode.lower()}.json","w").write(rects)
    finally:
        p.terminate()

asyncio.run(main())
