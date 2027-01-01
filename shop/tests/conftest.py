import pytest

from app.testing import running_shop


@pytest.fixture
async def shop():
    async with running_shop() as running:
        yield running
