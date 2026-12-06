import os

# Point the app at the test database before anything imports settings.
os.environ.setdefault("PAHUNCH_ENV", "test")
os.environ.setdefault("PAHUNCH_DATABASE_URL", "postgresql+psycopg://pahunch:pahunch@localhost:5432/pahunch_test")
os.environ.setdefault("PAHUNCH_GEMINI_BACKEND", "fake")

import subprocess
import sys
from pathlib import Path

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import get_settings
from app.data.db import dispose_engine, get_sessionmaker
from app.data.models import Driver, Order
from app.data.seed import reset_demo_data
from app.main import create_app

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session", autouse=True)
def migrated_database():
    """Build the test schema with the real Alembic migrations (also proves they work)."""
    env = {**os.environ}
    subprocess.run([sys.executable, "-m", "alembic", "downgrade", "base"], cwd=BACKEND, env=env, check=True, capture_output=True)
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, env=env, check=True, capture_output=True)
    yield


@pytest_asyncio.fixture
async def session():
    """Fresh demo data for every test."""
    await dispose_engine()
    async with get_sessionmaker()() as s:
        await reset_demo_data(s)
    async with get_sessionmaker()() as s:
        yield s
    await dispose_engine()


@pytest_asyncio.fixture
async def ravi(session):
    return (await session.execute(select(Driver).where(Driver.code == "D-101"))).scalar_one()


@pytest_asyncio.fixture
async def orders(session):
    rows = (await session.execute(select(Order))).unique().scalars().all()
    return {o.code: o for o in rows}


@pytest.fixture
def client():
    get_settings.cache_clear()
    with TestClient(create_app()) as c:
        yield c
