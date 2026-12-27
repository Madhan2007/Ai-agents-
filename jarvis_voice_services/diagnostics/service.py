"""Typed diagnostics and configuration service for the UI agent and CLI doctor.

Aggregates:
- Audio device configuration and live detection
- Speech model setup/download status
- Hardware compatibility report
- Voice language settings & Tamil/Tanglish readiness
- Microphone permission check
- Local voice availability summary
- Desktop service health checks
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from ..audio.devices import AudioDeviceManager
from ..audio.permissions import check_microphone_permission
from ..config import VoiceDesktopConfig, validate_config
from ..contracts import (
    DiagnosticsSnapshot,
    HardwareProfile,
    ServiceHealth,
    ServiceStatus,
    STTProviderProtocol,
    TTSProviderProtocol,
    VoiceAvailability,
    utc_now_iso,
)
from ..desktop.hotkeys import GlobalHotkeyService
from ..desktop.notifications import DesktopNotificationService
from ..desktop.system_info import detect_hardware_profile, evaluate_hardware_compatibility
from ..desktop.tray import SystemTrayService
from ..stt.base import get_model_setup_statuses
from ..stt.evaluator import evaluate_stt_options, evaluate_tamil_tanglish_readiness


class DiagnosticsService:
    """Produces typed, secret-free health and configuration snapshots."""

    def __init__(
        self,
        config: Optional[VoiceDesktopConfig] = None,
        *,
        device_manager: Optional[AudioDeviceManager] = None,
        stt_provider: Optional[STTProviderProtocol] = None,
        tts_provider: Optional[TTSProviderProtocol] = None,
        notification_service: Optional[DesktopNotificationService] = None,
        tray_service: Optional[SystemTrayService] = None,
        hotkey_service: Optional[GlobalHotkeyService] = None,
        hardware_detector=None,
        permission_checker=None,
    ) -> None:
        self.config = config or VoiceDesktopConfig()
        self.device_manager = device_manager or AudioDeviceManager()
        self.stt_provider = stt_provider
        self.tts_provider = tts_provider
        self.notification_service = notification_service
        self.tray_service = tray_service
        self.hotkey_service = hotkey_service
        self._hardware_detector = hardware_detector or detect_hardware_profile
        self._permission_checker = permission_checker or check_microphone_permission

    def collect_snapshot(self, *, probe_microphone: bool = False) -> DiagnosticsSnapshot:
        """Build a full typed diagnostics snapshot safe for UI display."""
        hardware: HardwareProfile = self._hardware_detector()
        compatibility = tuple(evaluate_hardware_compatibility(hardware))
        devices = self.device_manager.list_devices(refresh=True)
        inputs = tuple(d for d in devices if d.kind in ("input", "duplex"))
        outputs = tuple(d for d in devices if d.kind in ("output", "duplex"))
        default_in, _ = self.device_manager.resolve_input(self.config.audio.input_device_id)
        default_out, _ = self.device_manager.resolve_output(self.config.audio.output_device_id)
        permission = self._permission_checker(
            probe_backend=probe_microphone,
            device_id=self.config.audio.input_device_id or (default_in.device_id if default_in else None),
        )
        models = tuple(get_model_setup_statuses(self.config.stt))
        voices = tuple(self.tts_provider.list_voices()) if self.tts_provider else ()

        any_model_installed = any(m.installed for m in models)
        stt_runtime_present = bool(self.stt_provider.is_available()) if self.stt_provider else False
        if self.stt_provider is not None and self.stt_provider.backend_name == "whisper_cpp":
            stt_available = stt_runtime_present and (self.stt_provider.is_loaded or any_model_installed)
        elif self.stt_provider is not None:
            stt_available = stt_runtime_present
        else:
            stt_available = any_model_installed

        tts_available = bool(self.tts_provider.is_available()) if self.tts_provider else bool(
            hardware.available_binaries.get("say") or hardware.available_binaries.get("espeak-ng")
        )
        input_available = len(inputs) > 0

        blockers: List[str] = []
        if not input_available:
            blockers.append("No microphone input device detected.")
        if not stt_available:
            if stt_runtime_present and not any_model_installed:
                blockers.append(
                    f"STT runtime present ({self.stt_provider.backend_name}), "
                    f"but model '{self.config.stt.model_id}' is not downloaded yet."
                )
            elif self.stt_provider is None and hardware.available_binaries.get("whisper-cli") and not any_model_installed:
                blockers.append(
                    f"whisper-cli installed, but model '{self.config.stt.model_id}' is not downloaded yet."
                )
            else:
                blockers.append("No local STT runtime available.")
        if not tts_available:
            blockers.append("No local TTS runtime available.")
        cfg_errors = validate_config(self.config)
        blockers.extend(cfg_errors)

        availability = VoiceAvailability(
            voice_enabled=bool(self.config.orchestrator.enabled),
            input_available=input_available,
            stt_available=stt_available,
            tts_available=tts_available,
            permission_state=permission.state,
            active_stt_backend=self.stt_provider.backend_name if self.stt_provider else None,
            active_tts_backend=self.tts_provider.backend_name if self.tts_provider else None,
            default_input_device=default_in.name if default_in else None,
            default_output_device=default_out.name if default_out else None,
            text_fallback_ready=True,
            blockers=tuple(blockers),
        )

        services = tuple(self._check_services(input_available, stt_available, tts_available, cfg_errors))
        return DiagnosticsSnapshot(
            generated_at=utc_now_iso(),
            hardware=hardware,
            compatibility=compatibility,
            voice_availability=availability,
            input_devices=inputs,
            output_devices=outputs,
            tts_voices=voices,
            models=models,
            services=services,
        )

    def _check_services(
        self,
        input_available: bool,
        stt_available: bool,
        tts_available: bool,
        cfg_errors: List[str],
    ) -> List[ServiceHealth]:
        results: List[ServiceHealth] = []
        results.append(
            ServiceHealth(
                name="configuration",
                status=ServiceStatus.HEALTHY if not cfg_errors else ServiceStatus.DEGRADED,
                detail="Valid P0 local-only configuration." if not cfg_errors else "; ".join(cfg_errors),
                capabilities=("toml", "json", "validation"),
            )
        )
        results.append(
            ServiceHealth(
                name="audio_input",
                status=ServiceStatus.HEALTHY if input_available else ServiceStatus.UNAVAILABLE,
                detail="Input device ready." if input_available else "No microphone detected.",
                capabilities=("push_to_talk", "vad", "noise_gate"),
            )
        )
        results.append(
            ServiceHealth(
                name="stt",
                status=ServiceStatus.HEALTHY if stt_available else ServiceStatus.UNAVAILABLE,
                detail=(
                    f"Backend={self.stt_provider.backend_name}, model={self.stt_provider.model_id}, "
                    f"loaded={self.stt_provider.is_loaded}"
                    if self.stt_provider
                    else "Provider not initialized."
                ),
                capabilities=("local_only", "cpu_friendly"),
            )
        )
        results.append(
            ServiceHealth(
                name="tts",
                status=ServiceStatus.HEALTHY if tts_available else ServiceStatus.UNAVAILABLE,
                detail=(
                    f"Backend={self.tts_provider.backend_name}, muted={self.config.tts.muted}"
                    if self.tts_provider
                    else "Provider not initialized."
                ),
                capabilities=("local_only", "interruptible", "queue"),
            )
        )
        if self.notification_service is not None:
            ok = self.notification_service.is_available()
            results.append(
                ServiceHealth(
                    name="notifications",
                    status=ServiceStatus.HEALTHY if ok else ServiceStatus.UNAVAILABLE,
                    detail="Brokered desktop notification service.",
                    capabilities=("policy_brokered",),
                )
            )
        if self.tray_service is not None:
            results.append(
                ServiceHealth(
                    name="system_tray",
                    status=ServiceStatus.HEALTHY if self.tray_service.enabled else ServiceStatus.DISABLED,
                    detail=f"running={self.tray_service.is_running}",
                    capabilities=("mic_indicator", "menu_state"),
                )
            )
        if self.hotkey_service is not None:
            results.append(
                ServiceHealth(
                    name="hotkeys",
                    status=ServiceStatus.HEALTHY if self.hotkey_service.enabled else ServiceStatus.DISABLED,
                    detail=f"bindings={len(self.hotkey_service.list_bindings())}, active={self.hotkey_service.is_active}",
                    capabilities=("conflict_detection", "policy_brokered"),
                )
            )
        return results

    def get_language_settings_summary(self) -> Dict[str, Any]:
        """Return voice language configuration plus honest Tamil/Tanglish readiness."""
        return {
            "stt_language": self.config.stt.language,
            "tts_language": self.config.tts.language,
            "tts_voice_id": self.config.tts.voice_id,
            "confidence_review_threshold": self.config.stt.confidence_review_threshold,
            "readiness": evaluate_tamil_tanglish_readiness(),
        }

    def get_stt_evaluation(self) -> Dict[str, Any]:
        """Return hardware-grounded comparison of local STT engines."""
        hw = self._hardware_detector()
        return {
            "hardware": hw.to_dict(),
            "options": evaluate_stt_options(hw),
            "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
