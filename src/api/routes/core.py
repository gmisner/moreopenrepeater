"""Live status, repeater config, interface boards, sound levels, lockout."""
from __future__ import annotations

import asyncio
import dataclasses
import logging
from pathlib import Path
from typing import Awaitable, Callable, Optional, Sequence

from fastapi import FastAPI, HTTPException, Request

from ..audit import describe_config_change
from ..boards import WIRING_FIELDS, alsa_card, apply_mixer, load_boards, preset_changes
from ..mixer import (
    levels_on_card,
    read_volumes,
    set_volume,
    side_card,
    side_label,
    side_levels,
    side_levels_field,
    side_volumes,
)
from ..models import (
    BoardApplyRequest,
    BoardApplyResponse,
    BoardResponse,
    CommitSummary,
    ConfigResponse,
    ConfigUpdateRequest,
    SoundLevelUpdateRequest,
    SoundLevelsResponse,
    StatusResponse,
)
from ..service.core_handle import ApiCoreHandle
from ..updates import installed_version
from playout.renderer import ClipRenderer
from playout.tts import TTSError


def register(
    app: FastAPI,
    *,
    service: ApiCoreHandle,
    renderer: ClipRenderer,
    run_mixer: Callable,
    render_and_queue: Callable[..., Awaitable[None]],
    status_response: Callable[..., StatusResponse],
    config_response: Callable[..., ConfigResponse],
    auth_dependencies: Sequence,
    transmit_dependencies: Sequence,
    repo_dir: Optional[Path] = None,
    live_audio=None,
) -> None:
    def primary_audio(config):
        """(config to read sound cards from, whether the primary RX and TX sound cards are unknown).

        With separate RX and TX interfaces (#613) the saved sound device names do not choose the cards, the USB identity
        of each interface does. So the levels belong to the devices the engine opened, and while it has none open there is
        no card to name: better to say so than to move a fader on whichever card the saved name happens to match."""
        try:
            status = dict(live_audio.status()) if live_audio is not None else {}
        except Exception:  # the core is away, or this process has no hardware: the saved names are all there is
            return config, False
        if not status.get("split_cm108"):
            return config, False
        if status.get("running") and status.get("input_device") and status.get("output_device"):
            return dataclasses.replace(
                config, audio_input_device=status["input_device"], audio_output_device=status["output_device"]
            ), False
        return config, True

    @app.get("/api/status", response_model=StatusResponse, dependencies=auth_dependencies)
    def get_status() -> StatusResponse:
        return status_response(service.snapshot())

    @app.get("/api/version", response_model=Optional[CommitSummary], dependencies=auth_dependencies)
    def get_version() -> Optional[dict]:
        """Installed git commit — used by the dashboard to detect mid-session upgrades."""
        if repo_dir is None:
            return None
        return installed_version(repo_dir)

    @app.get("/api/config", response_model=ConfigResponse, dependencies=auth_dependencies)
    def get_config() -> ConfigResponse:
        return config_response(service)

    @app.put("/api/config", response_model=ConfigResponse, dependencies=auth_dependencies)
    async def put_config(update: ConfigUpdateRequest, request: Request) -> ConfigResponse:
        from ..config_privacy import keep_write_only_secrets, mirror_arc_primary_peer

        clear_fields = {name for name in ConfigUpdateRequest.model_fields if name.startswith("clear_")}
        overrides = update.model_dump(exclude=clear_fields, exclude_none=True)
        for clear_field in clear_fields:
            if getattr(update, clear_field):
                overrides[clear_field.removeprefix("clear_")] = None
        overrides = keep_write_only_secrets(overrides)
        overrides = mirror_arc_primary_peer(overrides)
        saved = service.saved_config
        if saved.board_preset and any(overrides.get(name, getattr(saved, name)) != getattr(saved, name) for name in WIRING_FIELDS):
            overrides["board_preset"] = ""
        request.state.audit_detail = describe_config_change(dataclasses.asdict(saved), overrides)
        await service.change_config(**overrides)
        return config_response(service)

    boards = {board.id: board for board in load_boards()}

    @app.get("/api/boards", response_model=list[BoardResponse], dependencies=auth_dependencies)
    def get_boards() -> list[BoardResponse]:
        return [
            BoardResponse(
                **{name: getattr(board, name) for name in ("id", "name", "maker", "kind", "notes", "unsupported")},
                device_hints=list(board.device_hints),
                two_port=board.link is not None,
                mixer=list(board.mixer),
            )
            for board in boards.values()
        ]

    @app.post("/api/boards/{board_id}/apply", response_model=BoardApplyResponse, dependencies=auth_dependencies)
    async def apply_board(board_id: str, body: BoardApplyRequest, request: Request) -> BoardApplyResponse:
        board = boards.get(board_id)
        if board is None:
            raise HTTPException(status_code=404, detail="No such interface board")
        if board.unsupported:
            raise HTTPException(status_code=409, detail=f"{board.name} isn't supported yet: {board.unsupported}")
        changes = preset_changes(board, body.input_device, body.output_device, body.link_input_device, body.link_output_device)
        request.state.audit_detail = board.name
        await service.change_config(**changes)
        config = service.saved_config
        mixer, skipped = [], []
        if body.set_mixer and board.mixer:
            devices = [config.audio_output_device]
            if config.link_radio_enabled and board.link:
                devices.append(config.link_radio_output_device)
            cards = []
            for device in devices:
                card = alsa_card(device)
                if card is None:
                    skipped.append(device or "System default")
                elif card not in cards:
                    cards.append(card)
            loop = asyncio.get_running_loop()
            results = await loop.run_in_executor(None, apply_mixer, cards, board.mixer, run_mixer)
            mixer = [dataclasses.asdict(result) for result in results]
            controls = {control for control, _ in board.mixer}
            updates = {}
            for side, input_key, output_key in (
                ("output", "audio_input_levels", "audio_output_levels"),
                ("link_output", "link_radio_input_levels", "link_radio_output_levels"),
            ):
                card = side_card(config, side)
                if card is None:
                    continue
                if side == "link_output" and not config.link_radio_output_device:
                    continue
                try:
                    inputs, outputs = await loop.run_in_executor(None, levels_on_card, card, controls, run_mixer)
                except OSError as error:
                    logging.getLogger("moreopenrepeater.mixer").warning("couldn't read back the board's levels: %s", error)
                    continue
                input_side = "input" if side == "output" else "link_input"
                if side_card(config, input_side) != card:
                    inputs = {}
                updates[input_key] = inputs
                updates[output_key] = outputs
            if updates:
                await service.change_config(**updates)
        return BoardApplyResponse(config=config_response(service), mixer=mixer, mixer_skipped=skipped)

    def sound_levels() -> SoundLevelsResponse:
        config, primary_unknown = primary_audio(service.saved_config)
        levels, notes = [], []
        read: dict[int, list] = {}
        for side in ("input", "output", "link_input", "link_output"):
            if primary_unknown and side in ("input", "output"):
                notes.append(
                    f"The {side_label(side)} is on a separate RX/TX interface that is not open; its levels show once live audio is running."
                )
                continue
            # Link sides stay quiet until their devices are chosen.
            if side.startswith("link_") and not (
                config.link_radio_input_device if side == "link_input" else config.link_radio_output_device
            ):
                continue
            saved = side_levels(config, side)
            card = side_card(config, side)
            if card is None:
                notes.append(
                    f"The {side_label(side)} is the system default device; pick a specific sound card to set its levels."
                )
                continue
            if card not in read:
                try:
                    read[card] = read_volumes(card, run_mixer)
                except OSError as error:
                    notes.append(f"Couldn't read sound card {card}'s levels: {error}")
                    read[card] = []
            for volume in side_volumes(side, read[card]):
                stored = saved.get(volume.control) if volume.control in saved else None
                levels.append({
                    **dataclasses.asdict(volume), "side": side, "card": card,
                    "saved_value": stored,
                    "saved": stored is None or stored == volume.value,
                })
        return SoundLevelsResponse(levels=levels, notes=notes)

    @app.get("/api/audio/levels", response_model=SoundLevelsResponse, dependencies=auth_dependencies)
    async def get_sound_levels() -> SoundLevelsResponse:
        return await asyncio.get_running_loop().run_in_executor(None, sound_levels)

    @app.put("/api/audio/levels", response_model=SoundLevelsResponse, dependencies=auth_dependencies)
    async def put_sound_level(body: SoundLevelUpdateRequest, request: Request) -> SoundLevelsResponse:
        config, primary_unknown = primary_audio(service.saved_config)
        if primary_unknown and body.side in ("input", "output"):
            raise HTTPException(
                status_code=409,
                detail=f"The {side_label(body.side)} is on a separate RX/TX interface that is not open; start live audio first",
            )
        card = side_card(config, body.side)
        if card is None:
            raise HTTPException(
                status_code=409, detail=f"Pick a specific {side_label(body.side)} sound card first"
            )
        loop = asyncio.get_running_loop()
        try:
            volumes = await loop.run_in_executor(None, read_volumes, card, run_mixer)
        except OSError as error:
            raise HTTPException(status_code=503, detail=f"Couldn't read sound card {card}'s levels: {error}")
        volume = next((v for v in side_volumes(body.side, volumes) if v.control == body.control), None)
        if volume is None:
            raise HTTPException(
                status_code=404, detail=f"Sound card {card} has no {body.control} {side_label(body.side)} level"
            )
        value = min(max(body.value, volume.min), volume.max)
        error = await loop.run_in_executor(
            None,
            lambda: set_volume(card, volume.control, volume.direction, value, run_mixer, kind=volume.kind),
        )
        if error:
            raise HTTPException(status_code=503, detail=f"Couldn't set {volume.control}: {error}")
        field_name = side_levels_field(body.side)
        await service.change_config(**{field_name: {**getattr(service.saved_config, field_name), volume.control: value}})
        request.state.audit_detail = f"{volume.control} {body.side} {value}"
        return await loop.run_in_executor(None, sound_levels)

    @app.post("/api/audio/test-id", response_model=StatusResponse, dependencies=transmit_dependencies)
    async def test_id(request: Request, side: str = "local") -> StatusResponse:
        """Play the station ID. `side=link` keys only the linked radio (for Digirig CTCSS checks)."""
        if side not in ("local", "link"):
            raise HTTPException(status_code=422, detail="side must be local or link")
        if not service.saved_config.audio_enabled:
            raise HTTPException(status_code=409, detail="Turn on live audio first")
        try:
            if side == "link":
                if not service.saved_config.link_radio_enabled:
                    raise HTTPException(status_code=409, detail="Turn on the linked radio first")
                link = getattr(request.app.state, "link_radio", None)
                if link is None or link.engine is None or not link.engine.running:
                    detail = (link.error if link and link.error else None) or "Linked radio audio isn't running"
                    raise HTTPException(status_code=409, detail=detail)
                await asyncio.get_running_loop().run_in_executor(
                    None, renderer.render, "id", service.config
                )
                link.play_clip("id")
            else:
                # Same as speak(): mirror to the link when Identification asks for it.
                await render_and_queue("id", on_linked_radio=service.config.id_on_linked_radio)
        except TTSError as error:
            raise HTTPException(status_code=503, detail=str(error))
        return status_response(service.snapshot())

    @app.post("/api/lockout/clear", response_model=StatusResponse, dependencies=auth_dependencies)
    async def clear_lockout() -> StatusResponse:
        if not service.locked_out:
            raise HTTPException(status_code=409, detail="The repeater isn't locked out")
        await service.command("clear_lockout")
        return status_response(service.snapshot())
