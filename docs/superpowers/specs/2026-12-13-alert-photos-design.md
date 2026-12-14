# Camera photos in Discord door alerts — design (small change)

**Intent.** Steven wants door alerts on Discord to show what the garage looks like, so he can
see the door without opening the app. Vanity/nerdy, not critical: it must never cost the Pi much
or delay/drop an alert. (Later, the CV open/closed check will build on the same snapshot path.)

**Goals.** Door events carry a webcam photo. Account/security alerts stay text-only.
**Non-goals.** Photos on login/passkey/CSRF alerts; editing messages (needs a bot token); video.
**Anti-goals.** An alert that is late, missing, or blocks the button because the camera failed.

**Approaches considered.**
- A (chosen by Steven): door events only; "activated" sends one message ~15 s after the press so
  the photo shows the result; left-open/still-open/closed/relay-failed photograph immediately.
- B: door events, photo at the instant of the alert ("activated" photo shows the old state).
- C: photos on every alert (mostly noise).
- Rejected mechanics: text now + photo as a 2nd message (double notifications); edit message later
  (webhook can't, needs bot token).

**Decided.**
- `Alerter.send(message, photo: bytes | None = None)`: with a photo, POST multipart
  (`payload_json` + `files[0]` = `garage.jpg`, `image/jpeg`), still `allowed_mentions: {"parse": []}`;
  without, unchanged JSON.
- App helper `send_door_alert(alerter, camera, message, delay=0.0)`: sleep `delay`, take
  `camera.snapshot(timeout=3)` (None camera / exception / None frame → no photo), then send.
- Used by: left open, still open, closed (monitor, immediate); relay trigger failed (immediate,
  background); door activated (background, `delay = ALERT_PHOTO_DELAY`, default 15 s).
- Setting `ALERT_PHOTO_DELAY` (seconds, float, default 15).
- Background sends are tracked so they aren't garbage-collected mid-flight.

**Builder's calls.** Test structure; logging wording.
