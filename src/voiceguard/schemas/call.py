"""Validated call-transcript input models."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_TRANSCRIPT_CHARACTERS = 40_000


class TranscriptTurn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    turn_id: str = Field(min_length=1, max_length=64)
    speaker: Literal["agent", "customer"]
    text: str = Field(min_length=1, max_length=4_000)

    @field_validator("turn_id")
    @classmethod
    def turn_id_has_visible_characters(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("turn_id must not be blank")
        return value


class CallRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    call_id: str = Field(pattern=r"^[A-Za-z0-9._:-]{1,128}$")
    turns: list[TranscriptTurn] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def turn_ids_are_unique(self) -> "CallRequest":
        turn_ids = [turn.turn_id for turn in self.turns]
        if len(turn_ids) != len(set(turn_ids)):
            raise ValueError("turn_id values must be unique within a call")
        if sum(len(turn.text) for turn in self.turns) > MAX_TRANSCRIPT_CHARACTERS:
            raise ValueError(
                f"combined transcript text must not exceed {MAX_TRANSCRIPT_CHARACTERS} characters"
            )
        return self
