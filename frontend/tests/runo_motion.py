"""Profile the real Windows shell on a disposable origin. No production instrumentation."""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import threading
import time

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
import uvicorn


DIST = Path(__file__).resolve().parents[1] / "dist"
PROBE = """
<script type="module">
const wait = ms => new Promise(resolve => setTimeout(resolve, ms))
const dock = () => document.querySelector('.rn-dock')
const stats = {dpi: devicePixelRatio, gaps: [], longTasks: 0}
const deadline = performance.now() + 32000
const frame = async () => {
  if (performance.now() > deadline) throw Error('Timed out while waiting for ' + stats.waiting)
  return new Promise((resolve, reject) => {
    const timeout = setTimeout(() => reject(Error('No animation frame for 3s')), 3000)
    requestAnimationFrame(now => { clearTimeout(timeout); resolve(now) })
  })
}
const settled = level => dock()?.dataset.level === level && !dock().hasAttribute('data-moving')
async function transition(selector, level) {
  stats.waiting = level
  const before = dock().getBoundingClientRect()
  dock().querySelector(selector).click()
  let last = await frame()
  while (!settled(level)) {
    const now = await frame()
    stats.gaps.push(now - last)
    last = now
  }
  const after = dock().getBoundingClientRect()
  if (after.width === before.width && after.height === before.height) throw Error('Dock did not change')
  await wait(135)
}
try {
  stats.waiting = 'input'
  while (!settled('input')) await frame()
  const observer = new PerformanceObserver(entries => stats.longTasks += entries.getEntries().length)
  observer.observe({type:'longtask'})
  stats.systemReduced = matchMedia('(prefers-reduced-motion: reduce)').matches
  stats.reduced = document.querySelector('.rn-stage').dataset.reduced === 'true'
  for (let i = 0; i < 4; ++i) {
    await transition('.rn-expand', 'panel')
    await transition('[aria-label="收回输入框"]', 'input')
  }
  observer.disconnect()
  stats.waiting = 'orb'
  while (!settled('orb')) await frame()
  let changes = 0
  const idle = new MutationObserver(records => changes += records.length)
  idle.observe(dock(), {attributes: true, attributeFilter: ['style', 'data-moving']})
  await wait(1200)
  idle.disconnect()
  stats.idleChanges = changes
  delete stats.waiting
} catch (error) {
  stats.gaps = stats.gaps.slice(-10)
  stats.error = String(error)
  stats.stage = dock()?.dataset.level
  stats.focus = document.activeElement?.tagName
  stats.hidden = document.hidden
  stats.moving = dock()?.hasAttribute('data-moving')
}
await fetch('/result', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(stats)})
await window.__TAURI__.core.invoke('quit')
</script>
"""


def profile(exe):
    html = (DIST / "index.html").read_text(encoding="utf-8")
    # Only the test's disposable origin requests full motion.
    html = html.replace('<head>', """<head><script>localStorage.setItem('runfold.runo.motion.v1','full')</script>""")
    app = FastAPI()
    result = {}

    @app.get("/")
    async def page():
        return HTMLResponse(html.replace("</body>", PROBE + "</body>"))

    @app.post("/result")
    async def metrics(data: dict):
        result.update(data)
        return {}

    app.mount("/", StaticFiles(directory=DIST))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", lifespan="off"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(.02)
            assert server.started
            subprocess.run([exe], check=True, timeout=45,
                           env={**os.environ, "AUTOFORGE_PORT": str(sock.getsockname()[1])})
        finally:
            server.should_exit = True
            thread.join(3)
    assert result and not result.get("error"), result
    gaps = sorted(result.pop("gaps"))
    assert result["idleChanges"] == 0, result
    assert not result["reduced"] and gaps
    result.update(samples=len(gaps), p50_ms=round(gaps[len(gaps)//2], 1),
                  p95_ms=round(gaps[int(.95*len(gaps))], 1), max_ms=round(gaps[-1], 1))
    print(json.dumps(result))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("exe", type=Path)
    profile(parser.parse_args().exe)
