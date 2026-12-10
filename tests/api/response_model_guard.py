"""Catch undeclared keys that a FastAPI ``response_model`` would silently drop.

A route with a ``response_model`` filters what its handler returns through the model, so a key the model does not
declare never reaches the client: no error, no log. A unit test on a ``status()`` method cannot see that, because
the method still returns the key. ``dropped_keys`` compares the raw result to the model (nested models and lists of
models too) and ``assert_model_declares`` fails with the names.
"""

import collections.abc
import types
import typing
from collections.abc import Mapping
from contextlib import contextmanager

from pydantic import BaseModel


def _models_in(annotation) -> list[type[BaseModel]]:
    """The models an annotation can hold, looking through Optional, Annotated, unions and lists."""
    origin = typing.get_origin(annotation)
    if origin is typing.Annotated:
        return _models_in(typing.get_args(annotation)[0])
    if origin in (typing.Union, types.UnionType):
        return [model for arg in typing.get_args(annotation) for model in _models_in(arg)]
    if origin in (list, set, frozenset, tuple, collections.abc.Sequence):
        return [model for arg in typing.get_args(annotation) for model in _models_in(arg)]
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return [annotation]
    return []


def _declared(model: type[BaseModel]) -> set[str]:
    names = set(model.model_fields)
    for field in model.model_fields.values():
        for alias in (field.alias, field.validation_alias):
            if isinstance(alias, str):
                names.add(alias)
    return names


def _check(raw, models: list[type[BaseModel]], path: str) -> list[str]:
    if isinstance(raw, BaseModel) or not models:
        return []
    if isinstance(raw, (list, tuple)):
        return [key for item in raw for key in _check(item, models, path + "[]")]
    if not isinstance(raw, Mapping):
        return []
    if any(set(raw) <= _declared(model) or model.model_config.get("extra") == "allow" for model in models):
        undeclared: list[str] = []  # one member of a union takes it whole
    else:
        declared = set().union(*(_declared(model) for model in models))
        undeclared = [f"{path}.{key}" if path else str(key) for key in raw if key not in declared]
    dropped = undeclared
    for model in models:
        for name, field in model.model_fields.items():
            if name in raw:
                dropped += _check(raw[name], _models_in(field.annotation), f"{path}.{name}" if path else name)
    return dropped


def dropped_keys(raw, annotation) -> list[str]:
    """Dotted paths of keys in ``raw`` that the response model for ``annotation`` does not declare (``[]`` marks
    a list item, so ``links[].foo`` is a key ``foo`` inside each item of ``links``).

    ``raw`` is what the handler returned. A pydantic instance is skipped: the model already filtered it when the
    handler built it (guard those with the producer's dict instead). A model with ``extra="allow"`` keeps unknown
    keys, so it drops none."""
    return sorted(set(_check(raw, _models_in(annotation), "")))


def assert_model_declares(raw, model_or_annotation, *, where: str = "", internal: Mapping[str, str] | None = None) -> None:
    """Fail, naming each key in ``raw`` that the response model would silently drop.

    ``internal`` maps a dropped key path to the reason it is deliberately not served, so a key never passes
    quietly: an entry with no reason is rejected, and an entry that no longer drops anything is reported as stale."""
    internal = dict(internal or {})
    for key, reason in internal.items():
        assert reason and reason.strip(), f"{where}: the internal allowlist entry {key!r} needs a reason"
    dropped = dropped_keys(raw, model_or_annotation)
    undeclared = [key for key in dropped if key not in internal]
    stale = [key for key in internal if key not in dropped]
    name = getattr(model_or_annotation, "__name__", str(model_or_annotation))
    assert not undeclared, (
        f"{where or name}: FastAPI would silently drop {undeclared} from the response because {name} does not declare "
        f"{'it' if len(undeclared) == 1 else 'them'}. Declare the field(s) on the model (src/api/models/), or if "
        f"the key is deliberately internal, add it to the internal allowlist with the reason."
    )
    assert not stale, f"{where or name}: these internal allowlist entries drop nothing now, remove them: {stale}"


@contextmanager
def recorded_handler_results(monkeypatch):
    """Record what each route handler returned, before FastAPI filters it through the response model.

    Yields a list that fills with one raw result per request served (in order). It wraps FastAPI's
    ``serialize_response``, the step that applies the response model, so it sees the real handler result."""
    import fastapi.routing as routing

    results: list = []
    original = routing.serialize_response

    async def spy(**kwargs):
        results.append(kwargs["response_content"])
        return await original(**kwargs)

    monkeypatch.setattr(routing, "serialize_response", spy)
    yield results
