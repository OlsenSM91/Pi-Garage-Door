"""USB webcam -> MJPEG stream, shared by all viewers.

ffmpeg copies the camera's native MJPEG frames to stdout (no re-encoding).
It starts when the first viewer arrives and stops `idle_timeout` seconds
after the last one leaves.
"""
import asyncio
import contextlib
import re
import subprocess
from typing import AsyncGenerator, AsyncIterator, Awaitable, Callable

SOI = b"\xff\xd8"
EOI = b"\xff\xd9"
BOUNDARY = "frame"


class MjpegSplitter:
    """Splits a byte stream of concatenated JPEGs into whole frames."""

    MAX_BUFFER = 8 * 1024 * 1024

    def __init__(self):
        self._buf = bytearray()

    def feed(self, chunk: bytes) -> list[bytes]:
        self._buf += chunk
        frames: list[bytes] = []
        while True:
            start = self._buf.find(SOI)
            if start < 0:
                # keep a trailing 0xFF in case it's the first half of an SOI
                del self._buf[: max(len(self._buf) - 1, 0)]
                if self._buf and self._buf[-1] != 0xFF:
                    self._buf.clear()
                break
            if start:
                del self._buf[:start]
            end = self._buf.find(EOI, 2)
            if end < 0:
                if len(self._buf) > self.MAX_BUFFER:  # corrupt stream; resync
                    self._buf.clear()
                break
            frames.append(bytes(self._buf[: end + 2]))
            del self._buf[: end + 2]
        return frames


def pick_size(v4l2_formats_ext: str, preferred: str, fallback: str = "640x480") -> str:
    """Use `preferred` only if the camera offers it as MJPG."""
    sizes: dict[str, set[str]] = {}
    fmt = None
    for line in v4l2_formats_ext.splitlines():
        m = re.search(r"\[\d+\]:\s*'(\w+)'", line)
        if m:
            fmt = m.group(1)
            continue
        m = re.search(r"Size:\s*Discrete\s+(\d+x\d+)", line)
        if m and fmt:
            sizes.setdefault(fmt, set()).add(m.group(1))
    return preferred if preferred in sizes.get("MJPG", set()) else fallback


