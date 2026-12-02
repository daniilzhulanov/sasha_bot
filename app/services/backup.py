import asyncio
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from aiogram.types import FSInputFile
from sqlalchemy.engine import make_url

BACKUP_RECIPIENT = 639361228


def create_sqlite_backup(source: Path, destination: Path):
    # SQLite's online backup API includes committed WAL data consistently.
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as src:
        with closing(sqlite3.connect(destination)) as dst:
            src.backup(dst)


async def send_database_backup(bot, database_url):
    url = make_url(database_url)
    if url.get_backend_name() != "sqlite" or not url.database or url.database == ":memory:":
        raise ValueError("Кнопка резервной копии доступна для файловой базы SQLite.")
    source = Path(url.database)
    if not source.is_file():
        raise ValueError("Файл базы данных не найден.")
    with TemporaryDirectory(prefix="sashabot-backup-") as folder:
        destination = Path(folder) / "bot.db"
        await asyncio.to_thread(create_sqlite_backup, source, destination)
        await bot.send_document(
            BACKUP_RECIPIENT, FSInputFile(destination, filename="bot.db"),
            caption="💾 Резервная копия базы данных бота.",
        )
