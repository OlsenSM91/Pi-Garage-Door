"""Discord webhook alerts."""
import asyncio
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

    async def send(self, message: str) -> None:
        if not self.webhook_url:
            return
        content = (
            f"🚨 **Garage Door Security Alert**\n{message}\n"
            f"*Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}*"
        )
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                await client.post(
                    self.webhook_url, json={"content": content, "allowed_mentions": {"parse": []}}
                )
        except Exception as e:  # never let alerting break a request
            print(f"Failed to send Discord alert: {e}")

    def fire(self, message: str) -> None:
        """Send in the background without awaiting."""
        task = asyncio.get_running_loop().create_task(self.send(message))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
