import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _lines(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as f:
        return [ln.split("#")[0].strip() for ln in f if ln.split("#")[0].strip()]


def test_every_requirement_has_upper_bound():
    for line in _lines("requirements.txt"):
        spec = line.split(";")[0]
        assert re.search(r"<\s*\d", spec), f"no upper bound: {line}"
        assert re.search(r">=\s*\d", spec), f"no lower bound: {line}"


def test_dev_requirements_include_runtime():
    assert "-r requirements.txt" in _lines("requirements-dev.txt")


def test_gpio_only_on_pi():
    gpio = [ln for ln in _lines("requirements.txt") if ln.startswith("rpi-lgpio")]
    assert gpio and 'platform_machine == "aarch64"' in gpio[0].replace("'", '"').replace('=="', '== "')
