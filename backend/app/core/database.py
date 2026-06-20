from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase
from app.core.config import settings

# Build engine kwargs — Neon/cloud Postgres needs SSL, local doesn't
_url = settings.DATABASE_URL
_connect_args = {}

# asyncpg needs ssl=True passed as connect_args for cloud databases
if "neon.tech" in _url or "supabase" in _url or "ssl=require" in _url:
    _connect_args = {"ssl": True}
    # Strip the ssl=require param from URL since asyncpg handles it via connect_args
    _url = _url.replace("?ssl=require", "").replace("&ssl=require", "")

engine = create_async_engine(
    _url,
    echo=False,
    pool_pre_ping=True,
    connect_args=_connect_args,
)
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


async def get_db() -> AsyncSession:
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()


async def init_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
