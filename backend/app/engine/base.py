"""Frozen Text-to-SQL engine protocol (implemented by Package B, consumed by Package C)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Protocol, runtime_checkable

from app.schemas import QueryRequest, QueryResponse, SseEvent


@runtime_checkable
class TextToSqlEngineProtocol(Protocol):
    """Unified Text-to-SQL execution and SSE streaming engine contract."""

    async def run_query(self, request: QueryRequest) -> QueryResponse:
        """Execute end-to-end Text-to-SQL pipeline and return the aggregated response."""
        ...

    def stream_query(self, request: QueryRequest) -> AsyncIterator[SseEvent]:
        """Execute end-to-end Text-to-SQL pipeline, yielding POST SSE events."""
        ...
