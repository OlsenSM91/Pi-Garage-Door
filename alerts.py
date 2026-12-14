"""Discord webhook alerts."""
import asyncio
import json
from datetime import datetime

import httpx


def sanitize(text: str, limit: int = 64) -> str:
    """Make an untrusted string safe to embed in a Discord message."""
    cleaned = str(text).replace("`", "").replace("\r", "").replace("\n", "").replace("@", "@\u200b")
    if len(cleaned) > limit:
        cleaned = cleaned[: limit - 1] + "…"
    return cleaned


class Alerter:
    def __init__(self, webhook_url: str | None):
        self.webhook_url = webhook_url
        self._tasks: set[asyncio.Task] = set()
        self._closing = asyncio.Event()

    async def send(self, message: str, photo: bytes | None = None) -> None:
        """Post to Discord; a JPEG `photo` is attached as garage.jpg and shown inline."""
        if not self.webhook_url:
            return
        content = (
            f"🚨 **Garage Door Security Alert**\n{message}\n"
            f"*Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}*"
        )
        try:
            payload = {"content": content, "allowed_mentions": {"parse": []}}
            async with httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=5.0)) as client:
                if photo:
                    try:
                        r = await client.post(
                            self.webhook_url,
                            data={"payload_json": json.dumps(payload)},
                            files={"files[0]": ("garage.jpg", photo, "image/jpeg")},
                        )
                        if 200 <= getattr(r, "status_code", 200) < 300:
                            return
                        print(f"Discord rejected alert photo ({r.status_code}); sending text only")
                    except Exception as e:
                        print(f"Alert photo upload failed ({e}); sending text only")
                await client.post(self.webhook_url, json=payload)
        except Exception as e:  # never let alerting break a request
            print(f"Failed to send Discord alert: {e}")

    async def send_with_photo(self, message: str, camera, delay: float = 0.0) -> None:
        """Wait `delay` seconds, grab a camera frame and send; any camera trouble → text only."""
        if delay:
            try:  # cut the wait short on shutdown so the alert still goes out
                await asyncio.wait_for(self._closing.wait(), delay)
            except asyncio.TimeoutError:
                pass
        photo = None
        if camera is not None and self.webhook_url and not self._closing.is_set():
            try:
                photo = await camera.snapshot(timeout=3.0)
            except Exception as e:  # the alert matters more than the picture
                print(f"Alert photo failed: {e}")
        await self.send(message, photo=photo)

    def fire(self, message: str, camera=None, delay: float = 0.0) -> None:
        """Send in the background without awaiting (with a camera photo if `camera` is given)."""
        coro = self.send_with_photo(message, camera, delay) if camera is not None else self.send(message)
        task = asyncio.get_running_loop().create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def aclose(self, timeout: float = 5.0) -> None:
        """On shutdown: release delayed alerts (text only) and give pending sends `timeout` s."""
        self._closing.set()
        if self._tasks:
            await asyncio.wait(set(self._tasks), timeout=timeout)
