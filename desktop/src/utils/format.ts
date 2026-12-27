export function formatTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString([], {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

export function shortId(id: string, len = 10): string {
  if (id.length <= len) return id;
  return id.slice(0, len);
}

export function formatNumber(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return 'Unknown';
  return value.toLocaleString();
}

export function isExpired(iso: string | null | undefined): boolean {
  if (!iso) return false;
  const t = new Date(iso).getTime();
  return Number.isFinite(t) && Date.now() > t;
}

export function redactPreview(value: string): string {
  return value
    .replace(/(sk-|gsk_|AIza)[A-Za-z0-9_-]{8,}/g, '[REDACTED_KEY]')
    .replace(/(bearer\s+)[A-Za-z0-9._-]{12,}/gi, '$1[REDACTED]');
}

export function safePercent(used: number, limit: number | null): number | null {
  if (limit === null || limit <= 0 || !Number.isFinite(used) || !Number.isFinite(limit)) {
    return null;
  }
  return Math.min(100, Math.max(0, Math.round((used / limit) * 100)));
}
