"""
Voice API routes — TTS with ElevenLabs, STT proxy for Deepgram.
"""
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
import httpx
from app.core.config import settings

router = APIRouter(prefix="/voice", tags=["voice"])


class TTSRequest(BaseModel):
    text: str
    voice_id: str | None = None


@router.post("/speak")
async def text_to_speech(data: TTSRequest):
    if not settings.ELEVENLABS_API_KEY:
        raise HTTPException(status_code=503, detail="ElevenLabs not configured")

    voice_id = data.voice_id or settings.ELEVENLABS_VOICE_ID
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}/stream"

    async with httpx.AsyncClient() as client:
        response = await client.post(
            url,
            headers={
                "xi-api-key": settings.ELEVENLABS_API_KEY,
                "Content-Type": "application/json",
            },
            json={
                "text": data.text,
                "model_id": "eleven_turbo_v2",
                "voice_settings": {"stability": 0.5, "similarity_boost": 0.75},
            },
            timeout=30,
        )

        if response.status_code != 200:
            raise HTTPException(status_code=response.status_code, detail="TTS failed")

        return StreamingResponse(
            response.aiter_bytes(),
            media_type="audio/mpeg",
            headers={"Cache-Control": "no-cache"},
        )


@router.get("/deepgram-token")
async def get_deepgram_token():
    """Return a temporary Deepgram API key for browser-based STT."""
    if not settings.DEEPGRAM_API_KEY:
        raise HTTPException(status_code=503, detail="Deepgram not configured")

    async with httpx.AsyncClient() as client:
        response = await client.post(
            "https://api.deepgram.com/v1/keys",
            headers={
                "Authorization": f"Token {settings.DEEPGRAM_API_KEY}",
                "Content-Type": "application/json",
            },
            json={"comment": "temp-key", "scopes": ["usage:write"], "time_to_live_in_seconds": 3600},
        )
        if response.status_code == 200:
            return response.json()

    return {"key": settings.DEEPGRAM_API_KEY}
