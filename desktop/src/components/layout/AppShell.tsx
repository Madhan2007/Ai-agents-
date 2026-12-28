import {
  Activity,
  Brain,
  Cpu,
  Gauge,
  History,
  Menu,
  MessageSquare,
  Mic,
  OctagonX,
  RefreshCw,
  ScrollText,
  Settings,
  ShieldCheck,
  Wand2,
  X,
} from 'lucide-react';
import { useState, type ReactNode } from 'react';
import { FIXTURE_BANNER_TEXT } from '../../bridge/fixtures';
import { useJarvis } from '../../context/JarvisContext';
import type { ViewId } from '../../types/jarvis';
import { StatusBadge } from './StatusBadge';

interface NavItem {
  id: ViewId;
  label: string;
  icon: typeof MessageSquare;
  group: 'primary' | 'operate' | 'system';
}

const NAV_ITEMS: NavItem[] = [
  { id: 'chat', label: 'Chat', icon: MessageSquare, group: 'primary' },
  { id: 'voice', label: 'Voice', icon: Mic, group: 'primary' },
  { id: 'active-task', label: 'Active task', icon: Activity, group: 'operate' },
  { id: 'history', label: 'Task history', icon: History, group: 'operate' },
  { id: 'permissions', label: 'Permissions', icon: ShieldCheck, group: 'operate' },
  { id: 'memory', label: 'Memory', icon: Brain, group: 'system' },
  { id: 'logs', label: 'Activity logs', icon: ScrollText, group: 'system' },
  { id: 'engines', label: 'Engines', icon: Cpu, group: 'system' },
  { id: 'quota', label: 'Quota', icon: Gauge, group: 'system' },
  { id: 'settings', label: 'Settings', icon: Settings, group: 'system' },
  { id: 'wizard', label: 'Setup wizard', icon: Wand2, group: 'system' },
];

const GROUP_TITLES: Record<NavItem['group'], string> = {
  primary: 'Workspace',
  operate: 'Activity',
  system: 'System',
};

const VIEW_TITLES: Record<ViewId, string> = {
  chat: 'AI chat workspace',
  voice: 'Voice interaction',
  'active-task': 'Live task progress',
  history: 'Task history',
  permissions: 'Permission requests',
  memory: 'Personal memory',
  logs: 'Activity logs',
  engines: 'Engine status',
  quota: 'Quota monitoring',
  settings: 'Application settings',
  wizard: 'Initial configuration',
};

