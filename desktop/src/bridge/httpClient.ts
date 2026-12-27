import type {
  AppSettings,
  ApprovalGrant,
  BridgeHealth,
  ChatDispatchResult,
  CreateMemoryInput,
  EmergencyStopResult,
  InputSource,
  JarvisBridgeClient,
  JarvisSnapshot,
  MemoryRecord,
  TaskRecord,
  UpdateMemoryInput,
} from '../types/jarvis';

const LOOPBACK_URL_RE = /^http:\/\/(127\.0\.0\.1|localhost)(:\d{2,5})?$/;

export function isAllowedLoopbackUrl(url: string): boolean {
  try {
    const clean = url.trim().replace(/\/+$/, '');
    return LOOPBACK_URL_RE.test(clean);
  } catch {
    return false;
  }
}

export class HttpBridgeClient implements JarvisBridgeClient {
  readonly mode = 'live' as const;
  private readonly baseUrl: string;
  private readonly token: string;
  private readonly timeoutMs: number;

  constructor(baseUrl: string, token: string, timeoutMs = 8000) {
    const clean = baseUrl.trim().replace(/\/+$/, '');
    if (!isAllowedLoopbackUrl(clean)) {
      throw new Error(`Refusing non-loopback bridge URL: ${baseUrl}. Only http://127.0.0.1 or http://localhost is permitted.`);
    }
    this.baseUrl = clean;
    this.token = token;
    this.timeoutMs = timeoutMs;
  }

  private async request<T>(method: string, path: string, body?: unknown, skipAuth = false): Promise<T> {
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), this.timeoutMs);
    try {
      const headers: Record<string, string> = { 'Content-Type': 'application/json' };
      if (!skipAuth && this.token) {
        headers['X-Jarvis-Token'] = this.token;
      }
      const res = await fetch(`${this.baseUrl}${path}`, {
        method,
        headers,
        body: body !== undefined ? JSON.stringify(body) : undefined,
        signal: controller.signal,
      });
      const json = await res.json().catch(() => ({}));
      if (!res.ok) {
        const message = typeof json?.error === 'string' ? json.error : `Bridge returned HTTP ${res.status}`;
        throw new Error(message);
      }
      return json as T;
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') {
        throw new Error(`Local bridge timed out after ${this.timeoutMs}ms.`);
      }
      throw err;
    } finally {
      window.clearTimeout(timer);
    }
  }

  getHealth(): Promise<BridgeHealth> {
    return this.request<BridgeHealth>('GET', '/v1/health', undefined, true);
  }

  getSnapshot(): Promise<JarvisSnapshot> {
    return this.request<JarvisSnapshot>('GET', '/v1/snapshot');
  }

  sendChat(text: string, source: InputSource): Promise<ChatDispatchResult> {
    return this.request<ChatDispatchResult>('POST', '/v1/chat', { text, source });
  }

  async createMemory(input: CreateMemoryInput): Promise<MemoryRecord> {
    const res = await this.request<{ memory: MemoryRecord }>('POST', '/v1/memories', input);
    return res.memory;
  }

  async updateMemory(id: string, input: UpdateMemoryInput): Promise<MemoryRecord> {
    const res = await this.request<{ memory: MemoryRecord }>('PATCH', `/v1/memories/${encodeURIComponent(id)}`, input);
    return res.memory;
  }

  async deleteMemory(id: string): Promise<void> {
    await this.request('DELETE', `/v1/memories/${encodeURIComponent(id)}`);
  }

  async decideApproval(grantId: string, decision: 'approve' | 'deny'): Promise<ApprovalGrant> {
    const res = await this.request<{ approval: ApprovalGrant }>(
      'POST',
      `/v1/approvals/${encodeURIComponent(grantId)}/decide`,
      { decision },
    );
    return res.approval;
  }

  async cancelTask(taskId: string): Promise<TaskRecord> {
    return this.request<TaskRecord>('POST', `/v1/tasks/${encodeURIComponent(taskId)}/cancel`, {});
  }

  async updateSettings(patch: Partial<AppSettings>): Promise<AppSettings> {
    const res = await this.request<{ settings: AppSettings }>('PATCH', '/v1/settings', patch);
    return res.settings;
  }

  emergencyStop(reason: string): Promise<EmergencyStopResult> {
    return this.request<EmergencyStopResult>('POST', '/v1/emergency-stop', { reason });
  }

  async resumeSystem(): Promise<void> {
    await this.request('POST', '/v1/resume', {});
  }
}

export function isTauriEnvironment(): boolean {
  return typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window;
}
