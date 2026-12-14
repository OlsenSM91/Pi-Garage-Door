"""Stands in for ffmpeg: writes small JPEG-framed blobs to stdout every 50 ms."""
import os
import sys
import time

PATTERN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "testpattern.jpg")

args = sys.argv[1:]
if "--fail" in args:
    sys.stderr.write("fake ffmpeg: cannot open /dev/video0\n")
    sys.exit(1)
if "--ignore-term" in args:
    import signal

    signal.signal(signal.SIGTERM, signal.SIG_IGN)
die_after = int(args[args.index("--die-after") + 1]) if "--die-after" in args else None
out = sys.stdout.buffer
n = 0
try:
    while die_after is None or n < die_after:
        n += 1
        if "--pattern" in args:
            with open(PATTERN, "rb") as f:
                frame = f.read()
        else:
            frame = b"\xff\xd8\xff\xe0" + f"frame-{n}".encode() + b"\x00" * 200 + b"\xff\xd9"
        # write in two pieces to exercise the splitter's buffering
        out.write(frame[:7])
        out.flush()
        out.write(frame[7:])
        out.flush()
        time.sleep(0.05)
except (BrokenPipeError, OSError):
    pass
