"""Web chat page: GET / serves static/index.html; WebSocket /ws.

In:  {"type": "send", "to": "N0CALL-5" | "CQ", "text": "..."}   {"type": "ping", "to": "..."}
Out: link events (see links.py) plus {"type": "hello", "me": "..."} and {"type": "error", "text": "..."}.
"""
import asyncio
import json
import pathlib

from aiohttp import WSMsgType, web

from . import link as L

STATIC = pathlib.Path(__file__).resolve().parent / "static"


def build_app(lk_factory):
    clients = set()
    history = []
    app = web.Application()
    state = {}

    async def broadcast(ev):
        history.append(ev)
        del history[:-500]
        for ws in list(clients):
            try:
                await ws.send_json(ev)
            except ConnectionError:
                clients.discard(ws)

    async def on_startup(app):
        loop = asyncio.get_running_loop()

        def on_event(ev):
            if ev["type"] == "sdr":
                print(f"long range: {ev['text']}", flush=True)
            loop.call_soon_threadsafe(lambda: asyncio.ensure_future(broadcast(ev)))

        state["link"] = await loop.run_in_executor(None, lk_factory, on_event)

    async def on_cleanup(app):
        lk = state.get("link")
        if lk:
            lk.close()

    async def index(request):
        return web.FileResponse(STATIC / "index.html")

    async def ws_handler(request):
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        lk = state["link"]
        await ws.send_json({"type": "hello", "me": lk.me})
        for ev in history:
            await ws.send_json(ev)
        clients.add(ws)
        loop = asyncio.get_running_loop()
        try:
            async for m in ws:
                if m.type != WSMsgType.TEXT:
                    continue
                try:
                    req = json.loads(m.data)
                    if req.get("type") == "send":
                        await loop.run_in_executor(None, lk.send, str(req["to"]), str(req["text"]))
                    elif req.get("type") == "ping":
                        await loop.run_in_executor(None, lk.ping, str(req["to"]))
                except (L.LinkError, ValueError, KeyError, TimeoutError) as e:
                    await ws.send_json({"type": "error", "text": str(e) or type(e).__name__})
        finally:
            clients.discard(ws)
        return ws

    app.router.add_get("/", index)
    app.router.add_get("/ws", ws_handler)
    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)
    return app


def run(a):
    from .cli import make_link
    app = build_app(lambda on_event: make_link(a, on_event))
    print(f"Chat5R web on http://{a.host}:{a.port}")
    web.run_app(app, host=a.host, port=a.port, print=None)
