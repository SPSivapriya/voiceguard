"""Versioned API submission contracts; clients cannot supply trusted backend facts."""

from pydantic import Field, StrictStr, model_validator

from voiceguard.domain.models import (
    AwareDatetime,
    CallRecord,
    ConversationMessage,
    FrozenModel,
    MetadataValue,
    TrustedContext,
)


class CallSubmission(FrozenModel):
    """Untrusted API data separated from server-resolved trusted context."""

    call_id: StrictStr = Field(min_length=1, max_length=128)
    agent_id: StrictStr = Field(min_length=1, max_length=128)
    timestamp: AwareDatetime
    conversation: tuple[ConversationMessage, ...] = Field(min_length=1, max_length=100)
    metadata: dict[StrictStr, MetadataValue] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_as_call_without_trusted_context(self) -> "CallSubmission":
        CallRecord(
            call_id=self.call_id,
            agent_id=self.agent_id,
            timestamp=self.timestamp,
            conversation=self.conversation,
            trusted_context=TrustedContext(snapshot_complete=False),
            metadata=self.metadata,
        )
        return self

    def to_call(self, trusted_context: TrustedContext) -> CallRecord:
        return CallRecord(
            call_id=self.call_id,
            agent_id=self.agent_id,
            timestamp=self.timestamp,
            conversation=self.conversation,
            trusted_context=trusted_context,
            metadata=self.metadata,
        )


class CallBatchRequest(FrozenModel):
    calls: tuple[CallSubmission, ...] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def call_ids_are_unique(self) -> "CallBatchRequest":
        ids = [call.call_id for call in self.calls]
        if len(ids) != len(set(ids)):
            raise ValueError("call_id values must be unique within one batch")
        return self


__all__ = ["CallBatchRequest", "CallSubmission"]
