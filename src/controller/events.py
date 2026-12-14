"""Plain-data events/commands shared across package boundaries.

The state machine only ever sees these types -- never sounddevice, hid, or
network client objects -- so it can be driven and tested with synthetic
event sequences alone.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Union


@dataclass(frozen=True)
class CtcssStrengthSnapshot:
    """Measured sub-audible tone levels at a moment (no audio content)."""

    required_tone_hz: Optional[float]
    required_tone_magnitude: Optional[float]
    strongest_sub300_hz: Optional[float]
    strongest_sub300_magnitude: Optional[float]
    decoded_ctcss_hz: Optional[float]


@dataclass(frozen=True)
class COSChanged:
    """Local carrier-operated squelch state changed."""

    active: bool
    ctcss_strength: Optional[CtcssStrengthSnapshot] = None


@dataclass(frozen=True)
class CTCSSChanged:
    """The currently-detected sub-audible tone changed (None = no tone)."""

    tone_hz: Optional[float]


@dataclass(frozen=True)
class ToneBurst:
    """A 1750 Hz access burst at least the configured length was heard."""


@dataclass(frozen=True)
class DTMFDigit:
    """A single DTMF digit was decoded from the receive audio."""

    digit: str


@dataclass(frozen=True)
class RemoteKeyed:
    """A linked node's transmitter keyed up or down."""

    node_id: str
    keyed: bool


@dataclass(frozen=True)
class LinkStateChanged:
    """A link to a remote node connected or disconnected."""

    node_id: str
    linked: bool


ControllerEvent = Union[COSChanged, CTCSSChanged, ToneBurst, DTMFDigit, RemoteKeyed, LinkStateChanged]


@dataclass(frozen=True)
class AssertPTT:
    """Key (or unkey) the local transmitter."""

    active: bool


@dataclass(frozen=True)
class PlayAudio:
    """Play a named audio clip (e.g. courtesy tone, timeout tone, station ID).

    `on_linked_radio`: also play the same clip on the Linked Radio TX (announcements
    that opted in, weather when wx_schedule_on_linked_radio is on, and station IDs
    when id_on_linked_radio is on). Other clips leave this false.
    """

    clip: str
    on_linked_radio: bool = False


@dataclass(frozen=True)
class SendLinkCommand:
    """Send a command to the network link layer (e.g. connect/disconnect a node)."""

    node_id: str
    command: str


@dataclass(frozen=True)
class RunAction:
    """A local repeater function triggered by a DTMF macro (talking clock,
    transmitter disable, ...). The service layer carries it out."""

    action: str
    argument: str = ""
    pattern: str = ""  # the macro that ran it


@dataclass(frozen=True)
class DialPatch:
    """Place an autopatch phone call (digits only, not yet checked against the allowed numbers)."""

    number: str


@dataclass(frozen=True)
class HangupPatch:
    """End the autopatch call in progress."""


@dataclass(frozen=True)
class MailboxCommand:
    """Leave, play or delete voice mailbox messages (controller.mailbox)."""

    action: str  # "leave" | "play" | "delete"
    box: str
    pin: str = ""


@dataclass(frozen=True)
class CodedCommand:
    """A macro that needs a one-time code, with the code keyed after it. The
    service layer checks the code before carrying out `command`."""

    command: Union[SendLinkCommand, RunAction]
    pattern: str
    code: str


ControllerCommand = Union[AssertPTT, PlayAudio, SendLinkCommand, RunAction, DialPatch, HangupPatch, CodedCommand, MailboxCommand]
