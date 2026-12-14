"""Garage door hardware: relay pulse + open/closed sensor."""
import asyncio
from typing import Protocol


class Door(Protocol):
    def is_open(self) -> bool: ...

    async def pulse(self, seconds: float = 0.5) -> None: ...


class GpioDoor:
    """Real hardware via RPi.GPIO (rpi-lgpio on the Pi 5)."""

    def __init__(self, relay_pin: int = 17, sensor_pin: int = 27):
        import RPi.GPIO as GPIO  # imported lazily so tests run off-Pi

        self._gpio = GPIO
        self.relay_pin = relay_pin
        self.sensor_pin = sensor_pin
        GPIO.setmode(GPIO.BCM)
        GPIO.setwarnings(False)
        GPIO.setup(relay_pin, GPIO.OUT)
        GPIO.output(relay_pin, GPIO.LOW)
        # Sensor is LOW when closed, HIGH when open (pull-up).
        GPIO.setup(sensor_pin, GPIO.IN, pull_up_down=GPIO.PUD_UP)

    def is_open(self) -> bool:
        return self._gpio.input(self.sensor_pin) == self._gpio.HIGH

    async def pulse(self, seconds: float = 0.5) -> None:
        self._gpio.output(self.relay_pin, self._gpio.HIGH)
        try:
            await asyncio.sleep(seconds)
        finally:
            self._gpio.output(self.relay_pin, self._gpio.LOW)

    def cleanup(self) -> None:
        self._gpio.cleanup()


class FakeDoor:
    """In-memory door for tests and local development."""

    def __init__(self, open: bool = False):
        self.open = open
        self.pulses = 0

    def is_open(self) -> bool:
        return self.open

    async def pulse(self, seconds: float = 0.5) -> None:
        self.pulses += 1
        await asyncio.sleep(seconds)
