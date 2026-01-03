from typing import AsyncGenerator
from sqlalchemy.orm import sessionmaker
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession

from orchestrator.db.models import Base

from config.settings import settings

# Create async engine - DISABLE ECHO to reduce noise
engine = create_async_engine(
    settings.database_url,
    echo=False,  # Changed from True to False
    future=True,
    pool_pre_ping=True,  # Added: verify connections before using
    pool_recycle=3600,   # Added: recycle connections after 1 hour
)

# Create a session factory
AsyncSessionLocal = sessionmaker(
    autocommit=False, 
    autoflush=False, 
    bind=engine, 
    class_=AsyncSession,
    expire_on_commit=False  # Prevent object expiration after commit
)

async def init_db():
    """Initialize database tables"""
    async with engine.begin() as conn:
        # Create tables if they don't exist (safe for production)
        await conn.run_sync(Base.metadata.create_all)
    print("✅ Database tables initialized")

async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Dependency for getting database session"""
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()  # Auto-commit on success
        except Exception:
            await session.rollback()  # Rollback on error
            raise
        finally:
            await session.close()