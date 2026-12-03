import sqlite3
from contextlib import contextmanager
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
DATA = BASE / "data"
DATA.mkdir(exist_ok=True)
DB_PATH = DATA / "agrivision.db"

_MIGRATIONS = (
    (
        1,
        "create_core_schema",
        (
            """
            CREATE TABLE IF NOT EXISTS images(
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              filename TEXT NOT NULL, stored_name TEXT NOT NULL,
              category TEXT DEFAULT '', condition TEXT DEFAULT 'غير معروف',
              notes TEXT DEFAULT '', labeled INTEGER DEFAULT 0,
              created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS categories(
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              name TEXT NOT NULL UNIQUE
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS events(
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              action TEXT NOT NULL, detail TEXT DEFAULT '',
              created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS telemetry(
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              device_id TEXT, temperature REAL, humidity REAL,
              soil_moisture REAL, light_level REAL,
              payload TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS annotations(
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              image_id INTEGER NOT NULL REFERENCES images(id) ON DELETE CASCADE,
              category TEXT NOT NULL,
              x_center REAL NOT NULL CHECK(x_center >= 0 AND x_center <= 1),
              y_center REAL NOT NULL CHECK(y_center >= 0 AND y_center <= 1),
              width REAL NOT NULL CHECK(width > 0 AND width <= 1),
              height REAL NOT NULL CHECK(height > 0 AND height <= 1),
              created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS users(
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              username TEXT NOT NULL UNIQUE COLLATE NOCASE,
              password_hash TEXT NOT NULL,
              role TEXT NOT NULL CHECK(role IN ('admin','annotator','viewer')),
              is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1)),
              token_version INTEGER NOT NULL DEFAULT 0,
              created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """,
        ),
    ),
    (
        2,
        "add_dataset_model_and_job_registry",
        (
            """
            CREATE TABLE IF NOT EXISTS datasets(
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              name TEXT NOT NULL,
              version TEXT NOT NULL,
              data_yaml TEXT NOT NULL,
              fingerprint TEXT,
              status TEXT NOT NULL DEFAULT 'ready'
                CHECK(status IN ('ready','invalid','archived')),
              created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
              UNIQUE(name, version)
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS model_versions(
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              name TEXT NOT NULL,
              task TEXT NOT NULL,
              artifact_path TEXT NOT NULL UNIQUE,
              dataset_id INTEGER REFERENCES datasets(id) ON DELETE SET NULL,
              metrics_json TEXT NOT NULL DEFAULT '{}',
              is_active INTEGER NOT NULL DEFAULT 0 CHECK(is_active IN (0,1)),
              created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
              activated_at TEXT
            )
            """,
            """
            CREATE UNIQUE INDEX IF NOT EXISTS one_active_model_per_task
              ON model_versions(task) WHERE is_active = 1
            """,
            """
            CREATE TABLE IF NOT EXISTS training_jobs(
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              dataset_id INTEGER REFERENCES datasets(id) ON DELETE SET NULL,
              model_id INTEGER REFERENCES model_versions(id) ON DELETE SET NULL,
              model_name TEXT NOT NULL,
              status TEXT NOT NULL DEFAULT 'queued'
                CHECK(status IN ('queued','running','completed','failed','cancelled')),
              epochs INTEGER NOT NULL CHECK(epochs > 0),
              current_epoch INTEGER NOT NULL DEFAULT 0 CHECK(current_epoch >= 0),
              metrics_json TEXT NOT NULL DEFAULT '{}',
              error TEXT NOT NULL DEFAULT '',
              created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
              started_at TEXT,
              completed_at TEXT
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS predictions(
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              image_id INTEGER NOT NULL REFERENCES images(id) ON DELETE CASCADE,
              model_id INTEGER REFERENCES model_versions(id) ON DELETE SET NULL,
              detections_json TEXT NOT NULL,
              created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS knowledge_items(
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              kind TEXT NOT NULL,
              crop TEXT NOT NULL DEFAULT '',
              title TEXT NOT NULL,
              content TEXT NOT NULL,
              source TEXT NOT NULL DEFAULT '',
              verified INTEGER NOT NULL DEFAULT 0 CHECK(verified IN (0,1)),
              created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS devices(
              device_id TEXT PRIMARY KEY,
              display_name TEXT NOT NULL DEFAULT '',
              is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1)),
              created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS app_settings(
              key TEXT PRIMARY KEY,
              value TEXT NOT NULL,
              updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_images_created_at ON images(created_at)",
            "CREATE INDEX IF NOT EXISTS idx_telemetry_created_at ON telemetry(created_at)",
            "CREATE INDEX IF NOT EXISTS idx_annotations_image_id ON annotations(image_id)",
            "CREATE INDEX IF NOT EXISTS idx_predictions_image_id ON predictions(image_id)",
            "CREATE INDEX IF NOT EXISTS idx_training_jobs_status ON training_jobs(status)",
        ),
    ),
)


@contextmanager
def connect():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    try:
        yield con
        con.commit()
    finally:
        con.close()


def init_db():
    with connect() as c:
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations(
              version INTEGER PRIMARY KEY,
              name TEXT NOT NULL,
              applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        c.execute("BEGIN IMMEDIATE")
        applied = {
            row["version"]
            for row in c.execute("SELECT version FROM schema_migrations")
        }
        for version, name, statements in _MIGRATIONS:
            if version in applied:
                continue
            for statement in statements:
                c.execute(statement)
            c.execute(
                "INSERT INTO schema_migrations(version,name) VALUES(?,?)",
                (version, name),
            )

        defaults = [
            "نباتات",
            "خضروات",
            "فواكه",
            "أمراض نباتية",
            "آفات وحشرات",
            "مراحل النمو",
            "أعشاب ضارة",
            "جودة الأغذية",
            "التربة والبيئة",
            "معدات زراعية",
        ]
        for name in defaults:
            c.execute("INSERT OR IGNORE INTO categories(name) VALUES(?)", (name,))


def event(action, detail=""):
    with connect() as c:
        c.execute("INSERT INTO events(action,detail) VALUES(?,?)", (action, detail))
