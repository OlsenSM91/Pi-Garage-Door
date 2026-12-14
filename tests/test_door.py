from door import FakeDoor


async def test_fake_door_counts_pulses():
    d = FakeDoor(open=True)
    await d.pulse(0)
    assert d.pulses == 1 and d.is_open()
