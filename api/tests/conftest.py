import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

# Importing api.main builds the default app: point it at a throwaway database, without demo data.
os.environ.setdefault("DB_PATH", str(Path(tempfile.mkdtemp()) / "import-time.db"))
os.environ.setdefault("SEED_DEMO", "0")
# Webhook calls to 127.0.0.1 must never go through an HTTP proxy.
for name in ("NO_PROXY", "no_proxy"):
    os.environ[name] = "127.0.0.1,localhost"
