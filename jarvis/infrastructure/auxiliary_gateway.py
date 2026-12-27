"""Auxiliary LLM gateway for JARVIS.

Provides optional text inference path through Groq, OpenRouter, and Gemini APIs.
All auxiliary gateways are disabled by default and require explicit owner configuration.
Never call every provider for one request. Use deterministic local logic first.

Design principles:
- Deny-by-default: no auxiliary calls in P0 mode
- Configurable model allowlists
- Rate-limit tracking per provider
- Budget checking and cooldowns
- Circuit breakers for failing providers
- Safe offline degradation
- No automatic paid fallback
"""

from __future__ import annotations

import time
import logging
from typing import Optional, Dict, Any, List
from dataclasses import dataclass, field

from .quota_manager import QuotaManager, QuotaResult, QuotaState, create_quota_manager
from .engine_interface import AgentEngine, AgentRequest, AgentResponse, EngineStatus, EngineResult, session_manager

logger = logging.getLogger(__name__)


@dataclass
class ProviderConfig:
    """Configuration for a single LLM provider."""
    name: str
    enabled: bool = False
    api_key: str = ""  # Filled from env or config, never in code
    model_allowlist: List[str] = field(default_factory=list)
    max_tokens: int = 4096
    temperature: float = 0.7
    rate_limit_per_minute: int = 60
    cooldown_sec: float = 30.0
    reserve_margin: float = 0.2
    priority: int = 1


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
    quota_result: Optional[str] = None


@dataclass
class AuxiliaryGatewayConfig:
    """Overall configuration for the auxiliary gateway system."""
    groq: ProviderConfig = field(default_factory=lambda: ProviderConfig(name="groq"))
    openrouter: ProviderConfig = field(default_factory=lambda: ProviderConfig(name="openrouter"))
    gemini: ProviderConfig = field(default_factory=lambda: ProviderConfig(name="gemini"))
    default_provider: str = "none"  # none, groq, openrouter, gemini
    global_enabled: bool = False  # Master switch


