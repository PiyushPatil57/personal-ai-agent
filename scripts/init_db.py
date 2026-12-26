import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import Settings
from app.memory.store import Store


if __name__ == "__main__":
    settings = Settings()
    store = Store(settings.data_dir / "agent.sqlite3")
    print("Database ready; schema version", store.db.execute("PRAGMA user_version").fetchone()[0])
    store.close()
