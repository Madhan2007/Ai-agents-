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
  group: 'core' | 'governance' | 'infrastructure';
}

const NAV_ITEMS: NavItem[] = [
  { id: 'chat', label: 'Chat', icon: MessageSquare, group: 'core' },
  { id: 'voice', label: 'Voice', icon: Mic, group: 'core' },
  { id: 'active-task', label: 'Active task', icon: Activity, group: 'core' },
  { id: 'history', label: 'Task history', icon: History, group: 'core' },
  { id: 'permissions', label: 'Permissions', icon: ShieldCheck, group: 'governance' },
  { id: 'memory', label: 'Memory', icon: Brain, group: 'governance' },
  { id: 'logs', label: 'Activity logs', icon: ScrollText, group: 'governance' },
  { id: 'engines', label: 'Engines', icon: Cpu, group: 'infrastructure' },
  { id: 'quota', label: 'Quota', icon: Gauge, group: 'infrastructure' },
  { id: 'settings', label: 'Settings', icon: Settings, group: 'infrastructure' },
  { id: 'wizard', label: 'Setup wizard', icon: Wand2, group: 'infrastructure' },
];

const GROUP_TITLES: Record<NavItem['group'], string> = {
  core: 'Workspace',
  governance: 'Governance',
  infrastructure: 'Infrastructure',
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
    snapshot?.tasks.filter((t) => ['RECEIVED', 'ROUTED', 'WAITING_APPROVAL', 'RUNNING', 'VERIFYING'].includes(t.status))
      .length ?? 0;

  const handleSelect = (view: ViewId) => {
    setActiveView(view);
    setDrawerOpen(false);
  };

  const renderNavGroup = (group: NavItem['group']) => {
    const items = NAV_ITEMS.filter((i) => i.group === group);
    return (
      <div key={group} className="space-y-1">
        <p className="px-3 pb-1 pt-3 text-[11px] font-medium text-ink-muted">{GROUP_TITLES[group]}</p>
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
              className={`flex w-full items-center justify-between rounded-[var(--radius-control)] px-3 py-2 text-left text-sm transition-colors ${
                active
                  ? 'bg-accent-soft text-accent border border-accent/25 font-medium'
                  : 'text-ink-secondary hover:bg-raised hover:text-ink border border-transparent'
              }`}
            >
              <span className="flex items-center gap-2.5">
                <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{item.label}</span>
              </span>
              {badge !== null ? (
                <span
                  aria-label={`${badge} pending`}
                  className={`inline-flex h-5 min-w-5 items-center justify-center rounded-full px-1.5 text-[11px] font-semibold tabular-nums ${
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
    <div className="flex h-full min-h-0 flex-col bg-canvas text-ink">
      {/* Skip link for keyboard-only users */}
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:absolute focus:left-3 focus:top-3 focus:z-50 focus:rounded-[var(--radius-control)] focus:bg-accent focus:px-3 focus:py-2 focus:text-sm focus:font-semibold focus:text-canvas"
      >
        Skip to main content
      </a>

      {/* Top instrument status bar */}
      <header className="flex h-14 shrink-0 items-center justify-between gap-3 border-b border-line bg-surface px-3 sm:px-4">
        <div className="flex min-w-0 items-center gap-2.5">
          <button
            type="button"
            onClick={() => setDrawerOpen((o) => !o)}
            aria-label={drawerOpen ? 'Close navigation menu' : 'Open navigation menu'}
            aria-expanded={drawerOpen}
            className="inline-flex h-9 w-9 items-center justify-center rounded-[var(--radius-control)] border border-line bg-raised text-ink hover:border-line-strong lg:hidden"
          >
            {drawerOpen ? <X className="h-4 w-4" aria-hidden="true" /> : <Menu className="h-4 w-4" aria-hidden="true" />}
          </button>

          <button
            type="button"
            onClick={() => handleSelect('chat')}
            className="flex items-center gap-2 rounded-[var(--radius-control)] px-1 py-1 text-left"
          >
            <span className="flex h-7 w-7 items-center justify-center rounded-md border border-accent/40 bg-accent-soft">
              <span className="h-2.5 w-2.5 rounded-full bg-accent" aria-hidden="true" />
            </span>
            <span className="text-sm font-semibold tracking-tight text-ink">JARVIS</span>
          </button>

          <span className="hidden h-5 w-px bg-line sm:inline-block" aria-hidden="true" />
          <h1 className="truncate text-sm font-medium text-ink-secondary">{VIEW_TITLES[activeView]}</h1>
        </div>

        <div className="flex items-center gap-2">
          <div className="hidden items-center gap-2 md:flex">
            {bridgeMode === 'live' ? (
              connectionState === 'reconnecting' ? (
                <StatusBadge tone="warn" icon="loading" label="Reconnecting…" />
              ) : connectionState === 'disconnected' ? (
                <StatusBadge tone="danger" icon="offline" label="Bridge disconnected" />
              ) : (
                <StatusBadge tone="ok" icon="check" label="Live local bridge" />
              )
            ) : bridgeMode === 'offline' ? (
              <StatusBadge tone="danger" icon="offline" label="Offline" />
            ) : (
              <StatusBadge tone="warn" icon="info" label="Test fixtures" />
            )}

            <StatusBadge
              tone={snapshot?.settings.default_policy_tier === 'R0' ? 'ok' : 'warn'}
              icon="shield"
              label={`Policy ${snapshot?.settings.default_policy_tier ?? 'R0'}`}
            />
          </div>

          <button
            type="button"
            onClick={() => void refresh()}
            disabled={loading}
            aria-label="Refresh status"
            className="inline-flex h-9 w-9 items-center justify-center rounded-[var(--radius-control)] border border-line bg-raised text-ink-secondary hover:border-line-strong hover:text-ink disabled:opacity-50"
          >
            <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} aria-hidden="true" />
          </button>

          <button
            type="button"
            onClick={() => setStopModalOpen(true)}
            aria-label={isEmergencyStopped ? 'System stopped — manage stop state' : 'Emergency stop (Ctrl+Shift+X)'}
            className={`inline-flex h-9 items-center gap-1.5 rounded-[var(--radius-control)] border px-3 text-xs font-semibold transition-colors ${
              isEmergencyStopped
                ? 'border-danger bg-danger text-white'
                : 'border-danger/50 bg-danger-soft text-danger hover:bg-danger hover:text-white'
            }`}
          >
            <OctagonX className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span className="hidden sm:inline">{isEmergencyStopped ? 'Stopped' : 'Stop'}</span>
          </button>
        </div>
      </header>

      {/* Honest banner when using Test Fixtures or Emergency Stop */}
      {isEmergencyStopped ? (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-2 border-b border-danger/40 bg-danger-soft px-4 py-2 text-xs text-ink"
        >
          <span className="flex items-center gap-2 font-medium">
            <OctagonX className="h-4 w-4 text-danger" aria-hidden="true" />
            Emergency stop is active. All new dispatches and voice playback are halted.
          </span>
          <button
            type="button"
            onClick={() => setStopModalOpen(true)}
            className="rounded-[var(--radius-control)] border border-danger/50 bg-canvas px-2.5 py-1 text-xs font-medium text-danger hover:bg-danger hover:text-white"
          >
            Inspect & resume
          </button>
        </div>
      ) : bridgeMode === 'fixtures' ? (
        <div
          role="note"
          className="flex flex-wrap items-center justify-between gap-2 border-b border-warn/25 bg-warn-soft/70 px-4 py-1.5 text-xs text-warn"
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

      <div className="relative flex min-h-0 flex-1 overflow-hidden">
        {/* Mobile backdrop */}
        {drawerOpen ? (
          <button
            type="button"
            aria-label="Dismiss navigation menu"
            onClick={() => setDrawerOpen(false)}
            className="fixed inset-0 z-30 bg-black/60 lg:hidden"
          />
        ) : null}

        {/* Left navigation rail */}
        <nav
          aria-label="Main navigation"
          aria-hidden={false}
          className={`${
            drawerOpen ? 'translate-x-0 visible' : '-translate-x-full invisible lg:visible'
          } fixed inset-y-0 left-0 z-40 flex w-60 flex-col border-r border-line bg-surface px-3 py-3 transition-transform duration-150 lg:static lg:translate-x-0 lg:shrink-0`}
        >
          <div className="mb-2 flex items-center justify-between border-b border-line pb-2 lg:hidden">
            <span className="text-sm font-semibold text-ink">Navigation</span>
            <button
              type="button"
              onClick={() => setDrawerOpen(false)}
              aria-label="Close navigation drawer"
              className="inline-flex h-8 w-8 items-center justify-center rounded-[var(--radius-control)] border border-line bg-raised text-ink-secondary hover:text-ink"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
          <div className="flex-1 overflow-y-auto">
            {renderNavGroup('core')}
            {renderNavGroup('governance')}
            {renderNavGroup('infrastructure')}
          </div>

          <div className="mt-3 border-t border-line pt-3 px-2 text-[11px] leading-relaxed text-ink-muted">
            <p>Text and local audio only.</p>
            <p>No image, camera, or video input.</p>
            <p className="mt-1 font-mono text-[10px]">Shortcut: Ctrl+Shift+X Stop</p>
          </div>
        </nav>

        {/* Main view container */}
        <main
          id="main-content"
          tabIndex={-1}
          className="flex min-h-0 min-w-0 flex-1 flex-col overflow-y-auto bg-canvas p-4 sm:p-6 focus:outline-none"
        >
          <div key={activeView} className="animate-panel-reveal mx-auto flex w-full max-w-6xl flex-1 flex-col">
            {children}
          </div>
        </main>
      </div>

      {/* Toast feedback region */}
      <div
        aria-live="polite"
        aria-atomic="false"
        className="pointer-events-none fixed bottom-4 right-4 z-50 flex w-full max-w-sm flex-col gap-2 px-4 sm:px-0"
      >
        {toasts.map((toast) => (
          <div
            key={toast.id}
            role="status"
            className={`pointer-events-auto flex items-start justify-between gap-3 rounded-[var(--radius-panel)] border px-3.5 py-2.5 text-sm shadow-lg ${
              toast.tone === 'ok'
                ? 'border-ok/40 bg-ok-soft text-ok'
                : toast.tone === 'danger'
                  ? 'border-danger/40 bg-danger-soft text-danger'
                  : toast.tone === 'warn'
                    ? 'border-warn/40 bg-warn-soft text-warn'
                    : 'border-line-strong bg-elevated text-ink'
            }`}
          >
            <span>{toast.text}</span>
            <button
              type="button"
              onClick={() => dismissToast(toast.id)}
              aria-label="Dismiss notification"
              className="shrink-0 opacity-75 hover:opacity-100"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}
