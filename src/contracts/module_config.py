"""Per-module configuration value shapes (Stage 4 / #230).

``ConfigSnapshot.values`` is validated per module before apply. These models
are draft contracts only; production modules are not required to import them
until Stage 5 extraction.
"""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class ReferenceModuleConfigValues(BaseModel):
    """Lab-only settings for the fake reference module."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    lab_tag: str = Field(default="stage4-reference", max_length=64)