export function AppShell({ children }: { children: ReactNode }) {
  const {
    activeView,
    setActiveView,
    snapshot,
    bridgeMode,
    connectionState,
    isEmergencyStopped,
    setStopModalOpen,
    loading,
    refresh,
    toasts,
    dismissToast,
  } = useJarvis();
  const [drawerOpen, setDrawerOpen] = useState(false);

  const pendingApprovals = snapshot?.approvals.filter((a) => !a.consumed_at && a.decision === 'pending').length ?? 0;
  const activeTaskCount =
    snapshot?.tasks.filter((t) =>
      ['RECEIVED', 'ROUTED', 'WAITING_INPUT', 'WAITING_APPROVAL', 'RUNNING', 'VERIFYING', 'RECONCILING', 'PAUSED_QUOTA', 'CANCELLING'].includes(
        t.status,
      ),
    ).length ?? 0;

  const handleSelect = (view: ViewId) => {
    setActiveView(view);
    setDrawerOpen(false);
  };

  const renderNavGroup = (group: NavItem['group']) => {
    const items = NAV_ITEMS.filter((i) => i.group === group);
    return (
      <div key={group} className="space-y-0.5">
        <p className="px-3 pb-1 pt-5 text-[11px] font-medium text-ink-muted first:pt-1">{GROUP_TITLES[group]}</p>
        {items.map((item) => {
          const Icon = item.icon;
          const active = activeView === item.id;
          const badge =
            item.id === 'permissions' && pendingApprovals > 0
              ? pendingApprovals
              : item.id === 'active-task' && activeTaskCount > 0
                ? activeTaskCount
                : null;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => handleSelect(item.id)}
              aria-current={active ? 'page' : undefined}
              className={`group flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-[13px] transition-colors ${
                active
                  ? 'bg-raised text-ink font-medium'
                  : 'text-ink-secondary hover:bg-ink/[0.04] hover:text-ink'
              }`}
            >
              <span className="flex items-center gap-2.5">
                <Icon
                  className={`h-4 w-4 shrink-0 ${active ? 'text-ink' : 'text-ink-muted group-hover:text-ink-secondary'}`}
                  aria-hidden="true"
                />
                <span>{item.label}</span>
              </span>
              {badge !== null ? (
                <span
                  aria-label={`${badge} pending`}
                  className={`inline-flex h-5 min-w-5 items-center justify-center rounded-full px-1.5 font-mono text-[10px] font-semibold tabular-nums ${
                    item.id === 'permissions' ? 'bg-warn-soft text-warn' : 'bg-accent-soft text-accent'
                  }`}
                >
                  {badge}
                </span>
              ) : null}
            </button>
          );
        })}
      </div>
    );
  };

  return (
    <div className="flex h-full min-h-0 bg-canvas text-ink">
      {/* Skip link for keyboard-only users */}
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:absolute focus:left-3 focus:top-3 focus:z-50 focus:rounded-lg focus:bg-ink focus:px-3 focus:py-2 focus:text-sm focus:font-medium focus:text-canvas"
      >
        Skip to main content
      </a>

      {/* Mobile backdrop */}
      {drawerOpen ? (
        <button
          type="button"
          aria-label="Dismiss navigation menu"
          onClick={() => setDrawerOpen(false)}
          className="fixed inset-0 z-30 bg-ink/25 backdrop-blur-[1px] lg:hidden"
        />
      ) : null}

      {/* Full-height quiet sidebar (ChatGPT / Antigravity style — borderless soft tonal rail) */}
      <nav
        aria-label="Main navigation"
        className={`${
          drawerOpen ? 'translate-x-0 visible' : '-translate-x-full invisible lg:visible'
        } fixed inset-y-0 left-0 z-40 flex w-60 flex-col bg-surface px-3 py-3 transition-transform duration-150 lg:static lg:translate-x-0 lg:shrink-0`}
      >
        <div className="mb-3 flex items-center justify-between px-2 py-1">
          <button
            type="button"
            onClick={() => handleSelect('chat')}
            className="flex items-center gap-2 rounded-lg py-0.5 text-left"
          >
            <span className="h-2.5 w-2.5 rounded-full bg-accent" aria-hidden="true" />
            <span className="text-[14px] font-semibold tracking-tight text-ink">JARVIS</span>
          </button>

          <button
            type="button"
            onClick={() => setDrawerOpen(false)}
            aria-label="Close navigation drawer"
            className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-ink-secondary hover:bg-raised hover:text-ink lg:hidden"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto">
          {renderNavGroup('primary')}
          {renderNavGroup('operate')}
          {renderNavGroup('system')}
        </div>

        <div className="mt-4 px-3 pt-3 text-[11px] leading-relaxed text-ink-muted">
          <p>Text and local audio only.</p>
          <p>No image, camera, or video input.</p>
          <p className="mt-1 font-mono text-[10px] opacity-80">Ctrl+Shift+X Stop</p>
        </div>
      </nav>

      {/* Open main content column */}
      <div className="flex min-h-0 min-w-0 flex-1 flex-col bg-canvas">
        {/* Minimal floating-feel top bar (no heavy bottom box border) */}
        <header className="flex h-13 shrink-0 items-center justify-between gap-3 px-4 sm:px-6">
          <div className="flex min-w-0 items-center gap-2.5">
            <button
              type="button"
              onClick={() => setDrawerOpen((o) => !o)}
              aria-label={drawerOpen ? 'Close navigation menu' : 'Open navigation menu'}
              aria-expanded={drawerOpen}
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-ink-secondary hover:bg-surface hover:text-ink lg:hidden"
            >
              {drawerOpen ? <X className="h-4 w-4" aria-hidden="true" /> : <Menu className="h-4 w-4" aria-hidden="true" />}
            </button>
            <h1 className="truncate text-sm font-medium text-ink-secondary">{VIEW_TITLES[activeView]}</h1>
          </div>

          <div className="flex items-center gap-2.5">
            <div className="hidden items-center gap-3 sm:flex">
              {bridgeMode === 'live' ? (
                connectionState === 'reconnecting' ? (
                  <StatusBadge tone="warn" icon="loading" label="Reconnecting…" />
                ) : connectionState === 'disconnected' ? (
                  <StatusBadge tone="danger" icon="offline" label="Bridge disconnected" />
                ) : (
                  <StatusBadge tone="ok" label="Live local bridge" />
                )
              ) : bridgeMode === 'offline' ? (
                <StatusBadge tone="danger" icon="offline" label="Offline" />
              ) : (
                <StatusBadge tone="warn" label="Test fixtures" />
              )}

              <span className="text-xs font-medium text-ink-muted">
                Policy {snapshot?.settings.default_policy_tier ?? 'R0'}
              </span>
            </div>

            <button
              type="button"
              onClick={() => void refresh()}
              disabled={loading}
              aria-label="Refresh status"
              className="inline-flex h-8 w-8 items-center justify-center rounded-full text-ink-secondary transition-colors hover:bg-surface hover:text-ink disabled:opacity-40"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} aria-hidden="true" />
            </button>

            <button
              type="button"
              onClick={() => setStopModalOpen(true)}
              aria-label={isEmergencyStopped ? 'System stopped — manage stop state' : 'Emergency stop (Ctrl+Shift+X)'}
              className={`inline-flex h-8 items-center gap-1.5 rounded-full px-3 text-xs font-medium transition-colors ${
                isEmergencyStopped
                  ? 'bg-danger text-white'
                  : 'bg-danger-soft text-danger hover:bg-danger hover:text-white'
              }`}
            >
              <OctagonX className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span className="hidden sm:inline">{isEmergencyStopped ? 'Stopped' : 'Stop'}</span>
            </button>
          </div>
        </header>

        {/* Honest banner strictly for Emergency Stop or Test Fixtures */}
        {isEmergencyStopped ? (
          <div
            role="alert"
            className="mx-4 mb-2 flex flex-wrap items-center justify-between gap-2 rounded-xl bg-danger-soft px-4 py-2 text-xs text-danger sm:mx-6"
          >
            <span className="flex items-center gap-2 font-medium">
              <OctagonX className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              Emergency stop is active. All new dispatches and voice playback are halted.
            </span>
            <button
              type="button"
              onClick={() => setStopModalOpen(true)}
              className="font-medium underline underline-offset-2 hover:text-ink"
            >
              Inspect & resume
            </button>
          </div>
        ) : bridgeMode === 'fixtures' ? (
          <div
            role="note"
            className="mx-4 mb-2 flex flex-wrap items-center justify-between gap-2 rounded-xl bg-warn-soft px-4 py-2 text-xs text-warn sm:mx-6"
          >
            <span>{FIXTURE_BANNER_TEXT}</span>
            <button
              type="button"
              onClick={() => handleSelect('settings')}
              className="font-medium underline underline-offset-2 hover:text-ink"
            >
              Configure bridge
            </button>
          </div>
        ) : null}

        {/* Seamless open canvas */}
        <main
          id="main-content"
          tabIndex={-1}
          className="flex min-h-0 min-w-0 flex-1 flex-col overflow-y-auto px-4 pb-6 pt-2 sm:px-8 focus:outline-none"
        >
          <div
            key={activeView}
            className={`animate-panel-reveal mx-auto flex w-full flex-1 flex-col ${
              activeView === 'chat' ? 'max-w-3xl' : 'max-w-4xl'
            }`}
          >
            {children}
          </div>
        </main>
      </div>

      {/* Smooth floating toast region */}
      <div
        aria-live="polite"
        aria-atomic="false"
        className="pointer-events-none fixed bottom-5 right-5 z-50 flex w-full max-w-sm flex-col gap-2 px-4 sm:px-0"
      >
        {toasts.map((toast) => (
          <div
            key={toast.id}
            role="status"
            className={`pointer-events-auto flex items-start justify-between gap-3 rounded-xl px-4 py-3 text-sm shadow-[0_8px_30px_rgba(0,0,0,0.1)] ring-1 ring-black/[0.06] ${
              toast.tone === 'ok'
                ? 'bg-elevated text-ok'
                : toast.tone === 'danger'
                  ? 'bg-elevated text-danger'
                  : toast.tone === 'warn'
                    ? 'bg-elevated text-warn'
                    : 'bg-elevated text-ink'
            }`}
          >
            <span>{toast.text}</span>
            <button
              type="button"
              onClick={() => dismissToast(toast.id)}
              aria-label="Dismiss notification"
              className="shrink-0 opacity-60 hover:opacity-100"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}
