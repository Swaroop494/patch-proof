"""python -m app.common.migrate"""

import asyncio
import os

import asyncpg

from app.common.db import migrate


async def main() -> None:
    connection = await asyncpg.connect(os.environ["DATABASE_URL"])
    try:
        await migrate(connection)
    finally:
        await connection.close()


if __name__ == "__main__":
    asyncio.run(main())
