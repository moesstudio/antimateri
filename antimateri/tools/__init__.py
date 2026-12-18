"""Central tool registry and policy/approval/audit execution wrapper."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from antimateri.config import AppConfig, get_base_dir
from antimateri.security import (
    ApprovalQueue,
    AuditDecision,
    AuditLogger,
    PathGuard,
    SecurityError,
    estimate_tokens,
)


@dataclass
class RuntimeContext:
    """Shared runtime dependencies injected into tools and servers."""

    config: AppConfig
    approval_queue: ApprovalQueue
    audit_logger: AuditLogger
    base_dir: Path = field(default_factory=get_base_dir)

    def path_guard(self) -> PathGuard:
        return PathGuard.from_config(self.config)

    def policy_for(self, tool_name: str) -> str:
        return self.config.tool_policies.get(tool_name, "ask")


async def execute_with_guardrails(
    ctx: RuntimeContext,
    tool_name: str,
    args: dict[str, Any],
    fn: Callable[[], Any | Awaitable[Any]],
) -> Any:
    """Enforce Policy -> ApprovalQueue (if ask) -> Execution -> AuditLogger."""
    start = time.perf_counter()
    policy = ctx.policy_for(tool_name)
    in_tok = estimate_tokens(args)

    if policy == "deny":
        ctx.audit_logger.record(
            tool=tool_name,
            args=args,
            decision="blocked",
            duration_ms=0.0,
            status="denied_by_policy",
            error=f"Tool '{tool_name}' is disabled by policy.",
            input_tokens=in_tok,
        )
        raise SecurityError(f"Tool '{tool_name}' is blocked by policy ('deny').")

    decision: AuditDecision = "allow"
    if policy == "ask":
        approved = await ctx.approval_queue.request_approval(tool_name, args)
        if not approved:
            elapsed = (time.perf_counter() - start) * 1000
            ctx.audit_logger.record(
                tool=tool_name,
                args=args,
                decision="denied",
                duration_ms=elapsed,
                status="user_denied_or_timeout",
                error=f"Execution of '{tool_name}' was denied or timed out.",
                input_tokens=in_tok,
            )
            raise SecurityError(f"Tool '{tool_name}' was denied or timed out awaiting approval.")
        decision = "approved"

    try:
        result = fn()
        if isinstance(result, Awaitable):
            result = await result
        elapsed = (time.perf_counter() - start) * 1000
        out_tok = estimate_tokens(result)
        ctx.audit_logger.record(
            tool=tool_name,
            args=args,
            decision=decision,
            duration_ms=elapsed,
            status="ok",
            input_tokens=in_tok,
            output_tokens=out_tok,
        )
        return result
    except SecurityError as exc:
        elapsed = (time.perf_counter() - start) * 1000
        ctx.audit_logger.record(
            tool=tool_name,
            args=args,
            decision="blocked",
            duration_ms=elapsed,
            status="security_error",
            error=str(exc),
            input_tokens=in_tok,
        )
        raise
    except Exception as exc:
        elapsed = (time.perf_counter() - start) * 1000
        ctx.audit_logger.record(
            tool=tool_name,
            args=args,
            decision=decision,
            duration_ms=elapsed,
            status="error",
            error=str(exc),
            input_tokens=in_tok,
        )
        raise
