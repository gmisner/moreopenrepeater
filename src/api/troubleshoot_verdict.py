"""Verdict for the Audio → Troubleshoot link / Digirig wizard (#440).

Pure: takes the readings the dashboard wizard gathered (role checks, the
unplug test, idle and keyed RX levels, COS, whether the other side keyed, what
the operator heard) and names one fixed outcome with the next thing to try.
No devices, no service: the dashboard posts a snapshot and tests feed fixtures.

The snapshot is a plain mapping shaped like `TroubleshootVerdictRequest`:

    {
      "side_under_test": "local" | "link",
      "link_enabled": bool,
      "roles_confirmed": bool | None,
      "unplugged_role": "local" | "link" | None,     # radio whose Digirig the operator unplugged
      "vanished_role": "local" | "link" | "none" | None,  # MOR role whose device disappeared
      "local": {...side...}, "link": {...side...},
    }

and each side:

    {
      "running": bool | None, "error": str | None,
      "idle_rx_db": float | None,       # typical rx_level_db with nothing on the air
      "sample_rms_dbfs": float | None,  # raw capture with the engine released
      "keyed_rx_db": float | None,      # strongest rx_level_db during the RX key-up step
      "cos_opened": bool | None,        # COS / receiving seen during that key-up
      "peer_tx": bool | None,           # the *other* side's TX asserted during it
      "peer_receiving": bool | None,    # the other side was itself receiving then
      "heard_rf": bool | None,          # operator heard this side's Key TX / Test ID
    }
"""
from __future__ import annotations

from typing import Any, Mapping, Optional

SILENCE_DB = -120.0
# At or below this the capture is digital silence: nothing is wired into the
# Digirig's input, or the radio's speaker/EXT SP output is muted or turned down.
DEAD_DB = -90.0
# A receiver idling with squelch open or a little hiss usually sits in this band.
IDLE_NOISE_LOW_DB = -70.0
IDLE_NOISE_HIGH_DB = -50.0
# A key-up into the radio should lift rx_level_db at least this far over idle.
KEY_JUMP_DB = 6.0
# With no idle reading, a keyed level at least this loud counts as a signal.
KEYED_FLOOR_DB = -60.0

VERDICTS = (
    "dead_digirig_rx",
    "rx_ok_cos_closed",
    "cos_ok_no_peer_tx",
    "roles_swapped",
    "healthy",
    "inconclusive",
)

_TITLES = {
    "dead_digirig_rx": "No audio reaches the Digirig's input",
    "rx_ok_cos_closed": "Receive audio arrives, but carrier detect never opens",
    "cos_ok_no_peer_tx": "Carrier detect opens, but the other radio never transmits",
    "roles_swapped": "Local and link radios are swapped",
    "healthy": "The path works",
    "inconclusive": "Not enough to go on yet",
}

_ACTIONS = {
    "dead_digirig_rx": (
        "Check the cable from the radio's speaker (or EXT SP) jack to the Digirig, turn the radio's volume up, and "
        "make sure the plug is fully seated. On a mobile like the Yaesu FTM-7250, Digirig receive comes from EXT SP, "
        "which follows the VOL knob; the rear DATA jack is for firmware only."
    ),
    "rx_ok_cos_closed": (
        "Audio is getting in, so this is a gate in software or the radio: lower the VOX threshold toward the keyed "
        "level, check the required CTCSS tone and access mode, or check the COS line if carrier detect is wired."
    ),
    "cos_ok_no_peer_tx": (
        "The receive side works. Check the other radio's PTT method and wiring (serial/CM108/GPIO), its timeout, and "
        "whether it was itself receiving (a linked radio won't transmit over its far end)."
    ),
    "roles_swapped": (
        "Swap the local and linked radio sound devices on the Audio page (Radio interface and Linked radio tabs), "
        "or move the USB plugs so each Digirig goes with the radio MOR expects."
    ),
    "healthy": "No action needed for this radio. Run the wizard again for the other side if it's still quiet.",
    "inconclusive": (
        "Finish the idle-level and RX key-up steps with RF going into the radio under test, then check the verdict again."
    ),
}


def classify_idle(db: Optional[float]) -> str:
    """"dead" (digital silence), "quiet", "noise" (normal idle hiss), "hot", or "unknown"."""
    if db is None:
        return "unknown"
    if db <= DEAD_DB:
        return "dead"
    if db < IDLE_NOISE_LOW_DB:
        return "quiet"
    if db <= IDLE_NOISE_HIGH_DB:
        return "noise"
    return "hot"


def _num(value: Any) -> Optional[float]:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _side(snapshot: Mapping[str, Any], name: str) -> Mapping[str, Any]:
    side = snapshot.get(name)
    return side if isinstance(side, Mapping) else {}


def _rx_jumped(side: Mapping[str, Any]) -> Optional[bool]:
    keyed = _num(side.get("keyed_rx_db"))
    if keyed is None:
        return None
    idle = _num(side.get("idle_rx_db"))
    if idle is not None:
        return keyed - idle >= KEY_JUMP_DB and keyed > DEAD_DB
    return keyed >= KEYED_FLOOR_DB


