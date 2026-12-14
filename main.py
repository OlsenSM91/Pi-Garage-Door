"""Entrypoint for the garage door web app (run by garage-door.service).

Local development without a Pi:  GARAGE_FAKE_DOOR=1 RP_ID=localhost python main.py
"""
import atexit
import os

import uvicorn
from dotenv import load_dotenv

from alerts import Alerter
from app import create_app
from config import load_settings
from door import FakeDoor, GpioDoor

load_dotenv()
settings = load_settings(os.environ)

if os.getenv("GARAGE_FAKE_DOOR") == "1":
    door = FakeDoor()
else:
    door = GpioDoor()
    atexit.register(door.cleanup)

app = create_app(settings, door, None, Alerter(settings.discord_webhook_url))

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=3070, proxy_headers=False)
