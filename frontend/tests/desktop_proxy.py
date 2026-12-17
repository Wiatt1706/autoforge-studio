"""Exercise the actual Vite dev proxy against an isolated local authorization API."""
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI
import uvicorn

FRONTEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FRONTEND.parent / "backend"))

PROBE = """
import { createServer } from 'vite'
import assert from 'node:assert/strict'
const server = await createServer({cacheDir:process.env.AUTOFORGE_DATA_DIR + '/vite',server:{
  port:25301,strictPort:false,host:'127.0.0.1',hmr:false},optimizeDeps:{noDiscovery:true}})
try {
  await server.listen()
  const origin = 'http://127.0.0.1:' + server.httpServer.address().port
  const url = origin + '/api/remote/local'
  const headers = {'X-Runfold-Local':'studio', 'Content-Type':'application/json'}
  const post = (extra={}) => fetch(url,{method:'POST',headers:{...headers,Origin:origin,...extra},body:'{"action":"pair"}'})
  assert.equal((await fetch(url,{headers})).status,200)
  for (const extra of [{Origin:'https://elsewhere.invalid'}, {'X-Runfold-Relayed':'1'}, {'X-Forwarded-For':'8.8.8.8'}]) {
    assert.equal((await post(extra)).status,403)
  }
  const response = await post()
  const data = await response.json()
  assert.equal(response.status,200,data.detail)
  assert.equal(data.code.length,20)
  console.log('Same-origin Vite pairing passed. Forwarded and cross-origin attempts rejected.')
} finally { await server.close() }
"""

def check():
    with tempfile.TemporaryDirectory() as data, socket.socket() as sock:
        os.environ["AUTOFORGE_DATA_DIR"] = data
        from app.api import remote
        app = FastAPI()
        app.include_router(remote.router)
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app,log_level="error",lifespan="off"))
        thread = threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True)
        thread.start()
        try:
            for _ in range(150):
                if server.started:
                    break
                time.sleep(.02)
            assert server.started
            with patch.object(remote.db, "get_global_config", return_value=SimpleNamespace(mobile_pin="123456")):
                subprocess.run(["node","--input-type=module","-e",PROBE],check=True,cwd=FRONTEND,
                               env={**os.environ,"VITE_BACKEND_PORT":str(sock.getsockname()[1])},timeout=35)
        finally:
            server.should_exit = True
            thread.join(5)
            remote.db.close_pooled_connections()

if __name__ == "__main__":
    check()
