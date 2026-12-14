"""Audio devices, boards, levels, and engine API models."""
from __future__ import annotations

from typing import Literal, Optional, Any

from pydantic import BaseModel, Field

from .config import ConfigResponse

class AudioPreviewRequest(BaseModel):
    """Render `clip` as it would sound with `config` (unsaved dashboard
    edits) layered over the saved configuration."""

    clip: str = Field(min_length=1)
    config: dict[str, Any] = {}
    net: bool = False  # as it would sound during a net


class TestPttRequest(BaseModel):
    """Key hardware PTT briefly so an operator can watch the radio's TX light."""

    side: Literal["local", "link"] = "local"
    seconds: float = Field(2.0, ge=0.5, le=5.0)


class TestPttResponse(BaseModel):
    ok: bool = True
    side: Literal["local", "link"]
    seconds: float


class TTSVoiceOption(BaseModel):
    id: str
    label: str
    locale: str
    locale_label: str
    gender: str


class TTSInfoResponse(BaseModel):
    engine: Optional[str]
    voices: list[TTSVoiceOption] = []
    min_speed: float = 0.5
    max_speed: float = 2.0
    default_speed: float = 1.0

class AudioDeviceResponse(BaseModel):
    name: str
    inputs: int
    outputs: int
    default_samplerate: float
    card: Optional[int] = None
    stable_id: Optional[str] = None


class SerialPortResponse(BaseModel):
    path: str
    target: str  # the device a /dev/serial/by-id name points at


class BoardResponse(BaseModel):
    id: str
    name: str
    maker: str
    kind: Literal["usb", "pi"]
    notes: str
    device_hints: list[str]
    two_port: bool
    mixer: list[tuple[str, str]]
    unsupported: Optional[str]


class BoardApplyRequest(BaseModel):
    input_device: Optional[str] = Field(default=None, max_length=200)
    output_device: Optional[str] = Field(default=None, max_length=200)
    link_input_device: Optional[str] = Field(default=None, max_length=200)
    link_output_device: Optional[str] = Field(default=None, max_length=200)
    set_mixer: bool = True


class MixerResultResponse(BaseModel):
    card: int
    control: str
    value: str
    error: Optional[str]


class BoardApplyResponse(BaseModel):
    config: ConfigResponse
    mixer: list[MixerResultResponse]
    # Sound devices whose ALSA card couldn't be found, so their levels weren't set.
    mixer_skipped: list[str]


class SoundLevelResponse(BaseModel):
    side: Literal["input", "output", "link_input", "link_output"]
    card: int
    control: str
    min: int
    max: int
    value: int
    db: Optional[float]
    saved: bool  # set again whenever the engine opens the card
    kind: Literal["volume", "switch"] = "volume"  # ALSA switch (e.g. Auto Gain Control)


class SoundLevelsResponse(BaseModel):
    levels: list[SoundLevelResponse]
    # Why a side has no levels: the system default device, or amixer failing.
    notes: list[str]


class SoundLevelUpdateRequest(BaseModel):
    side: Literal["input", "output", "link_input", "link_output"]
    control: str = Field(min_length=1, max_length=60)
    value: int = Field(ge=0, le=100000)


class LinkAudioResponse(BaseModel):
    configured: bool
    running: bool
    error: Optional[str]
    node: Optional[str]
    keyed: bool

class CtcssToneStrength(BaseModel):
    require_ctcss_hz: Optional[float]
    required_tone_magnitude: Optional[float]
    strongest_sub300_hz: Optional[float]
    strongest_sub300_magnitude: Optional[float]
    decoded_ctcss_hz: Optional[float]


class ReceiverOpeningResponse(BaseModel):
    started_at: float
    duration: float
    open_db: float
    peak_db: float
    strongest_hz: Optional[float]
    tone_share: float
    ctcss_hz: Optional[float]
    required_tone_hz: Optional[float] = None
    required_tone_magnitude_peak: Optional[float] = None
    strongest_sub300_hz: Optional[float] = None
    strongest_sub300_magnitude_peak: Optional[float] = None
    dtmf_digits: str
    after_tx: Optional[float]  # 0 = while the repeater was transmitting; None = not in the last minute


class AudioGlitchResponse(BaseModel):
    at: float
    last_at: float  # the same glitch repeating within a second joins one entry
    counter: Literal["dropped_input_blocks", "starved_output_blocks", "input_overflows", "output_underflows"]
    count: int
    state: str  # the controller's state
    transmitting: bool


class AudioEngineResponse(BaseModel):
    enabled: bool
    running: bool
    error: Optional[str]
    ptt_error: Optional[str] = None  # the hardware PTT line failed to key or release (see LiveAudio.status)
    retry_in_seconds: Optional[float] = None  # until the engine tries to start again after a failure
    stream_restarts: int = 0  # times the audio was reopened after a drop, since the core started
    input_device: str
    output_device: str
    sample_rate: int
    device_sample_rate: Optional[int]
    rx_level_db: float
    cos_open: bool
    ctcss_hz: Optional[float]
    require_ctcss_hz: Optional[float] = None
    ctcss_tone_strength: Optional[CtcssToneStrength] = None
    transmitting: bool
    dropped_input_blocks: int
    starved_output_blocks: int
    input_overflows: int = 0
    output_underflows: int = 0
    hardware_ptt: Optional[str]  # "cm108", "gpio" or "serial"
    listeners: int = 0
    lost_for_seconds: Optional[float] = None  # the sound card dropped out under a running engine and is not back


