import { Pencil, Plus, Trash2 } from 'lucide-react';
import { useState, type FormEvent } from 'react';
import { useJarvis } from '../../context/JarvisContext';
import type { MemoryKind, MemorySensitivity } from '../../types/jarvis';
import { formatDateTime, isExpired } from '../../utils/format';
import { LoadingSkeleton, StatePanel } from '../layout/EmptyState';
import { StatusBadge } from '../layout/StatusBadge';
import { PillNav } from '../ui/PillNav';

export function MemoryView() {
  const { snapshot, loading, createMemory, updateMemory, deleteMemory, busyAction } = useJarvis();
  const [kind, setKind] = useState<MemoryKind>('note');
  const [content, setContent] = useState('');
  const [sensitivity, setSensitivity] = useState<MemorySensitivity>('internal');
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editingText, setEditingText] = useState('');
  const [filterKind, setFilterKind] = useState<'all' | MemoryKind>('all');

  if (loading && !snapshot) return <LoadingSkeleton label="Loading memories" />;

  const memories = (snapshot?.memories ?? []).filter((m) => filterKind === 'all' || m.kind === filterKind);

  const handleAdd = async (e: FormEvent) => {
    e.preventDefault();
    if (!content.trim() || busyAction) return;
    await createMemory({ kind, content: content.trim(), sensitivity });
    setContent('');
  };

  const handleSaveEdit = async (id: string) => {
    if (!editingText.trim()) return;
    await updateMemory(id, { content: editingText.trim() });
    setEditingId(null);
    setEditingText('');
  };

  return (
    <div className="space-y-7 py-2">
      <div>
        <h2 className="text-2xl font-semibold tracking-tight text-ink">Personal memory management</h2>
        <p className="mt-1 max-w-[68ch] text-sm text-ink-secondary">
          Owner-controlled notes, preferences, and context. External content is tagged untrusted and never grants tool permissions.
        </p>
      </div>

      <form onSubmit={(e) => void handleAdd(e)} className="space-y-3 rounded-2xl bg-surface/65 p-5">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <div className="sm:col-span-2">
            <label htmlFor="mem-content" className="block text-xs font-medium text-ink-secondary">
              Explicit note or preference
            </label>
            <input
              id="mem-content"
              type="text"
              value={content}
              onChange={(e) => setContent(e.target.value)}
              placeholder="e.g., Default terminal is zsh; prefer compact diffs"
              className="mt-1 w-full rounded-xl bg-elevated px-3.5 py-2 text-sm text-ink placeholder:text-ink-muted focus:outline-none focus:ring-2 focus:ring-accent/40"
            />
          </div>
          <div className="grid grid-cols-2 gap-2">
            <div>
              <label htmlFor="mem-kind" className="block text-xs font-medium text-ink-secondary">
                Kind
              </label>
              <select
                id="mem-kind"
                value={kind}
                onChange={(e) => setKind(e.target.value as MemoryKind)}
                className="mt-1 w-full rounded-xl bg-elevated px-2.5 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-accent/40"
              >
                <option value="note">Note</option>
                <option value="preference">Preference</option>
                <option value="context">Context</option>
                <option value="instruction">Instruction</option>
              </select>
            </div>
            <div>
              <label htmlFor="mem-sens" className="block text-xs font-medium text-ink-secondary">
                Sensitivity
              </label>
              <select
                id="mem-sens"
                value={sensitivity}
                onChange={(e) => setSensitivity(e.target.value as MemorySensitivity)}
                className="mt-1 w-full rounded-xl bg-elevated px-2.5 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-accent/40"
              >
                <option value="public">Public</option>
                <option value="internal">Internal</option>
                <option value="sensitive">Sensitive</option>
              </select>
            </div>
          </div>
        </div>
        <div className="flex justify-end">
          <button
            type="submit"
            disabled={!content.trim() || busyAction}
            className="inline-flex items-center gap-1.5 rounded-full bg-ink px-4 py-2 text-xs font-medium text-canvas hover:opacity-85 disabled:cursor-not-allowed disabled:bg-raised disabled:text-ink-muted"
          >
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
            Save memory
          </button>
        </div>
      </form>

      <PillNav
        ariaLabel="Filter memories by kind"
        activeId={filterKind}
        onSelect={setFilterKind}
        items={(['all', 'note', 'preference', 'context', 'instruction'] as const).map((k) => ({
          id: k,
          label: k.charAt(0).toUpperCase() + k.slice(1),
        }))}
      />

      {memories.length === 0 ? (
        <StatePanel
          variant="empty"
          title="No memories stored"
          description="Save an explicit note or preference above. Nothing is learned silently from external sources."
        />
      ) : (
        <ul className="divide-y divide-line">
          {memories.map((mem) => {
            const expired = isExpired(mem.expires_at);
            const isEditing = editingId === mem.id;
            return (
              <li key={mem.id} className="py-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                    <span className="text-xs font-medium capitalize text-ink-secondary">{mem.kind}</span>
                    <StatusBadge
                      tone={mem.trust === 'high' ? 'ok' : mem.trust === 'medium' ? 'warn' : 'danger'}
                      icon={mem.trust === 'low' ? 'warn' : undefined}
                      label={`Trust: ${mem.trust}`}
                    />
                    <span className={`text-xs capitalize ${mem.sensitivity === 'sensitive' ? 'font-medium text-warn' : 'text-ink-muted'}`}>
                      {mem.sensitivity}
                    </span>
                    <span className="text-[11px] text-ink-muted">Provenance: {mem.provenance}</span>
                    {expired ? <StatusBadge tone="danger" label="Expired" /> : null}
                  </div>
                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      onClick={() => {
                        setEditingId(mem.id);
                        setEditingText(mem.content);
                      }}
                      aria-label={`Edit memory ${mem.id}`}
                      className="rounded-full p-1.5 text-ink-muted hover:bg-surface hover:text-ink"
                    >
                      <Pencil className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                    <button
                      type="button"
                      disabled={busyAction}
                      onClick={() => void deleteMemory(mem.id)}
                      aria-label={`Delete memory ${mem.id}`}
                      className="rounded-full p-1.5 text-ink-muted hover:bg-danger-soft hover:text-danger disabled:opacity-50"
                    >
                      <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                  </div>
                </div>

                {isEditing ? (
                  <div className="mt-3 space-y-2">
                    <label htmlFor={`edit-${mem.id}`} className="sr-only">
                      Edit memory content
                    </label>
                    <input
                      id={`edit-${mem.id}`}
                      type="text"
                      value={editingText}
                      onChange={(e) => setEditingText(e.target.value)}
                      className="w-full rounded-xl bg-surface px-3.5 py-2 text-sm text-ink focus:bg-elevated focus:outline-none focus:ring-2 focus:ring-accent/40"
                    />
                    <div className="flex justify-end gap-2">
                      <button
                        type="button"
                        onClick={() => setEditingId(null)}
                        className="rounded-full px-3.5 py-1.5 text-xs text-ink-secondary hover:bg-surface"
                      >
                        Cancel
                      </button>
                      <button
                        type="button"
                        disabled={busyAction || !editingText.trim()}
                        onClick={() => void handleSaveEdit(mem.id)}
                        className="rounded-full bg-ink px-4 py-1.5 text-xs font-medium text-canvas hover:opacity-85"
                      >
                        Save changes
                      </button>
                    </div>
                  </div>
                ) : (
                  <p className="mt-2 max-w-[70ch] text-sm leading-relaxed text-ink">{mem.content}</p>
                )}

                <p className="mt-1.5 font-mono text-[11px] tabular-nums text-ink-muted">
                  Updated {formatDateTime(mem.updated_at)}
                  {mem.expires_at ? ` · Expires ${formatDateTime(mem.expires_at)}` : ' · Manual retention'}
                </p>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
