import os

DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./amos.db")
APP_ORIGIN = os.environ.get("APP_ORIGIN", "http://localhost:8000")
LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO")
