"""Desktop integration services — all actions brokered by JARVIS security policy."""

from .hotkeys import GlobalHotkeyService
from .launcher import DEFAULT_APP_ALLOWLIST, AllowlistedAppLauncher
from .lifecycle import AppLifecycleManager, LifecycleState
from .notifications import DesktopNotificationService, FakeNotificationService
from .policy_client import JarvisPolicyBrokerClient, StrictFakePolicyBroker
from .system_info import detect_hardware_profile, evaluate_hardware_compatibility
from .tray import SystemTrayService

__all__ = [
    "DEFAULT_APP_ALLOWLIST",
    "AllowlistedAppLauncher",
    "AppLifecycleManager",
    "DesktopNotificationService",
    "FakeNotificationService",
    "GlobalHotkeyService",
    "JarvisPolicyBrokerClient",
    "LifecycleState",
    "StrictFakePolicyBroker",
    "SystemTrayService",
    "detect_hardware_profile",
    "evaluate_hardware_compatibility",
]