class AudioDiagnosticsCounters(BaseModel):
    available: bool  # False: the status could not be read (the core is away)
    enabled: bool
    running: bool
    error: Optional[str]
    sample_rate: Optional[int]
    device_sample_rate: Optional[int]
    rx_level_db: float
    transmitting: bool
    dropped_input_blocks: int
    starved_output_blocks: int
    input_overflows: int
    output_underflows: int


class AudioDiagnosticsRepeater(AudioDiagnosticsCounters):
    cos_open: bool
    controller_state: Optional[str]
    require_ctcss_hz: Optional[float] = None
    ctcss_tone_strength: Optional[CtcssToneStrength] = None
    retry_in_seconds: Optional[float]
    lost_for_seconds: Optional[float]
    stream_restarts: int = 0  # times the audio was reopened (tried again) after a drop, since the core started
    glitch_events: list[AudioGlitchResponse]  # newest first


class AudioDiagnosticsLinkedRadio(AudioDiagnosticsCounters):
    receiving: bool
    stream_restarted_seconds_ago: Optional[float]
    stream_restarts: int = 0  # times the audio was reopened (tried again) after a drop, since the core started
    ptt_keyed_count: int = 0  # times the linked radio was keyed since the core started
    ptt_last_keyed_seconds_ago: Optional[float] = None  # None: it has not keyed yet


class AudioCrossingDirection(BaseModel):
    waiting_blocks: int  # 20 ms blocks the sending engine has handed over, not yet moved by the pump
    overwritten_blocks: int  # blocks the pump was too late for (the event loop fell behind)
    moved_blocks: int = 0  # blocks the pump has carried across; zero overwritten means little if this is zero
    last_moved_seconds_ago: Optional[float] = None  # None: nothing has crossed since the link started
    queued_ms: float  # audio waiting to be played by the receiving engine
    dropped_ms: float  # audio the receiving engine threw away for running too far behind
    played_ms: float = 0.0  # audio the receiving engine has played out (its transmit side)


class AudioCrossing(BaseModel):
    repeater_to_link: AudioCrossingDirection
    link_to_repeater: AudioCrossingDirection


class AudioLinkKeyup(BaseModel):
    id: int
    started_at: float  # seconds since the epoch
    keyed_ms: int
    voice_ms: int  # voice offered to the linked radio during the key-up; its own CTCSS tone is not counted
    peak_db: float  # loudest voice block, -120 when there was none
    in_progress: bool
    result: Literal["voice", "no_voice"]


class AudioDiagnosticsMeta(BaseModel):
    live_audio_enabled: bool
    link_radio_enabled: bool
    utc_offset_minutes: int = 0  # the radio's own time zone
    hints: list[str]  # stream drops and restarts already tracked, in plain words


class AudioDiagnosticsResponse(BaseModel):
    version: int
    generated_at: float
    repeater: AudioDiagnosticsRepeater
    linked_radio: AudioDiagnosticsLinkedRadio
    crossing: Optional[AudioCrossing]  # None while the linked radio is not running
    link_keyups: list[AudioLinkKeyup] = []  # newest first
    meta: AudioDiagnosticsMeta


class AudioScoreResponse(BaseModel):
    """Summary stats for a fixed RX clip (live record or uploaded WAV)."""

    duration_seconds: float
    sample_rate: int
    peak_dbfs: float
    rms_dbfs: float
    median_block_dbfs: float
    clipping: bool
    ctcss_hz: Optional[float]
    strongest_hz: Optional[float]
    tone_share: float
    notes: list[str]


class TroubleshootSampleRequest(BaseModel):
    """Release one side's engine and record its input card directly for a few seconds."""

    side: Literal["local", "link"] = "local"
    seconds: float = Field(2.0, ge=1.0, le=5.0)


class TroubleshootSampleResponse(AudioScoreResponse):
    side: Literal["local", "link"]
    engine_restored: bool  # the side's engine was running again when the sample returned


class TroubleshootSide(BaseModel):
    """What the troubleshooter saw on one radio (all optional: steps can be skipped)."""

    running: Optional[bool] = None
    error: Optional[str] = Field(default=None, max_length=500)
    idle_rx_db: Optional[float] = None
    sample_rms_dbfs: Optional[float] = None
    keyed_rx_db: Optional[float] = None
    cos_opened: Optional[bool] = None
    peer_tx: Optional[bool] = None
    peer_receiving: Optional[bool] = None
    heard_rf: Optional[bool] = None


class TroubleshootVerdictRequest(BaseModel):
    side_under_test: Literal["local", "link"] = "local"
    link_enabled: bool = True
    roles_confirmed: Optional[bool] = None
    unplugged_role: Optional[Literal["local", "link"]] = None
    vanished_role: Optional[Literal["local", "link", "none"]] = None
    local: TroubleshootSide = TroubleshootSide()
    link: TroubleshootSide = TroubleshootSide()


class TroubleshootVerdictResponse(BaseModel):
    verdict: Literal["dead_digirig_rx", "rx_ok_cos_closed", "cos_ok_no_peer_tx", "roles_swapped", "healthy", "inconclusive"]
    side: Literal["local", "link"]
    title: str
    action: str
    reasons: list[str]
    idle: dict[str, Literal["dead", "quiet", "noise", "hot", "unknown"]]
