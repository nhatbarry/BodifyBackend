"""What one AI answer cost: rounds, time per round, tokens, tools called.

Gemini returns `usageMetadata` on every response and it used to be dropped,
so nobody could say whether a slow answer was one long generation, four tool
rounds, or the context being built. A trace is opened per request (a
ContextVar, like `core/server_timing.py`), `gemini.py` records each round
into it, and the caller logs it and puts it in `Server-Timing`.

Nothing is stored in the database: this is for measuring, and the eval script
(`scripts/eval_ai_coach.py`) reads the same object.
"""
from __future__ import annotations

import json
import logging
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

from app.core import server_timing

logger = logging.getLogger("bodify.ai")


@dataclass
class AiRound:
    ms: float
    prompt_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    tool_calls: list[str] = field(default_factory=list)
    # How long the round took to start answering, for streamed rounds only.
    first_byte_ms: float | None = None


@dataclass
class AiTrace:
    kind: str
    context_ms: float = 0.0
    tool_ms: float = 0.0
    rounds: list[AiRound] = field(default_factory=list)
    started: float = field(default_factory=time.perf_counter)
    total_ms: float = 0.0

    def record(self, ms: float, body: dict, first_byte_ms: float | None = None) -> AiRound:
        usage = body.get("usageMetadata") or {}
        parts = (((body.get("candidates") or [{}])[0].get("content") or {}).get("parts")) or []
        round_ = AiRound(
            ms=ms,
            prompt_tokens=int(usage.get("promptTokenCount") or 0),
            output_tokens=int(usage.get("candidatesTokenCount") or 0),
            cached_tokens=int(usage.get("cachedContentTokenCount") or 0),
            tool_calls=[p["functionCall"].get("name", "") for p in parts if "functionCall" in p],
            first_byte_ms=first_byte_ms,
        )
        self.rounds.append(round_)
        return round_

    @property
    def model_ms(self) -> float:
        return sum(r.ms for r in self.rounds)

    def summary(self) -> dict:
        return {
            "kind": self.kind,
            "total_ms": round(self.total_ms, 1),
            "context_ms": round(self.context_ms, 1),
            "model_ms": round(self.model_ms, 1),
            "tool_ms": round(self.tool_ms, 1),
            "rounds": len(self.rounds),
            "prompt_tokens": sum(r.prompt_tokens for r in self.rounds),
            "output_tokens": sum(r.output_tokens for r in self.rounds),
            "cached_tokens": sum(r.cached_tokens for r in self.rounds),
            "per_round": [
                {
                    "ms": round(r.ms, 1),
                    "first_byte_ms": None if r.first_byte_ms is None else round(r.first_byte_ms, 1),
                    "prompt": r.prompt_tokens,
                    "out": r.output_tokens,
                    "cached": r.cached_tokens,
                    "tools": r.tool_calls,
                }
                for r in self.rounds
            ],
        }


_current: ContextVar[AiTrace | None] = ContextVar("ai_trace", default=None)


def current() -> AiTrace | None:
    return _current.get()


@contextmanager
def trace(kind: str):
    """Opens a trace for one AI answer; logs it and adds it to Server-Timing
    when the block ends, whether it ended well or not."""
    t = AiTrace(kind=kind)
    token = _current.set(t)
    try:
        yield t
    finally:
        t.total_ms = (time.perf_counter() - t.started) * 1000
        _current.reset(token)
        server_timing.add(
            f'ai;dur={t.model_ms:.1f};desc="{len(t.rounds)} rounds"',
            f"aictx;dur={t.context_ms:.1f}",
        )
        logger.info("ai_trace %s", json.dumps(t.summary(), ensure_ascii=False))


@contextmanager
def timed(attr: str):
    """Adds the block's duration to `context_ms` / `tool_ms` of the open trace."""
    started = time.perf_counter()
    try:
        yield
    finally:
        t = _current.get()
        if t is not None:
            setattr(t, attr, getattr(t, attr) + (time.perf_counter() - started) * 1000)
