"""Start the test API:  python -m api   (from the repo root). Docs at http://localhost:8000/docs"""

import os

import uvicorn

uvicorn.run("api.main:app", host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8000")))
