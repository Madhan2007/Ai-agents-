import { Mic, Send, Square, Terminal } from 'lucide-react';
import { useEffect, useRef, useState, type FormEvent } from 'react';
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
    refresh,
  } = useJarvis();
  const [draft, setDraft] = useState('');
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [snapshot?.messages.length]);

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
            className="rounded-[var(--radius-control)] bg-accent px-4 py-2 text-sm font-semibold text-canvas"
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
        title="Failed to load conversation"
        description={error}
        action={
          <button
            type="button"
            onClick={() => void refresh()}
            className="rounded-[var(--radius-control)] bg-accent px-4 py-2 text-sm font-semibold text-canvas"
          >
            Retry
          </button>
        }
      />
    );
  }

  const messages = snapshot?.messages ?? [];

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-lg font-semibold text-ink">Conversation</h2>
          <p className="text-xs text-ink-secondary">
            Deterministic local commands execute first with zero external calls. Model outputs are treated as untrusted data.
          </p>
        </div>
        <button
          type="button"
          onClick={() => setActiveView('voice')}
          className="inline-flex items-center gap-1.5 rounded-[var(--radius-control)] border border-line-strong bg-raised px-3 py-1.5 text-xs font-medium text-ink hover:border-accent/50 hover:text-accent"
        >
          <Mic className="h-3.5 w-3.5" aria-hidden="true" />
          Push-to-talk
        </button>
      </div>

      {/* Transcript thread */}
      <div
        role="log"
        aria-live="polite"
        aria-label="Conversation transcript"
        className="flex-1 space-y-3 overflow-y-auto rounded-[var(--radius-panel)] border border-line bg-surface p-4"
      >
        {messages.length === 0 ? (
          <div className="flex h-full min-h-[220px] flex-col items-center justify-center text-center">
            <Terminal className="mb-3 h-8 w-8 text-ink-muted" aria-hidden="true" />
            <p className="text-sm font-medium text-ink">No messages yet</p>
            <p className="mt-1 text-xs text-ink-secondary">Try a deterministic local command like &ldquo;status&rdquo; or &ldquo;time&rdquo;.</p>
          </div>
        ) : (
          messages.map((msg) => {
            const isUser = msg.role === 'user';
            const badge = taskStatusBadge(msg.status);
            return (
              <article
                key={msg.id}
                className={`w-fit max-w-[85%] sm:max-w-[72ch] rounded-[var(--radius-panel)] border px-4 py-3 ${
                  isUser ? 'ml-auto border-accent/30 bg-accent-soft/70' : 'mr-auto border-line bg-raised'
                }`}
              >
                <div className="mb-1.5 flex flex-wrap items-center gap-2 text-[11px] text-ink-muted">
                  <span className="font-semibold text-ink-secondary">
                    {isUser ? (msg.source === 'voice' ? 'You (voice transcript)' : 'You') : 'JARVIS'}
                  </span>
                  <span className="font-mono tabular-nums">{formatTime(msg.timestamp)}</span>
                  {!isUser ? (
                    <>
                      <StatusBadge tone={routeTone(msg.route)} label={msg.route} />
                      <StatusBadge tone={badge.tone} icon={badge.icon} label={msg.status} />
                    </>
                  ) : null}
                  {msg.task_id ? (
                    <span className="font-mono text-[10px] text-ink-muted">#{shortId(msg.task_id, 14)}</span>
                  ) : null}
                  {typeof msg.elapsed_ms === 'number' ? (
                    <span className="font-mono tabular-nums">{msg.elapsed_ms} ms</span>
                  ) : null}
                </div>
                <p className="whitespace-pre-wrap text-sm leading-relaxed text-ink">{msg.content}</p>
              </article>
            );
          })
        )}
        {streamingDraft !== null ? (
          <article
            aria-label="Streaming response"
            className="mr-auto max-w-[72ch] rounded-[var(--radius-panel)] border border-accent/40 bg-raised px-4 py-3"
          >
            <div className="mb-1.5 flex items-center gap-2 text-[11px] text-ink-muted">
              <span className="font-semibold text-accent">JARVIS</span>
              <StatusBadge tone="accent" icon="loading" label="Streaming" />
            </div>
            <p className="whitespace-pre-wrap text-sm leading-relaxed text-ink">
              {streamingDraft || 'Routing request…'}
              <span className="ml-0.5 inline-block h-3.5 w-1.5 animate-pulse bg-accent align-middle" aria-hidden="true" />
            </p>
          </article>
        ) : null}
        <div ref={endRef} />
      </div>

      {/* Quick deterministic chips */}
      <div className="mt-3 flex flex-wrap gap-1.5" aria-label="Example local commands">
        {QUICK_COMMANDS.map((cmd) => (
          <button
            key={cmd}
            type="button"
            disabled={busyAction}
            onClick={() => setDraft(cmd)}
            className="rounded-full border border-line bg-surface px-3 py-1 text-xs text-ink-secondary hover:border-line-strong hover:text-ink"
          >
            {cmd}
          </button>
        ))}
      </div>

      {/* Text-only composer (explicitly no image/camera/file upload buttons) */}
      <form onSubmit={(e) => void handleSubmit(e)} className="mt-3 flex gap-2">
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
              : 'Type a command (e.g., status, time, remember <note>)…'
          }
          className="min-w-0 flex-1 rounded-[var(--radius-control)] border border-line-strong bg-surface px-3.5 py-2.5 text-sm text-ink placeholder:text-ink-muted focus:border-accent disabled:opacity-50"
        />
        {isStreaming ? (
          <button
            type="button"
            onClick={abortStream}
            className="inline-flex items-center gap-1.5 rounded-[var(--radius-control)] border border-danger/50 bg-danger-soft px-4 py-2.5 text-sm font-semibold text-danger hover:bg-danger hover:text-white"
          >
            <Square className="h-4 w-4" aria-hidden="true" />
            <span>Stop</span>
          </button>
        ) : (
          <button
            type="submit"
            disabled={!draft.trim() || busyAction || isEmergencyStopped}
            className="inline-flex items-center gap-1.5 rounded-[var(--radius-control)] border border-transparent bg-accent px-4 py-2.5 text-sm font-semibold text-canvas hover:bg-accent-hover disabled:cursor-not-allowed disabled:border-line-strong disabled:bg-raised disabled:text-ink-muted"
          >
            <Send className="h-4 w-4" aria-hidden="true" />
            <span>Send</span>
          </button>
        )}
      </form>
    </div>
  );
}
