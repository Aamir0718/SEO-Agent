"""
WebSocket connection manager for real-time streaming to the frontend.
"""
from fastapi import WebSocket
from typing import Dict, List
import json


class ConnectionManager:
    def __init__(self):
        self.active: Dict[str, List[WebSocket]] = {}

    async def connect(self, websocket: WebSocket, channel: str):
        await websocket.accept()
        self.active.setdefault(channel, []).append(websocket)

    def disconnect(self, websocket: WebSocket, channel: str):
        if channel in self.active:
            self.active[channel] = [ws for ws in self.active[channel] if ws != websocket]

    async def send(self, channel: str, data: dict):
        message = json.dumps(data)
        dead = []
        for ws in self.active.get(channel, []):
            try:
                await ws.send_text(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws, channel)

    async def broadcast(self, data: dict):
        message = json.dumps(data)
        for channel_sockets in self.active.values():
            dead = []
            for ws in channel_sockets:
                try:
                    await ws.send_text(message)
                except Exception:
                    dead.append(ws)
            for ws in dead:
                channel_sockets.remove(ws)


manager = ConnectionManager()
