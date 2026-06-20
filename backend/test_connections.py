"""
Quick connection test — run this before starting the backend.
python test_connections.py
"""
import asyncio
import sys
import os
sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, os.path.dirname(__file__))

async def test_postgres():
    try:
        import asyncpg
        from app.core.config import settings
        url = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://").replace("?ssl=require", "")
        conn = await asyncpg.connect(url, ssl=True)
        await conn.execute("SELECT 1")
        await conn.close()
        print("[OK] PostgreSQL (Neon)  -- CONNECTED")
        return True
    except Exception as e:
        print(f"[FAIL] PostgreSQL (Neon)  -- {e}")
        return False

async def test_redis():
    try:
        import redis.asyncio as aioredis
        from app.core.config import settings
        r = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
        await r.ping()
        await r.aclose()
        print("[OK] Redis (Upstash)    -- CONNECTED")
        return True
    except Exception as e:
        print(f"[FAIL] Redis (Upstash)    -- {e}")
        return False

async def test_qdrant():
    try:
        from qdrant_client import AsyncQdrantClient
        from app.core.config import settings
        client = AsyncQdrantClient(
            host=settings.QDRANT_HOST,
            port=settings.QDRANT_PORT,
            api_key=settings.QDRANT_API_KEY,
            https=True,
        )
        await client.get_collections()
        await client.close()
        print("[OK] Qdrant Cloud       -- CONNECTED")
        return True
    except Exception as e:
        print(f"[FAIL] Qdrant Cloud       -- {e}")
        return False

async def test_groq():
    try:
        from groq import AsyncGroq
        from app.core.config import settings
        client = AsyncGroq(api_key=settings.GROQ_API_KEY)
        resp = await client.chat.completions.create(
            model=settings.GROQ_FAST_MODEL,
            messages=[{"role": "user", "content": "Say OK"}],
            max_tokens=5,
        )
        print(f"[OK] Groq AI            -- CONNECTED ({settings.GROQ_FAST_MODEL})")
        return True
    except Exception as e:
        print(f"[FAIL] Groq AI            -- {e}")
        return False

async def main():
    print("")
    print("  AAMIR -- Connection Test")
    print("")
    results = await asyncio.gather(
        test_postgres(),
        test_redis(),
        test_qdrant(),
        test_groq(),
    )
    print("")
    if all(results):
        print("  >> All systems GO -- run the backend!")
    else:
        print("  >> Fix the failed connections above")
    print("")

if __name__ == "__main__":
    asyncio.run(main())
