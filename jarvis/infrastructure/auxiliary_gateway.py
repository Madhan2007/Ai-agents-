"""Auxiliary LLM gateway for JARVIS.

Provides optional text inference path through Groq, OpenRouter, and Gemini APIs.
All auxiliary gateways are disabled by default and require explicit owner configuration.
Never call every provider for one request. Use deterministic local logic first.

Design principles:
- Deny-by-default: no auxiliary calls in P0 mode
- Fixed provider order: Groq -> OpenRouter -> Gemini
- Configurable model allowlists
- Atomic quota tracking and reserve margin enforcement
- Circuit breakers / cooldowns for failing providers
- Safe offline degradation
- No automatic paid fallback without explicit owner consent
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from .quota_manager import QuotaManager, QuotaResult, create_quota_manager
from .engine_interface import EngineStatus

logger = logging.getLogger(__name__)

PROVIDER_ORDER = ("groq", "openrouter", "gemini")
PROVIDER_LABELS = {
    "groq": "Groq",
    "openrouter": "OpenRouter",
    "gemini": "Gemini API",
}

ProviderCallable = Callable[[str, str, str], Dict[str, Any]]


@dataclass
class ProviderConfig:
    """Configuration for a single LLM provider."""
    name: str
    enabled: bool = False
    api_key: str = ""  # Filled from env or OS keychain, never committed in code
    model_allowlist: List[str] = field(default_factory=list)
    max_tokens: int = 4096
    temperature: float = 0.7
    rate_limit_per_minute: Optional[int] = None
    ceiling: float = 0.0  # Explicit request/unit budget; 0 disables until configured
    cooldown_sec: float = 30.0
    reserve_margin: float = 0.2
    priority: int = 1
    is_paid: Optional[bool] = None  # None = unknown billing status (fails closed without consent)


@dataclass
class GatewayResult:
    """Result from an auxiliary gateway attempt."""
    success: bool
    provider: str
    model: str
    content: str = ""
    tokens_used: int = 0
    execution_time_ms: float = 0.0
    error: Optional[str] = None
    quota_result: Optional[str] = None  # ok | exceeded | denied | cooldown | unavailable | error


@dataclass
class AuxiliaryGatewayConfig:
    """Overall configuration for the auxiliary gateway system."""
    groq: ProviderConfig = field(default_factory=lambda: ProviderConfig(name="groq", priority=1))
    openrouter: ProviderConfig = field(default_factory=lambda: ProviderConfig(name="openrouter", priority=2))
    gemini: ProviderConfig = field(default_factory=lambda: ProviderConfig(name="gemini", priority=3))
    default_provider: str = "none"  # none, groq, openrouter, gemini
    global_enabled: bool = False  # Master switch (P0 default: disabled)
    paid_overage_consent: bool = False  # Must stay False without explicit owner consent
    paid_budget_usd: float = 0.0
    reserve_margin: float = 0.2


class AuxiliaryGateway:
    """Manages auxiliary LLM gateways (Groq, OpenRouter, Gemini).

    Key behaviors:
    - All gateways disabled by default (global_enabled=False, per-provider enabled=False)
    - Provider order strictly: Groq -> OpenRouter -> Gemini
    - Quota reservation released on failed/blocked calls
    - Paid providers blocked unless paid_overage_consent=True and paid_budget_usd > 0
    - Live network calls are never made unless an explicit provider callable is registered
    """

    def __init__(
        self,
        config: Optional[AuxiliaryGatewayConfig] = None,
        provider_handlers: Optional[Dict[str, ProviderCallable]] = None,
    ):
        self.config = config or AuxiliaryGatewayConfig()
        self.quotas: Dict[str, QuotaManager] = {}
        self.engine_status: EngineStatus = EngineStatus.IDLE
        self._provider_handlers: Dict[str, ProviderCallable] = dict(provider_handlers or {})
        self._circuit_breakers: Dict[str, float] = {}  # provider -> cooldown expiry unix ts
        self._initialized = False

        for provider_name, provider_config in self._provider_configs():
            ceiling = provider_config.ceiling
            if ceiling <= 0 and provider_config.rate_limit_per_minute:
                ceiling = float(provider_config.rate_limit_per_minute)
            self.quotas[provider_name] = create_quota_manager(
                group=provider_name,
                ceiling=ceiling,
                reserve_margin=provider_config.reserve_margin,
            )

        logger.info(
            "AuxiliaryGateway initialized: default=%s, global_enabled=%s",
            self.config.default_provider,
            self.config.global_enabled,
        )

    def register_handler(self, provider_name: str, handler: ProviderCallable) -> None:
        """Register an injected provider handler (primarily for mocked/offline tests)."""
        if provider_name not in PROVIDER_ORDER:
            raise ValueError(f"Unknown auxiliary provider: {provider_name}")
        self._provider_handlers[provider_name] = handler

    def _provider_configs(self) -> List[tuple[str, ProviderConfig]]:
        return [
            ("groq", self.config.groq),
            ("openrouter", self.config.openrouter),
            ("gemini", self.config.gemini),
        ]

    def initialize(self) -> None:
        if not self.config.global_enabled:
            logger.info("Auxiliary gateway disabled by config (global_enabled=False)")
            self.engine_status = EngineStatus.IDLE
            return
        self._initialized = True
        self.engine_status = EngineStatus.IDLE

    def terminate(self) -> None:
        self._initialized = False
        self.engine_status = EngineStatus.IDLE

    def set_reserve_margin(self, margin: float) -> None:
        clamped = min(max(float(margin), 0.0), 0.9)
        self.config.reserve_margin = clamped
        for name, cfg in self._provider_configs():
            cfg.reserve_margin = clamped
            if name in self.quotas:
                self.quotas[name].config.reserve_margin = clamped

    def _get_provider_config(self, provider_name: str) -> Optional[ProviderConfig]:
        return {
            "groq": self.config.groq,
            "openrouter": self.config.openrouter,
            "gemini": self.config.gemini,
        }.get(provider_name)

    def is_provider_eligible(self, provider_name: str, model: str) -> bool:
        if not self.config.global_enabled:
            return False
        provider_config = self._get_provider_config(provider_name)
        if provider_config is None or not provider_config.enabled:
            return False
        if provider_config.is_paid is not False and not (
            self.config.paid_overage_consent and self.config.paid_budget_usd > 0
        ):
            return False
        if provider_config.model_allowlist and model not in provider_config.model_allowlist:
            logger.debug("Model %s not in allowlist for %s", model, provider_name)
            return False
        return True

    def _check_circuit_breaker(self, provider_name: str) -> bool:
        expiry = self._circuit_breakers.get(provider_name)
        if expiry is not None:
            if time.time() < expiry:
                return True
            del self._circuit_breakers[provider_name]
        return False

    def engage_cooldown(self, provider_name: str, duration_sec: Optional[float] = None) -> None:
        cfg = self._get_provider_config(provider_name)
        cooldown = duration_sec if duration_sec is not None else (cfg.cooldown_sec if cfg else 30.0)
        self._circuit_breakers[provider_name] = time.time() + max(cooldown, 0.0)
        logger.warning("Cooldown engaged for %s (%.1fs)", provider_name, cooldown)

    def _set_circuit_breaker(self, provider_name: str, duration_sec: Optional[float] = None) -> None:
        self.engage_cooldown(provider_name, duration_sec)

    def _resolve_model(self, provider_config: ProviderConfig, requested: Optional[str]) -> str:
        if requested:
            return requested
        if provider_config.model_allowlist:
            return provider_config.model_allowlist[0]
        return "default-model"

    def submit_request(
        self,
        provider: str,
        model: Optional[str],
        prompt: str,
        approved: bool = False,
        estimated_units: float = 1.0,
        **kwargs: Any,
    ) -> GatewayResult:
        """Submit a request to a single auxiliary provider with strict gating."""
        start = time.monotonic()
        provider_config = self._get_provider_config(provider)
        resolved_model = self._resolve_model(provider_config, model) if provider_config else (model or "none")
        result = GatewayResult(success=False, provider=provider, model=resolved_model)

        # 1. Master switch
        if not self.config.global_enabled:
            result.error = "Auxiliary gateway disabled (global_enabled=False)"
            result.quota_result = "denied"
            return result

        # 2. Provider existence & enablement
        if provider_config is None or not provider_config.enabled:
            result.error = f"Provider {provider} disabled"
            result.quota_result = "denied"
            return result

        # 3. Paid / unknown-billing fallback protection (fail closed unless explicitly free or consented)
        if provider_config.is_paid is not False and not (
            self.config.paid_overage_consent and self.config.paid_budget_usd > 0
        ):
            label = "Paid" if provider_config.is_paid is True else "Unclassified (is_paid=None)"
            result.error = f"{label} provider {provider} blocked without explicit owner consent"
            result.quota_result = "denied"
            return result

        # 4. Cooldown / circuit breaker
        if self._check_circuit_breaker(provider):
            result.error = f"Provider {provider} under cooldown"
            result.quota_result = "cooldown"
            return result

        # 5. Model allowlist
        if not self.is_provider_eligible(provider, resolved_model):
            result.error = f"Model {resolved_model} not allowlisted for {provider}"
            result.quota_result = "denied"
            return result

        # 6. Atomic quota reservation
        quota_mgr = self.quotas.get(provider)
        reserved = False
        if quota_mgr is not None:
            q_status, q_msg = quota_mgr.reserve(estimated_units)
            if q_status != QuotaResult.OK:
                result.error = f"Quota rejected for {provider}: {q_msg}"
                result.quota_result = "exceeded" if q_status == QuotaResult.EXCEEDED else "denied"
                return result
            reserved = True

        # 7. Dispatch only to explicitly registered handler; never fabricate live API responses
        handler = self._provider_handlers.get(provider)
        if handler is None:
            if reserved and quota_mgr is not None:
                quota_mgr.release(estimated_units)
            result.error = f"Auxiliary provider {provider} has no configured client/handler (live calls disabled)"
            result.quota_result = "unavailable"
            return result

        try:
            payload = handler(provider, resolved_model, prompt)
            elapsed_ms = round((time.monotonic() - start) * 1000, 2)
            ok = bool(payload.get("success", False))
            if not ok:
                if reserved and quota_mgr is not None:
                    quota_mgr.release(estimated_units)
                if payload.get("rate_limited"):
                    retry_after = payload.get("retry_after_sec")
                    self.engage_cooldown(provider, float(retry_after) if retry_after is not None else None)
                    result.quota_result = "cooldown"
                else:
                    result.quota_result = "error"
                result.error = str(payload.get("error", f"{provider} call failed"))
                result.execution_time_ms = elapsed_ms
                return result

            tokens_used = int(payload.get("tokens_used", 0) or 0)
            if quota_mgr is not None:
                quota_mgr.record_consumption(estimated_units)
            return GatewayResult(
                success=True,
                provider=provider,
                model=resolved_model,
                content=str(payload.get("content", "")),
                tokens_used=tokens_used,
                execution_time_ms=elapsed_ms,
                quota_result="ok",
            )
        except Exception as exc:
            if reserved and quota_mgr is not None:
                quota_mgr.release(estimated_units)
            result.error = f"{provider} handler error: {exc}"
            result.quota_result = "error"
            result.execution_time_ms = round((time.monotonic() - start) * 1000, 2)
            return result

    def submit_with_routing(
        self,
        prompt: str,
        approved: bool = False,
        model: Optional[str] = None,
        estimated_units: float = 1.0,
        **kwargs: Any,
    ) -> GatewayResult:
        """Route through eligible providers in fixed order: Groq -> OpenRouter -> Gemini."""
        if not self.config.global_enabled:
            return GatewayResult(
                success=False,
                provider="none",
                model="none",
                error="Auxiliary gateway disabled (global_enabled=False)",
                content="",
                quota_result="denied",
            )

        provider_order = self._get_provider_order()
        last_error = "No eligible auxiliary provider configured"
        for provider in provider_order:
            result = self.submit_request(
                provider,
                model,
                prompt,
                approved=approved,
                estimated_units=estimated_units,
                **kwargs,
            )
            if result.success:
                return result
            last_error = result.error or last_error
            if result.quota_result in ("exceeded", "denied", "cooldown", "unavailable"):
                continue
            break

        return GatewayResult(
            success=False,
            provider="none",
            model="none",
            error=last_error,
            content="",
            execution_time_ms=0.0,
            quota_result="denied",
        )

    def _get_provider_order(self) -> List[str]:
        return [
            name
            for name in PROVIDER_ORDER
            if (cfg := self._get_provider_config(name)) is not None and cfg.enabled
        ]

    def get_quota_cards(self) -> List[Dict[str, Any]]:
        """Return UI-compatible quota cards for Groq -> OpenRouter -> Gemini."""
        cards: List[Dict[str, Any]] = []
        margin_pct = int(round(self.config.reserve_margin * 100))
        notes = {
            "groq": "Disabled by default (P0). Configure authorized limits before enabling.",
            "openrouter": "Free-tier allowlist only; no paid fallback without owner consent.",
            "gemini": "Project-level quotas not yet configured. RPD resets at Pacific midnight.",
        }
        now = time.time()
        for idx, name in enumerate(PROVIDER_ORDER, start=1):
            cfg = self._get_provider_config(name)
            quota_mgr = self.quotas.get(name)
            state = quota_mgr.get_state() if quota_mgr else None
            expiry = self._circuit_breakers.get(name)
            in_cooldown = expiry is not None and now < expiry
            enabled = bool(self.config.global_enabled and cfg and cfg.enabled)
            has_handler = name in self._provider_handlers

            if not enabled:
                status = "disabled"
                certainty = "unknown"
            elif in_cooldown:
                status = "cooldown"
                certainty = "estimated" if state and state.reservation_count > 0 else "unknown"
            elif state and state.ceiling > 0 and state.is_exhausted:
                status = "exhausted"
                certainty = "estimated"
            elif state and state.ceiling > 0 and has_handler:
                status = "healthy"
                certainty = "estimated" if state.reservation_count > 0 else "unknown"
            else:
                status = "unknown"
                certainty = "unknown"

            cooldown_iso = (
                datetime.fromtimestamp(expiry, tz=timezone.utc).isoformat()
                if in_cooldown and expiry is not None
                else None
            )
            rpm_limit = cfg.rate_limit_per_minute if cfg else None
            if rpm_limit is None and state and state.ceiling > 0:
                rpm_limit = int(state.ceiling)

            cards.append({
                "provider": name,
                "label": PROVIDER_LABELS[name],
                "order": idx,
                "enabled": enabled,
                "status": status,
                "usage_certainty": certainty,
                "rpm_used": int(state.reserved) if state else 0,
                "rpm_limit": rpm_limit,
                "tpm_used": 0,
                "tpm_limit": None,
                "rpd_used": int(state.total_consumed) if state else 0,
                "rpd_limit": None,
                "reserve_margin_percent": margin_pct,
                "cooldown_until": cooldown_iso,
                "paid_fallback_blocked": not (
                    self.config.paid_overage_consent and self.config.paid_budget_usd > 0
                ),
                "note": notes[name],
            })
        return cards

    def get_status(self) -> Dict[str, Any]:
        provider_statuses: Dict[str, Dict[str, Any]] = {}
        for name in PROVIDER_ORDER:
            cfg = self._get_provider_config(name)
            quota_mgr = self.quotas.get(name)
            state = quota_mgr.get_state() if quota_mgr else None
            provider_statuses[name] = {
                "enabled": bool(cfg.enabled) if cfg else False,
                "global_enabled": self.config.global_enabled,
                "status": state.usage_ratio if state else 0.0,
                "is_exhausted": state.is_exhausted if state else True,
                "cooldown_active": self._check_circuit_breaker(name),
                "has_handler": name in self._provider_handlers,
            }
        return {
            "global_enabled": self.config.global_enabled,
            "default_provider": self.config.default_provider,
            "paid_fallback_blocked": not (
                self.config.paid_overage_consent and self.config.paid_budget_usd > 0
            ),
            "providers": provider_statuses,
            "engine_status": self.engine_status.value,
            "initialized": self._initialized,
        }


def create_default_gateway() -> AuxiliaryGateway:
    """Create an auxiliary gateway with all providers disabled (P0 default)."""
    config = AuxiliaryGatewayConfig(
        groq=ProviderConfig(name="groq", enabled=False, priority=1),
        openrouter=ProviderConfig(name="openrouter", enabled=False, priority=2),
        gemini=ProviderConfig(name="gemini", enabled=False, priority=3),
        global_enabled=False,
        default_provider="none",
        paid_overage_consent=False,
        paid_budget_usd=0.0,
    )
    return AuxiliaryGateway(config)