def _result(verdict: str, side: str, reasons: list[str], idle: dict[str, str]) -> dict:
    return {
        "verdict": verdict,
        "side": side,
        "title": _TITLES[verdict],
        "action": _ACTIONS[verdict],
        "reasons": reasons,
        "idle": idle,
    }


def classify_troubleshoot(snapshot: Mapping[str, Any]) -> dict:
    """One verdict from `VERDICTS` with a title, next action, and the readings that led to it."""
    side_name = "link" if snapshot.get("side_under_test") == "link" else "local"
    peer_name = "local" if side_name == "link" else "link"
    label = {"local": "local radio", "link": "linked radio"}
    side, peer = _side(snapshot, side_name), _side(snapshot, peer_name)
    link_enabled = snapshot.get("link_enabled", True) is not False
    idle = {
        name: classify_idle(_num(_side(snapshot, name).get("idle_rx_db")))
        for name in ("local", "link")
    }

    def done(verdict: str, *reasons: str) -> dict:
        return _result(verdict, side_name, list(reasons), idle)

    if side_name == "link" and not link_enabled:
        return done("inconclusive", "The linked radio is turned off, so there is nothing to test on that side.")

    if snapshot.get("roles_confirmed") is False:
        return done("roles_swapped", "You said the physical radios don't match the local and link roles MOR shows.")
    unplugged, vanished = snapshot.get("unplugged_role"), snapshot.get("vanished_role")
    if unplugged in ("local", "link") and vanished in ("local", "link", "none") and vanished != unplugged:
        if vanished == "none":
            reason = f"Unplugging the {label[unplugged]}'s Digirig removed a sound card MOR isn't using for either radio."
        else:
            reason = (
                f"Unplugging the {label[unplugged]}'s Digirig removed the card MOR uses for the {label[vanished]}."
            )
        return done("roles_swapped", reason)

    if side.get("running") is False or side.get("error"):
        detail = f": {side['error']}" if side.get("error") else ""
        return done("inconclusive", f"The {label[side_name]}'s audio isn't running{detail}.")

    idle_db = _num(side.get("idle_rx_db"))
    sample_db = _num(side.get("sample_rms_dbfs"))
    keyed_db = _num(side.get("keyed_rx_db"))
    jumped = _rx_jumped(side)
    peer_jumped = _rx_jumped(peer) if link_enabled else None

    if jumped is False and peer_jumped:
        return done(
            "roles_swapped",
            f"RF into the {label[side_name]} moved the {label[peer_name]}'s meter instead "
            f"({_num(peer.get('keyed_rx_db')):.0f} dBFS) while this side stayed flat.",
        )

    dead_idle = (idle_db is not None and idle_db <= DEAD_DB) or (sample_db is not None and sample_db <= DEAD_DB)
    keyed_alive = keyed_db is not None and keyed_db > DEAD_DB
    if dead_idle and not keyed_alive:
        readings = []
        if idle_db is not None:
            readings.append(f"idle {idle_db:.0f} dBFS")
        if sample_db is not None:
            readings.append(f"raw capture {sample_db:.0f} dBFS")
        if keyed_db is not None:
            readings.append(f"keyed {keyed_db:.0f} dBFS")
        return done(
            "dead_digirig_rx",
            f"The {label[side_name]}'s input is digital silence ({', '.join(readings)}); "
            f"anything at or below {DEAD_DB:.0f} dBFS means no audio is wired in.",
        )

    if jumped is None:
        return done("inconclusive", "The RX key-up step hasn't been run yet, so there is no keyed reading.")
    if not jumped:
        reasons = [f"The level didn't rise during the key-up (keyed {keyed_db:.0f} dBFS"]
        reasons[0] += f", idle {idle_db:.0f} dBFS)." if idle_db is not None else ")."
        reasons.append("Make sure RF went into this radio (not its own PTT keyed) and that its volume is up.")
        return done("inconclusive", *reasons)

    if side.get("cos_opened") is False:
        return done(
            "rx_ok_cos_closed",
            f"The {label[side_name]}'s level rose to {keyed_db:.0f} dBFS but carrier detect stayed closed.",
        )
    if side.get("cos_opened") is None:
        return done("inconclusive", "Audio rose during the key-up, but carrier detect wasn't watched.")

    if side_name == "local" and not link_enabled:
        return done("healthy", "Receive audio rose and carrier detect opened; there is no linked radio to relay to.")

    peer_tx = side.get("peer_tx")
    if peer_tx is False:
        reasons = [f"Carrier detect opened on the {label[side_name]}, but the {label[peer_name]} never keyed."]
        if side.get("peer_receiving"):
            reasons.append(
                f"The {label[peer_name]} was receiving at the time, which holds its transmitter off (simplex guard)."
            )
        return done("cos_ok_no_peer_tx", *reasons)
    if peer_tx is None:
        return done("inconclusive", f"Carrier detect opened, but the {label[peer_name]}'s transmitter wasn't watched.")
    if peer.get("heard_rf") is False:
        return done(
            "cos_ok_no_peer_tx",
            f"MOR keyed the {label[peer_name]}, but you didn't hear it on the air during the TX check.",
        )
    return done(
        "healthy",
        f"The {label[side_name]}'s level rose to {keyed_db:.0f} dBFS, carrier detect opened, "
        f"and the {label[peer_name]} transmitted.",
    )
