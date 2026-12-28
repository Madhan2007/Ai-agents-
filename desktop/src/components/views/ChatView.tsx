import { Mic, Send, Square, Terminal } from 'lucide-react';
import { useEffect, useRef, useState, type FormEvent } from 'react';
import { isTauriEnvironment } from '../../bridge/httpClient';
import { useJarvis } from '../../context/JarvisContext';
import { formatTime, shortId } from '../../utils/format';
import { LoadingSkeleton, StatePanel } from '../layout/EmptyState';
import { routeTone, StatusBadge, taskStatusBadge } from '../layout/StatusBadge';

const QUICK_COMMANDS = [
  'what time is it',
  'status',
  'remember Review E06 sandbox gate',
  'delete old logs',
];

export function ChatView() {
  const {
    snapshot,
    loading,
    error,
    bridgeMode,
    sendChat,
    abortStream,
    streamingDraft,
    isStreaming,
    busyAction,
    isEmergencyStopped,
    setActiveView,
    startManagedBridge,
    refresh,
  } = useJarvis();
  const [draft, setDraft] = useState('');
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'auto', block: 'end' });
  }, [snapshot?.messages.length, streamingDraft]);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const text = draft.trim();
    if (!text || busyAction) return;
    setDraft('');
    await sendChat(text, 'typed');
  };

  if (loading && !snapshot) return <LoadingSkeleton label="Loading conversation" />;
  if (bridgeMode === 'offline') {
    return (
      <StatePanel
        variant="offline"
        title="Offline mode active"
        description="JARVIS is disconnected from the local bridge. Reconnect or switch to Test Fixtures in Settings to continue."
        action={
          <button
            type="button"
            onClick={() => setActiveView('settings')}
            className="rounded-full bg-ink px-5 py-2 text-sm font-medium text-canvas hover:opacity-90"
          >
            Open settings
          </button>
        }
      />
    );
  }
  if (error && !snapshot) {
    return (
      <StatePanel
        variant="error"
        title="Local backend bridge unavailable"
        description={`${error} No mock or paid API fallback was used.`}
        action={
          <div className="flex flex-wrap gap-2">
            {isTauriEnvironment() ? (
              <button
                type="button"
                onClick={() => void startManagedBridge()}
                className="rounded-full bg-ink px-5 py-2 text-sm font-medium text-canvas hover:opacity-90"
              >
                Start local bridge
              </button>
            ) : null}
            <button
              type="button"
              onClick={() => void refresh()}
              className="rounded-full bg-surface px-4 py-2 text-sm font-medium text-ink hover:bg-raised"
            >
              Retry
            </button>
            <button
              type="button"
              onClick={() => setActiveView('settings')}
              className="rounded-full bg-surface px-4 py-2 text-sm font-medium text-ink hover:bg-raised"
            >
              Open settings
            </button>
          </div>
        }
      />
    );
  }

  const messages = snapshot?.messages ?? [];

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {/* Screen-reader & heading landmark with quiet presentation */}
      <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2 pb-1">
        <h2 className="sr-only">Conversation</h2>
        <p className="text-xs text-ink-muted">
          Deterministic local commands execute first. Model outputs are untrusted data.
        </p>
      </div>

      {/* Open, borderless conversation stream (ChatGPT / Antigravity feel) */}
      <div
        role="log"
        aria-live="polite"
        aria-label="Conversation transcript"
        className="flex-1 space-y-6 overflow-y-auto py-4"
      >
        {messages.length === 0 ? (
          <div className="flex h-full min-h-[260px] flex-col items-center justify-center py-12 text-center">
            <Terminal className="mb-3 h-7 w-7 text-ink-muted/70" aria-hidden="true" />
            <p className="text-lg font-medium tracking-tight text-ink">What would you like to run locally?</p>
            <p className="mt-1.5 text-sm text-ink-secondary">
              Try a deterministic command like &ldquo;status&rdquo; or &ldquo;what time is it&rdquo;.
            </p>
          </div>
        ) : (
          messages.map((msg) => {
            const isUser = msg.role === 'user';
            const badge = taskStatusBadge(msg.status);
            if (isUser) {
              return (
                <article key={msg.id} className="flex justify-end">
                  <div className="max-w-[82%] rounded-2xl bg-surface px-4 py-2.5 sm:max-w-[70%]">
                    <p className="whitespace-pre-wrap text-[15px] leading-relaxed text-ink">{msg.content}</p>
                    <p className="mt-1 text-right text-[11px] text-ink-muted">
                      {msg.source === 'voice' ? 'You (voice transcript)' : 'You'}{' '}
                      <span className="font-mono tabular-nums">{formatTime(msg.timestamp)}</span>
                    </p>
                  </div>
                </article>
              );
            }
            return (
              <article key={msg.id} className="space-y-1.5">
                <p className="max-w-[70ch] whitespace-pre-wrap text-[15px] leading-[1.68] text-ink">{msg.content}</p>
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1 pt-0.5 text-[11px] text-ink-muted">
                  <span className="font-medium text-ink-secondary">JARVIS</span>
                  <StatusBadge tone={routeTone(msg.route)} label={msg.route} />
                  <StatusBadge tone={badge.tone} icon={badge.icon} label={msg.status} />
                  <span className="font-mono tabular-nums">{formatTime(msg.timestamp)}</span>
                  {msg.task_id ? (
                    <span className="font-mono">#{shortId(msg.task_id, 14)}</span>
                  ) : null}
                  {typeof msg.elapsed_ms === 'number' ? (
                    <span className="font-mono tabular-nums">{msg.elapsed_ms} ms</span>
                  ) : null}
                </div>
              </article>
            );
          })
        )}
        {streamingDraft !== null ? (
          <article aria-label="Streaming response" className="space-y-1.5">
            <p className="max-w-[70ch] whitespace-pre-wrap text-[15px] leading-[1.68] text-ink">
              {streamingDraft || 'Routing request…'}
              <span className="ml-1 inline-block h-3.5 w-1.5 animate-pulse rounded-full bg-ink/70 align-middle" aria-hidden="true" />
            </p>
            <div className="flex items-center gap-2 text-[11px] text-ink-muted">
              <span className="font-medium text-ink-secondary">JARVIS</span>
              <StatusBadge tone="accent" icon="loading" label="Streaming" />
            </div>
          </article>
        ) : null}
        <div ref={endRef} />
      </div>

      {/* Floating smooth composer dock */}
      <div className="sticky bottom-0 bg-gradient-to-t from-canvas via-canvas to-canvas/0 pt-4">
        <div className="mb-2.5 flex flex-wrap justify-center gap-1.5" aria-label="Example local commands">
          {QUICK_COMMANDS.map((cmd) => (
            <button
              key={cmd}
              type="button"
              disabled={busyAction}
              onClick={() => setDraft(cmd)}
              className="rounded-full bg-surface/80 px-3 py-1 text-xs text-ink-secondary transition-colors hover:bg-raised hover:text-ink disabled:opacity-45"
            >
              {cmd}
            </button>
          ))}
        </div>

        <form
          onSubmit={(e) => void handleSubmit(e)}
          className="flex items-center gap-2 rounded-3xl bg-elevated px-3 py-2 shadow-[0_4px_24px_rgba(0,0,0,0.065)] ring-1 ring-black/[0.08] focus-within:ring-2 focus-within:ring-accent/40"
        >
          <label htmlFor="chat-input" className="sr-only">
            Type a command or message
          </label>
          <input
            id="chat-input"
            type="text"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            disabled={isEmergencyStopped}
            placeholder={
              isEmergencyStopped
                ? 'Emergency stop active — resume to send requests'
                : 'Message JARVIS or type a local command…'
            }
            className="min-w-0 flex-1 bg-transparent px-2.5 py-1.5 text-[15px] text-ink placeholder:text-ink-muted focus:outline-none disabled:opacity-50"
          />

          <button
            type="button"
            onClick={() => setActiveView('voice')}
            aria-label="Push-to-talk"
            title="Open voice interaction"
            className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-ink-secondary transition-colors hover:bg-surface hover:text-ink"
          >
            <Mic className="h-4 w-4" aria-hidden="true" />
          </button>

          {isStreaming ? (
            <button
              type="button"
              onClick={abortStream}
              className="inline-flex h-9 items-center gap-1.5 rounded-full bg-danger px-4 text-xs font-medium text-white hover:opacity-90"
            >
              <Square className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Stop</span>
            </button>
          ) : (
            <button
              type="submit"
              disabled={!draft.trim() || busyAction || isEmergencyStopped}
              aria-label="Send"
              className="inline-flex h-9 items-center gap-1.5 rounded-full bg-ink px-4 text-xs font-medium text-canvas transition-opacity hover:opacity-85 disabled:cursor-not-allowed disabled:bg-raised disabled:text-ink-muted"
            >
              <Send className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Send</span>
            </button>
          )}
        </form>
      </div>
    </div>
  );
}
