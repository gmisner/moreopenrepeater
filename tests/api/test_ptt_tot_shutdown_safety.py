"""Radio-safety behaviors from the stage-1 inventory (issue #252, parent #221).

Simulation only unless noted. Complements #245 loop hardening, #246 transmit
limits, and existing CM108 startup unkey tests in ``test_live_audio``.
"""
from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.app import create_app
from api.assets import AudioAssetStore
from api.gpio import GpioControl, GpioError, parse_gpio_command
from api.runtime import RuntimeBuilder
from api.service import RepeaterService
from api.watchdog import Watchdog
from audio_io.cm108 import CM108Interface
from controller.state_machine import RepeaterConfig

from test_live_audio import FakeHeader, make_live


def _runtime_with_recorded_unkey(monkeypatch):
    clock = {"now": 100.0}
    watchdog = Watchdog(notify=lambda message: True, clock=lambda: clock["now"], stall_seconds=10)
    runtime = RuntimeBuilder(watchdog=watchdog, start_background_tick=False).build()
    released = []

    original_main = runtime.live_audio.release_ptt
    original_link = runtime.link_radio.release_ptt

    def main_release():
        released.append("main")
        try:
            original_main()
        except Exception:
            pass

    def link_release():
        released.append("link")
        try:
            original_link()
        except Exception:
            pass

    monkeypatch.setattr(runtime.live_audio, "release_ptt", main_release)
    monkeypatch.setattr(runtime.link_radio, "release_ptt", link_release)
    return runtime, watchdog, clock, released


def test_the_runtime_wires_a_controller_tick_stall_to_release_both_radios(monkeypatch):
    """``CoreRuntime`` sets ``watchdog.on_stall`` to unkey live and link PTT before restart."""
    runtime, watchdog, clock, released = _runtime_with_recorded_unkey(monkeypatch)
    runtime.core_runtime.last_tick[0] = 100.0
    clock["now"] = 111.0  # 11 s without a controller tick
    assert watchdog.check() is False
    assert released == ["main", "link"]
    assert watchdog.stalled == "controller"


def test_the_runtime_wires_a_link_radio_engine_stall_to_release_both_radios(monkeypatch):
    _runtime, watchdog, clock, released = _runtime_with_recorded_unkey(monkeypatch)
    stalled_at = 50.0
    for index, (name, _) in enumerate(watchdog._watched):
        if name == "link radio audio engine":
            watchdog._watched[index] = (name, lambda: stalled_at)
            break
    clock["now"] = 61.0
    assert watchdog.check() is False
    assert released == ["main", "link"]
    assert watchdog.stalled == "link radio audio engine"


def test_put_gpio_on_the_cm108_ptt_pin_is_refused(tmp_path):
    """GPIO3 is the CM108 PTT line; the spare-GPIO API must not drive it."""

    class FakeHidraw:
        def write_report(self, report):
            self.last = report

        def get_input_report(self, length):
            return bytes(4)

    device = FakeHidraw()
    service = RepeaterService(config=RepeaterConfig(gpio_pins={"1": {"mode": "output", "name": "Fan"}}))
    gpio = GpioControl(service, CM108Interface(device))
    app = create_app(
        service=service,
        start_background_tick=False,
        assets_store=AudioAssetStore(Path(tempfile.mkdtemp()) / "audio"),
        log_path=tmp_path / "test.log",
        gpio=gpio,
    )

    async def via_api():
        gpio.start()
        try:
            with TestClient(app) as client:
                response = client.put("/api/gpio/3", json={"on": True})
                assert response.status_code == 409
                assert "GPIO3" in response.json()["detail"]
        finally:
            await gpio.stop()

    asyncio.run(via_api())

    with pytest.raises(ValueError):
        parse_gpio_command("3 on")

    gpio_direct = GpioControl(service, CM108Interface(FakeHidraw()))
    with pytest.raises(GpioError, match="GPIO3"):
        gpio_direct.set_output(3, True)


class FakeHidraw:
    def write_report(self, report):
        pass

    def get_input_report(self, length):
        return bytes(4)


def test_header_gpio_ptt_is_unkeyed_when_live_audio_recovers_the_engine():
    """Recovery after a stream death must confirm GPIO PTT idle before audio restarts."""
    header = FakeHeader()
    config = RepeaterConfig(
        audio_enabled=True,
        cos_source="gpio",
        cos_gpio_pin=27,
        cos_polarity="high",
        ptt_output="gpio",
        ptt_gpio_pin=17,
        ptt_polarity="high",
    )
    live, _service, _clock, _engines = make_live(config, header=header)
    live._recover_engine()  # opens a fresh GPIO line and must confirm PTT idle first
    assert header.pins[17].writes == [False]
    live.shutdown()


def test_serial_ptt_is_unkeyed_when_the_modem_line_opens():
    """Opening an active-high RTS/DTR output clears the line (see ``test_serial_lines``)."""
    import termios

    from audio_io.serial_lines import SerialLine

    class FakePort:
        def __init__(self, bits=termios.TIOCM_DTR | termios.TIOCM_RTS):
            self.bits = bits
            self.hangup_on_close = True

        def get(self):
            return self.bits

        def assert_bits(self, bits):
            self.bits |= bits

        def clear_bits(self, bits):
            self.bits &= ~bits

        def set_hangup_on_close(self, on):
            self.hangup_on_close = on

        def close(self):
            pass

    port = FakePort()
    SerialLine(port, "rts", output=True, active_low=False)
    assert not port.bits & termios.TIOCM_RTS
    assert port.hangup_on_close


def test_service_tot_unkeys_while_carrier_stays_up():
    """Controller time-out while COS is still active (simulation)."""
    clock = {"now": 0.0}
    service = RepeaterService(
        config=RepeaterConfig(tot_duration=2.0, hang_time=0.5, courtesy_tone_duration=0.1),
        clock=lambda: clock["now"],
    )
    service.simulate_cos(active=True)
    assert service.snapshot().ptt_active is True
    clock["now"] = 2.1
    service.tick()
    snap = service.snapshot()
    assert snap.state == "timeout"
    assert snap.ptt_active is False
    service.simulate_cos(active=True)
    assert service.snapshot().state == "timeout"