class AuxiliaryGateway:
    """Manages auxiliary LLM gateways (Groq, OpenRouter, Gemini).

    Key behaviors:
    - All gateways disabled by default (global_enabled=False, per-provider enabled=False)
    - Deterministic local logic always preferred
    - Gateway calls only for explicitly eligible tasks
    - Quota tracking and reserve margin enforcement
    - Circuit breakers for failing providers
    - Safe offline degradation when all gateways disabled
    """

    def __init__(self, config: AuxiliaryGatewayConfig = None):
        if config is None:
            config = AuxiliaryGatewayConfig()
        self.config = config
        self.quotas: Dict[str, QuotaManager] = {}
        self.engine_status: EngineStatus = EngineStatus.IDLE
        self._provider_instances: Dict[str, Optional[AgentEngine]] = {}
        self._circuit_breakers: Dict[str, float] = {}  # expiry timestamps
        self._initialized = False

        # Initialize quota managers for each provider
        for provider_name, provider_config in self._provider_configs():
            self.quotas[provider_name] = create_quota_manager(
                group=provider_name,
                ceiling=provider_config.reserve_margin * 100,  # scaled ceiling
                reserve_margin=provider_config.reserve_margin,
            )

        logger.info("AuxiliaryGateway initialized: default=%s, global_enabled=%s", self.config.default_provider, self.config.global_enabled)

    def _provider_configs(self) -> List[tuple]:
        """Return list of (name, ProviderConfig) tuples."""
        return [
            ("groq", self.config.groq),
            ("openrouter", self.config.openrouter),
            ("gemini", self.config.gemini),
        ]

    def initialize(self) -> None:
        """Initialize all configured providers."""
        if not self.config.global_enabled:
            logger.info("Auxiliary gateway disabled by config (global_enabled=False)")
            self.engine_status = EngineStatus.IDLE
            return

        for name, provider_config in self._provider_configs():
            if provider_config.enabled:
                # In real implementation, would create actual engine instance
                # with API client setup. For now, mark as configured.
                logger.info("Provider configured: %s (models: %s)", provider_config.name, provider_config.model_allowlist)
                self.engine_status = EngineStatus.IDLE

        self._initialized = True
        logger.info("Auxiliary gateway initialization complete")

    def terminate(self) -> None:
        """Clean shutdown of all providers."""
        self._initialized = False
        self.engine_status = EngineStatus.IDLE
        logger.info("Auxiliary gateway terminated")

    def is_provider_eligible(self, provider_name: str, model: str) -> bool:
        """Check if a provider+model combination is eligible for use."""
        if not self.config.global_enabled:
            return False

        provider_config = self._get_provider_config(provider_name)
        if not provider_config.enabled:
            return False

        # Check model allowlist
        if provider_config.model_allowlist and model not in provider_config.model_allowlist:
            logger.debug("Model %s not in allowlist for %s", model, provider_name)
            return False

        return True

    def _get_provider_config(self, provider_name: str) -> ProviderConfig:
        """Get ProviderConfig for the given name."""
        providers = {
            "groq": self.config.groq,
            "openrouter": self.config.openrouter,
            "gemini": self.config.gemini,
        }
        return providers.get(provider_name, self.config.groq)

    def _check_circuit_breaker(self, provider_name: str) -> bool:
        """Check if provider is under circuit breaker cooldown."""
        if provider_name in self._circuit_breakers:
            expiry = self._circuit_breakers[provider_name]
            if time.time() < expiry:
                logger.debug("Provider %s under circuit breaker cooldown", provider_name)
                return True
            # Cooldown expired, remove
            del self._circuit_breakers[provider_name]
        return False

    def _set_circuit_breaker(self, provider_name: str, duration_sec: float = None) -> None:
        """Engage circuit breaker for a provider."""
        if duration_sec is None:
            duration_sec = 30.0  # default cooldown
        self._circuit_breakers[provider_name] = time.time() + duration_sec
        logger.warning("Circuit breaker engaged for %s (cooldown: %.1fs)", provider_name, duration_sec)

    def submit_request(self, provider: str, model: str, prompt: str, approved: bool = False, **kwargs) -> GatewayResult:
        """Submit a request to an auxiliary provider.

        Core behavior:
        - Check if gateway is enabled (global + provider-level)
        - Check circuit breaker
        - Check quota reservation
        - If any check fails, return failed result without calling API
        - Only then attempt actual provider call (not implemented in this stub)
        """
        result = GatewayResult(success=False, provider=provider, model=model)

        # 1. Master switch check
        if not self.config.global_enabled:
            result.error = "Auxiliary gateway disabled (global_enabled=False)"
            result.quota_result = "denied"
            return result

        # 2. Provider-level check
        provider_config = self._get_provider_config(provider)
        if not provider_config.enabled:
            result.error = f"Provider {provider} disabled"
            result.quota_result = "denied"
            return result

        # 3. Circuit breaker check
        if self._check_circuit_breaker(provider):
            result.error = f"Provider {provider} under circuit breaker cooldown"
            result.quota_result = "denied"
            return result

        # 4. Model eligibility check
        if not self.is_provider_eligible(provider, model):
            result.error = f"Model {model} not allowlisted for {provider}"
            result.quota_result = "denied"
            return result

        # 5. Quota reservation
        quota_mgr = self.quotas.get(provider)
        if quota_mgr:
            quota_result, quota_message = quota_mgr.reserve(1.0)  # 1.0 token unit estimate
            if quota_result != QuotaResult.OK:
                result.error = f"Quota exceeded: {quota_message}"
                result.quota_result = quota_message
                return result
            result.quota_result = quota_message
        else:
            result.quota_result = "ok"

        # 6. In real implementation, would call the actual API here
        # For now, return a simulated response reflecting the constrained design
        result.success = False
        result.error = "Auxiliary gateway: live API calls disabled until configured"
        result.content = f"Gateway {provider} ({model}) call not enabled - use deterministic local logic"
        result.execution_time_ms = 0.0

        # If quota was reserved but call fails, we should release it
        # In production this would be in a try/finally block

        logger.info("Auxiliary gateway request rejected (expected in P0): %s/%s", provider, model)
        return result

    def submit_with_routing(self, prompt: str, approved: bool = False, **kwargs) -> GatewayResult:
        """Route a request through available providers in priority order.

        Tries providers in configured priority order, stopping at the first
        that accepts the request. All checks (circuit breaker, quota, allowlist)
        are performed before any API call.
        """
        # Determine provider order based on config priority
        provider_order = self._get_provider_order()

        for provider in provider_order:
            # Get a model - in real use this would be determined by the task
            model = kwargs.get("model", "default-model")

            result = self.submit_request(provider, model, prompt, approved=approved, **kwargs)
            if result.success:
                return result
            # If quota exceeded or denied, try next provider
            elif result.quota_result in ("exceeded", "denied"):
                continue
            # Other errors - don't infinite loop, stop
            else:
                break

        # No provider accepted the request
        return GatewayResult(
            success=False,
            provider="none",
            model="none",
            error="No auxiliary provider accepted the request",
            content="All auxiliary gateways unavailable - using deterministic local logic",
            execution_time_ms=0.0,
            quota_result="denied",
        )

    def _get_provider_order(self) -> List[str]:
        """Return provider list ordered by priority."""
        order = []
        for name in ["groq", "openrouter", "gemini"]:
            provider_config = self._get_provider_config(name)
            if provider_config.enabled:
                order.append(name)
        # Add default if nothing else enabled
        if not order and self.config.default_provider != "none":
            order.append(self.config.default_provider)
        return order

    def get_status(self) -> Dict[str, Any]:
        """Return overall gateway status."""
        provider_statuses = {}
        for name in ["groq", "openrouter", "gemini"]:
            provider_config = self._get_provider_config(name)
            quota_mgr = self.quotas.get(name)
            provider_statuses[name] = {
                "enabled": provider_config.enabled,
                "global_enabled": self.config.global_enabled,
                "status": quota_mgr.get_state().usage_ratio if quota_mgr else 0,
                "is_exhausted": quota_mgr.get_state().is_exhausted if quota_mgr else False,
            } if provider_config or self.config.global_enabled else {
                "enabled": False,
                "global_enabled": self.config.global_enabled,
            }

        return {
            "global_enabled": self.config.global_enabled,
            "default_provider": self.config.default_provider,
            "providers": provider_statuses,
            "engine_status": self.engine_status.value,
            "initialized": self._initialized,
        }


# Convenience function for common configuration
def create_default_gateway() -> AuxiliaryGateway:
    """Create an auxiliary gateway with all providers disabled (P0 default)."""
    config = AuxiliaryGatewayConfig(
        groq=ProviderConfig(name="groq", enabled=False),
        openrouter=ProviderConfig(name="openrouter", enabled=False),
        gemini=ProviderConfig(name="gemini", enabled=False),
        global_enabled=False,
        default_provider="none",
    )
    return AuxiliaryGateway(config)
