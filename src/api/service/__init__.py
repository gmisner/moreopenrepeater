"""RepeaterService facade and feature collaborators."""
from playout.tts import spoken_time

from .facade import RepeaterService
from .core_handle import ApiCoreHandle, CoreHandle
from .protocols import AudioOutput, PatchCalls
from .snapshot import (
    LINK_ARC_ALLSTAR_NODE,
    LINK_ARC_DMR_GW_NODE,
    LINK_ARC_ECHOLINK_NODE,
    LINK_ARC_NODE,
    LINK_AUDIO_NODE,
    LINK_DMR_NODE,
    LINK_RADIO_NODE,
    MAX_HELD_ANNOUNCEMENTS,
    StatusSnapshot,
    WEATHER_SUMMARY_MAX,
    announcements_from_snapshot,
    config_from_snapshot,
    macros_from_snapshot,
    talking_clock_text,
)

__all__ = [
    "AudioOutput",
    "ApiCoreHandle",
    "CoreHandle",
    "LINK_ARC_ALLSTAR_NODE",
    "LINK_ARC_DMR_GW_NODE",
    "LINK_ARC_ECHOLINK_NODE",
    "LINK_ARC_NODE",
    "LINK_AUDIO_NODE",
    "LINK_DMR_NODE",
    "LINK_RADIO_NODE",
    "MAX_HELD_ANNOUNCEMENTS",
    "PatchCalls",
    "RepeaterService",
    "StatusSnapshot",
    "WEATHER_SUMMARY_MAX",
    "announcements_from_snapshot",
    "config_from_snapshot",
    "macros_from_snapshot",
    "spoken_time",
    "talking_clock_text",
]
