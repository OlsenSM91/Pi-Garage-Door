"""Entrypoint for the garage door web app (run by garage-door.service).

Local development without a Pi:  GARAGE_FAKE_DOOR=1 CAMERA_FAKE=1 RP_ID=localhost python main.py
"""
import atexit
import os
import sys

import uvicorn
from dotenv import load_dotenv

from alerts import Alerter
from app import UVICORN_OPTIONS, create_app
from camera import CameraHub
from config import load_settings
from door import FakeDoor, GpioDoor

load_dotenv()
settings = load_settings(os.environ)

if os.getenv("GARAGE_FAKE_DOOR") == "1":
    door = FakeDoor()
else:
    door = GpioDoor()
    atexit.register(door.cleanup)

if os.getenv("CAMERA_FAKE") == "1":  # local development: synthetic frames
    here = os.path.dirname(os.path.abspath(__file__))
    camera = CameraHub([sys.executable, os.path.join(here, "tests", "fake_ffmpeg.py"), "--pattern"])
elif os.getenv("GARAGE_FAKE_DOOR") == "1":
    camera = None
else:
    camera = CameraHub.for_device(
        settings.camera_device, settings.camera_size, settings.camera_fps, settings.camera_quality
    )

app = create_app(settings, door, camera, Alerter(settings.discord_webhook_url))

if __name__ == "__main__":
    uvicorn.run(app, **UVICORN_OPTIONS)
