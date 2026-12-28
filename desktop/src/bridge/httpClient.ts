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
  PreflightReport,
  StreamEvent,
  TaskRecord,
  TrayStateSnapshot,
  UpdateMemoryInput,
  VoiceReviewRequest,
  VoiceReviewResult,
  VoiceSpeakRequest,
  VoiceSpeakResult,
  VoiceStartRequest,
  VoiceStartResult,
  VoiceStatusContract,
  VoiceStopResult,
} from '../types/jarvis';

export class BridgeRequestError extends Error {
  readonly status: number;
  readonly errorCode?: string;

  constructor(message: string, status: number, errorCode?: string) {
    super(message);
    this.name = 'BridgeRequestError';
    this.status = status;
    this.errorCode = errorCode;
  }
}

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

  private async request<T>(
    method: string,
    path: string,
    body?: unknown,
    skipAuth = false,
    timeoutOverrideMs?: number,
  ): Promise<T> {
    const controller = new AbortController();
    const effectiveTimeout = timeoutOverrideMs ?? this.timeoutMs;
    const timer = window.setTimeout(() => controller.abort(), effectiveTimeout);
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
        const message =
          typeof json?.error_message === 'string' && json.error_message
            ? json.error_message
            : typeof json?.error === 'string' && json.error
              ? json.error
              : `Bridge returned HTTP ${res.status}`;
        const errorCode = typeof json?.error_code === 'string' ? json.error_code : undefined;
        throw new BridgeRequestError(message, res.status, errorCode);
      }
      return json as T;
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') {
        throw new Error(`Local bridge timed out after ${effectiveTimeout}ms.`);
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

  getPreflight(): Promise<PreflightReport> {
    return this.request<PreflightReport>('GET', '/v1/preflight');
  }

  getVoiceStatus(): Promise<VoiceStatusContract> {
    return this.request<VoiceStatusContract>('GET', '/v1/voice/status');
  }

  startVoiceCapture(input: VoiceStartRequest = {}): Promise<VoiceStartResult> {
    return this.request<VoiceStartResult>('POST', '/v1/voice/start', input);
  }

  stopVoiceCapture(timeoutSec = 15): Promise<VoiceStopResult> {
    const waitMs = Math.max(this.timeoutMs, Math.round(timeoutSec * 1000) + 5000);
    return this.request<VoiceStopResult>('POST', '/v1/voice/stop', { timeout_sec: timeoutSec }, false, waitMs);
  }

  reviewVoiceTranscript(input: VoiceReviewRequest): Promise<VoiceReviewResult> {
    return this.request<VoiceReviewResult>('POST', '/v1/voice/review', input);
  }

  speakVoice(input: VoiceSpeakRequest): Promise<VoiceSpeakResult> {
    return this.request<VoiceSpeakResult>('POST', '/v1/voice/speak', input);
  }

  stopVoiceSpeaking(reason = 'tts_interrupted'): Promise<VoiceStatusContract> {
    return this.request<VoiceStatusContract>('POST', '/v1/voice/speak/stop', { reason });
  }

  cancelVoiceSession(reason = 'user_cancelled', clearReview = true): Promise<VoiceStatusContract> {
    return this.request<VoiceStatusContract>('POST', '/v1/voice/cancel', { reason, clear_review: clearReview });
  }

  getTrayState(): Promise<TrayStateSnapshot> {
    return this.request<TrayStateSnapshot>('GET', '/v1/tray/state');
  }

  sendChat(text: string, source: InputSource): Promise<ChatDispatchResult> {
    return this.request<ChatDispatchResult>('POST', '/v1/chat', { text, source });
  }

  async streamChat(
    text: string,
    source: InputSource,
    onEvent: (event: StreamEvent) => void,
    signal?: AbortSignal,
  ): Promise<ChatDispatchResult> {
    const headers: Record<string, string> = {
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
    };
    if (this.token) headers['X-Jarvis-Token'] = this.token;

    const res = await fetch(`${this.baseUrl}/v1/chat/stream`, {
      method: 'POST',
      headers,
      body: JSON.stringify({ text, source }),
      signal,
    });
    if (!res.ok) {
      if (res.status === 404) {
        return this.sendChat(text, source);
      }
      const json = await res.json().catch(() => ({}));
      const message = typeof json?.error === 'string' ? json.error : `Bridge returned HTTP ${res.status}`;
      throw new Error(message);
    }
    if (!res.body) {
      return this.sendChat(text, source);
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    let finalResult: ChatDispatchResult | null = null;

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const blocks = buffer.split('\n\n');
      buffer = blocks.pop() ?? '';
      for (const block of blocks) {
        const lines = block.split('\n');
        let evName = '';
        let dataRaw = '';
        for (const line of lines) {
          if (line.startsWith('event:')) evName = line.slice(6).trim();
          if (line.startsWith('data:')) dataRaw += line.slice(5).trim();
        }
        if (!evName || !dataRaw) continue;
        try {
          const parsed = JSON.parse(dataRaw);
          if (evName === 'task.received') onEvent({ event: 'task.received', data: parsed });
          else if (evName === 'task.routed') onEvent({ event: 'task.routed', data: parsed });
          else if (evName === 'message.delta') onEvent({ event: 'message.delta', data: parsed });
          else if (evName === 'done') {
            finalResult = parsed as ChatDispatchResult;
            onEvent({ event: 'done', data: finalResult });
          }
        } catch {
          // Ignore malformed SSE frames safely
        }
      }
    }
    if (!finalResult) {
      return this.sendChat(text, source);
    }
    return finalResult;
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