class CameraHub:
    def __init__(self, command: list[str], idle_timeout: float = 10.0):
        self.command = command
        self.idle_timeout = idle_timeout
        self._proc: asyncio.subprocess.Process | None = None
        self._reader: asyncio.Task | None = None
        self._idle: asyncio.Task | None = None
        self._cond: asyncio.Condition | None = None
        self._latest: bytes | None = None
        self._seq = 0
        self._viewers = 0
        self._lock: asyncio.Lock | None = None

    @classmethod
    def for_device(
        cls, device: str, size: str, fps: int, quality: int = 8, idle_timeout: float = 10.0
    ) -> "CameraHub":
        try:
            out = subprocess.run(
                ["v4l2-ctl", "--list-formats-ext", "-d", device],
                capture_output=True, text=True, timeout=5,
            ).stdout
            chosen = pick_size(out, size) if out else size
        except (OSError, subprocess.SubprocessError):
            chosen = size
        command = [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-f", "v4l2", "-input_format", "mjpeg", "-video_size", chosen, "-framerate", str(fps),
            "-i", device,
        ]
        if quality > 0:
            # The C270's own JPEGs are ~115 KB at 720p; re-encoding roughly halves that.
            command += ["-c:v", "mjpeg", "-q:v", str(quality)]
        else:
            command += ["-c:v", "copy", "-bsf:v", "mjpeg2jpeg"]  # add standard Huffman tables
        command += ["-f", "mjpeg", "pipe:1"]
        print(f"Camera: {device} at {chosen} @ {fps}fps, quality {quality or 'passthrough'}", flush=True)
        return cls(command, idle_timeout)

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.returncode is None and self._reader is not None \
            and not self._reader.done()

    def _sync(self) -> tuple[asyncio.Condition, asyncio.Lock]:
        if self._cond is None:
            self._cond = asyncio.Condition()
            self._lock = asyncio.Lock()
        return self._cond, self._lock  # type: ignore[return-value]

    async def _spawn(self) -> None:
        self._proc = await asyncio.create_subprocess_exec(
            *self.command, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            stdin=asyncio.subprocess.DEVNULL,
        )
        self._reader = asyncio.create_task(self._read(self._proc))

    async def _ensure_started(self) -> None:
        _, lock = self._sync()
        async with lock:
            if not self.running:
                await self._stop_process()
                self._latest = None
                try:
                    await self._spawn()
                except OSError as e:
                    print(f"Camera failed to start: {e}")
                    self._proc = None

    async def _read(self, proc: asyncio.subprocess.Process) -> None:
        cond, _ = self._sync()
        splitter = MjpegSplitter()
        assert proc.stdout is not None
        try:
            while True:
                chunk = await proc.stdout.read(65536)
                if not chunk:
                    break
                frames = splitter.feed(chunk)
                if frames:
                    async with cond:
                        self._latest = frames[-1]
                        self._seq += 1
                        cond.notify_all()
        finally:
            async with cond:
                self._latest = None
                self._seq += 1
                cond.notify_all()

    async def _stop_process(self) -> None:
        proc, reader = self._proc, self._reader
        self._proc = None
        self._reader = None
        # Shielded: if the caller is cancelled mid-stop (e.g. a viewer arrives while
        # the idle timer is stopping ffmpeg), the terminate -> kill sequence still finishes.
        await asyncio.shield(self._terminate(proc, reader))

    @staticmethod
    async def _terminate(proc: "asyncio.subprocess.Process | None", reader: "asyncio.Task | None") -> None:
        if proc is not None and proc.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), 3)
            except asyncio.TimeoutError:
                with contextlib.suppress(ProcessLookupError):
                    proc.kill()
                await proc.wait()
        if reader is not None and not reader.done():
            reader.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await reader

    def _viewer_joined(self) -> None:
        self._viewers += 1
        if self._idle is not None:
            self._idle.cancel()
            self._idle = None

    def _viewer_left(self) -> None:
        self._viewers -= 1
        if self._viewers == 0:
            self._idle = asyncio.create_task(self._idle_stop())

    async def _idle_stop(self) -> None:
        await asyncio.sleep(self.idle_timeout)
        if self._viewers == 0:
            _, lock = self._sync()
            async with lock:
                if self._viewers == 0:
                    await self._stop_process()

    async def frames(self) -> AsyncGenerator[bytes, None]:
        cond, _ = self._sync()
        self._viewer_joined()
        try:
            await self._ensure_started()
            last = self._seq
            if self._latest is not None:
                yield self._latest
            while True:
                async with cond:
                    await cond.wait_for(lambda: self._seq != last or not self.running)
                    if self._seq == last or self._latest is None:
                        return  # process ended
                    last, frame = self._seq, self._latest
                yield frame
        finally:
            self._viewer_left()

    async def snapshot(self, timeout: float = 3.0) -> bytes | None:
        async def first() -> bytes | None:
            async with contextlib.aclosing(self.frames()) as frames:
                async for frame in frames:
                    return frame
            return None

        try:
            return await asyncio.wait_for(first(), timeout)
        except asyncio.TimeoutError:
            return None

    async def close(self) -> None:
        if self._idle is not None:
            self._idle.cancel()
            self._idle = None
        if self._cond is not None:
            await self._stop_process()


async def multipart_stream(
    hub: CameraHub,
    is_disconnected: Callable[[], Awaitable[bool]],
    authorized: Callable[[], bool] | None = None,
    recheck_every: float = 30.0,
) -> AsyncIterator[bytes]:
    """Yield multipart parts. `authorized` is re-checked every `recheck_every`
    seconds so a revoked or expired session stops receiving frames."""
    loop = asyncio.get_running_loop()
    next_check = loop.time() + recheck_every
    frames = hub.frames()
    try:
        async for frame in frames:
            if await is_disconnected():
                break
            if authorized is not None and loop.time() >= next_check:
                if not authorized():
                    break
                next_check = loop.time() + recheck_every
            yield (
                f"--{BOUNDARY}\r\nContent-Type: image/jpeg\r\nContent-Length: {len(frame)}\r\n\r\n".encode()
                + frame + b"\r\n"
            )
    finally:
        await frames.aclose()
