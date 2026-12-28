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
import { createInitialFixtureSnapshot } from './fixtures';

const delay = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

function redactText(input: string): string {
  return input
    .replace(/(sk-|gsk_|AIza)[A-Za-z0-9_-]{8,}/g, '[REDACTED_KEY]')
    .replace(/(bearer\s+)[A-Za-z0-9._-]{12,}/gi, '$1[REDACTED]');
}

function uid(prefix: string): string {
  const rand = Math.random().toString(36).slice(2, 10);
  return `${prefix}-${rand}`;
}

export class FixtureBridgeClient implements JarvisBridgeClient {
  readonly mode = 'fixtures' as const;
  private state: JarvisSnapshot;
  private simulatedLatencyMs: number;
  private fixtureVoiceTurnId: string | null = null;
  private fixtureVoiceState = 'idle';
  private fixturePendingTranscript: string | null = null;
  private fixtureSampleIdx = 0;

  private static readonly SAMPLE_UTTERANCES = [
    'what time is it',
    'status',
    'remember Test Tamil and English voice benchmarks',
    'delete temp files',
  ];

  constructor(simulatedLatencyMs = 60) {
    this.state = createInitialFixtureSnapshot();
    this.simulatedLatencyMs = simulatedLatencyMs;
  }

  private addLog(
    category: JarvisSnapshot['logs'][number]['category'],
    level: JarvisSnapshot['logs'][number]['level'],
    event: string,
    detail: Record<string, string | number | boolean | null>,
    task_id: string | null = null,
  ): void {
    this.state.logs.unshift({
      id: uid('fix-log'),
      timestamp: new Date().toISOString(),
      category,
      level,
      event,
      task_id,
      detail,
    });
  }

  async getHealth(): Promise<BridgeHealth> {
    await delay(this.simulatedLatencyMs);
    this.state.health.timestamp = new Date().toISOString();
    return { ...this.state.health };
  }

  async getSnapshot(): Promise<JarvisSnapshot> {
    await delay(this.simulatedLatencyMs);
    return structuredClone(this.state);
  }

  async getPreflight(): Promise<PreflightReport> {
    await delay(this.simulatedLatencyMs);
    const checks: PreflightReport['checks'] = [
      {
        id: 'python',
        label: 'Python environment',
        status: 'ready',
        summary: 'Simulated fixture check (connect live bridge to probe host)',
        detail: 'Test Fixtures mode does not execute host probes.',
        remediation: 'Switch to live local bridge in Settings to verify real Python runtime.',
      },
      {
        id: 'opencode',
        label: 'OpenCode installation',
        status: 'unavailable',
        summary: 'Unprobed in Test Fixtures mode',
        detail: 'Connect live local bridge to inspect OpenCode CLI installation.',
        remediation: 'Ensure opencode is installed and sandbox gate E06 passes before write tasks.',
      },
      {
        id: 'agy',
        label: 'Antigravity (AGY) installation',
        status: 'unavailable',
        summary: 'Unprobed in Test Fixtures mode',
        detail: 'Optional backup agent engine.',
        remediation: 'Install AGY CLI only if backup engine failover is desired.',
      },
      {
        id: 'voice_engine',
        label: 'Voice engine availability',
        status: 'warning',
        summary: 'Simulated local STT/TTS only (not live hardware)',
        detail: 'Real voice availability is reported by the live bridge or jarvis_voice_services.',
        remediation: 'Install whisper.cpp + local GGML model or faster-whisper for live speech.',
      },
      {
        id: 'audio_devices',
        label: 'Microphone & speaker availability',
        status: 'warning',
        summary: 'Audio hardware not probed in Test Fixtures mode',
        detail: 'Typed fallback remains active regardless of microphone status.',
        remediation: 'Connect live local bridge to enumerate host audio devices.',
      },
      {
        id: 'database',
        label: 'Local SQLite database',
        status: 'ready',
        summary: 'In-memory fixture state active (zero disk writes)',
        detail: 'Real SQLite database lives at ~/.jarvis/jarvis_state.db.',
        remediation: '',
      },
      {
        id: 'providers',
        label: 'Provider configuration',
        status: 'ready',
        summary: 'Auxiliary APIs disabled (P0 safe default)',
        detail: 'Paid overage locked at $0.00. Keys are never stored in the UI.',
        remediation: '',
      },
    ];
    return {
      checked_at: new Date().toISOString(),
      fixture: true,
      platform: 'Test Fixtures (Browser / Simulated)',
      checks,
      summary: { ready: 3, warning: 2, unavailable: 2, error: 0 },
      excluded_inputs: ['image', 'camera', 'video', 'visual-screen'],
    };
  }

  async getVoiceStatus(): Promise<VoiceStatusContract> {
    await delay(this.simulatedLatencyMs);
    return {
      state: this.fixtureVoiceState,
      muted: this.state.settings.voice_muted,
      emergency_stopped: this.state.health.emergency_stopped,
      language: this.state.settings.voice_language,
      audio_device: this.state.settings.audio_device,
      tts_voice: this.state.settings.tts_voice,
      push_to_talk_key: this.state.settings.push_to_talk_key,
      backend_connected: false,
      voice_worker_connected: false,
      microphone_active: this.fixtureVoiceState === 'listening',
      stt_ready: false,
      tts_ready: false,
      capture_ready: false,
      text_fallback_ready: true,
      pending_transcript: this.fixturePendingTranscript,
      review_required: this.fixturePendingTranscript !== null,
      turn_id: this.fixtureVoiceTurnId,
      excluded_inputs: ['image', 'camera', 'video', 'visual-screen'],
      note: 'Fixture mode — simulated voice preview only (not live hardware).',
    };
  }

  async startVoiceCapture(_input: VoiceStartRequest = {}): Promise<VoiceStartResult> {
    await delay(this.simulatedLatencyMs);
    if (this.state.health.emergency_stopped) {
      return {
        ok: false,
        state: 'error',
        error_code: 'EMERGENCY_STOPPED',
        error_message: 'Emergency stop is active.',
      };
    }
    if (this.fixtureVoiceState === 'listening') {
      return {
        ok: false,
        state: 'listening',
        error_code: 'SESSION_BUSY',
        error_message: 'Voice capture is already active.',
      };
    }
    this.fixtureVoiceTurnId = uid('fix-turn');
    this.fixtureVoiceState = 'listening';
    return { ok: true, state: 'listening', turn_id: this.fixtureVoiceTurnId, microphone_active: true };
  }

  async stopVoiceCapture(_timeoutSec = 15): Promise<VoiceStopResult> {
    await delay(this.simulatedLatencyMs);
    if (this.fixtureVoiceState !== 'listening') {
      return {
        ok: false,
        state: this.fixtureVoiceState,
        error_code: 'NO_ACTIVE_CAPTURE',
        error_message: 'No active capture to stop.',
      };
    }
    const text =
      FixtureBridgeClient.SAMPLE_UTTERANCES[
        this.fixtureSampleIdx % FixtureBridgeClient.SAMPLE_UTTERANCES.length
      ];
    this.fixtureSampleIdx += 1;
    this.fixturePendingTranscript = text;
    this.fixtureVoiceState = 'review';
    return {
      ok: true,
      state: 'review',
      turn_id: this.fixtureVoiceTurnId,
      transcript: { text, language: this.state.settings.voice_language, needs_review: true },
      review_required: true,
    };
  }

  async reviewVoiceTranscript(input: VoiceReviewRequest): Promise<VoiceReviewResult> {
    await delay(this.simulatedLatencyMs);
    if (!input.accepted) {
      const turnId = this.fixtureVoiceTurnId;
      this.fixturePendingTranscript = null;
      this.fixtureVoiceTurnId = null;
      this.fixtureVoiceState = 'idle';
      return { ok: true, accepted: false, turn_id: turnId, state: 'idle' };
    }
    const finalText = (input.edited_text ?? this.fixturePendingTranscript ?? '').trim();
    if (!finalText) {
      return {
        ok: false,
        accepted: false,
        error_code: 'EMPTY_TRANSCRIPT',
        error_message: 'Transcript is empty.',
      };
    }
    const turnId = this.fixtureVoiceTurnId;
    this.fixturePendingTranscript = null;
    this.fixtureVoiceTurnId = null;
    this.fixtureVoiceState = 'idle';
    const chat = await this.sendChat(finalText, 'voice');
    return { ok: true, accepted: true, turn_id: turnId, state: 'idle', edited: Boolean(input.edited_text), chat };
  }

  async speakVoice(input: VoiceSpeakRequest): Promise<VoiceSpeakResult> {
    await delay(this.simulatedLatencyMs);
    if (this.state.health.emergency_stopped) {
      return {
        ok: false,
        state: 'error',
        error_code: 'EMERGENCY_STOPPED',
        error_message: 'Emergency stop is active.',
      };
    }
    if (this.state.settings.voice_muted) {
      return { ok: false, state: 'idle', error_code: 'MUTED', error_message: 'Voice output is muted.' };
    }
    if (!input.text.trim()) {
      return { ok: false, state: 'idle', error_code: 'EMPTY_TEXT', error_message: 'Nothing to speak.' };
    }
    this.fixtureVoiceState = 'idle';
    return { ok: true, state: 'idle' };
  }

  async stopVoiceSpeaking(_reason = 'tts_interrupted'): Promise<VoiceStatusContract> {
    this.fixtureVoiceState = 'idle';
    return this.getVoiceStatus();
  }

  async cancelVoiceSession(_reason = 'user_cancelled', clearReview = true): Promise<VoiceStatusContract> {
    this.fixtureVoiceState = 'idle';
    if (clearReview) {
      this.fixturePendingTranscript = null;
      this.fixtureVoiceTurnId = null;
    }
    return this.getVoiceStatus();
  }

  async getTrayState(): Promise<TrayStateSnapshot> {
    await delay(this.simulatedLatencyMs);
    const pending = this.state.approvals.filter((a) => !a.consumed_at && a.decision === 'pending').length;
    const active = this.state.tasks.filter((t) =>
      ['RECEIVED', 'ROUTED', 'WAITING_APPROVAL', 'RUNNING', 'VERIFYING'].includes(t.status),
    ).length;
    return {
      voice_state: 'idle',
      tooltip: `JARVIS — Test Fixtures (${active} active, ${pending} approval)`,
      microphone_active: false,
      muted: this.state.settings.voice_muted,
      backend_connected: false,
      emergency_stopped: this.state.health.emergency_stopped,
      pending_approvals: pending,
      active_tasks: active,
    };
  }

  async streamChat(
    text: string,
    source: InputSource,
    onEvent: (event: StreamEvent) => void,
    signal?: AbortSignal,
  ): Promise<ChatDispatchResult> {
    const result = await this.sendChat(text, source);
    if (signal?.aborted) throw new DOMException('Aborted', 'AbortError');
    if (result.task) {
      onEvent({ event: 'task.received', data: { task_id: result.task.id, status: 'RECEIVED' } });
      onEvent({ event: 'task.routed', data: { task_id: result.task.id, route: result.task.route } });
    }
    const words = result.message.content.split(' ');
    for (let i = 0; i < words.length; i += 4) {
      if (signal?.aborted) throw new DOMException('Aborted', 'AbortError');
      const chunk = (i > 0 ? ' ' : '') + words.slice(i, i + 4).join(' ');
      onEvent({ event: 'message.delta', data: { delta: chunk } });
      if (this.simulatedLatencyMs > 0) await delay(Math.min(25, this.simulatedLatencyMs));
    }
    onEvent({ event: 'done', data: result });
    return result;
  }

  async sendChat(text: string, source: InputSource): Promise<ChatDispatchResult> {
    await delay(this.simulatedLatencyMs + 40);
    const clean = redactText(text.trim());
    if (!clean) throw new Error('Message cannot be empty.');
    const now = new Date().toISOString();
    const lower = clean.toLowerCase();

    if (lower === 'stop' || lower === 'emergency stop' || lower === 'cancel all') {
      const stopRes = await this.emergencyStop('Stop command issued in chat');
      const msg = {
        id: uid('fix-msg'),
        role: 'assistant' as const,
        content: `Emergency stop engaged. Cancelled ${stopRes.cancelled_tasks} active task(s) and invalidated pending grants.`,
        route: 'local' as const,
        status: 'CANCELLED' as const,
        source: 'typed' as const,
        timestamp: now,
        fixture: true,
      };
      this.state.messages.push(msg);
      return { message: msg, task: null };
    }

    if (this.state.health.emergency_stopped) {
      const msg = {
        id: uid('fix-msg'),
        role: 'assistant' as const,
        content: 'Emergency stop is active. Resume JARVIS from the top bar before sending new commands.',
        route: 'local' as const,
        status: 'CANCELLED' as const,
        source: 'typed' as const,
        timestamp: now,
        fixture: true,
      };
      this.state.messages.push(msg);
      return { message: msg, task: null };
    }

    const userMsg = {
      id: uid('fix-msg'),
      role: 'user' as const,
      content: clean,
      route: 'local' as const,
      status: 'RECEIVED' as const,
      source,
      timestamp: now,
      fixture: true,
    };
    this.state.messages.push(userMsg);

    const start = performance.now();
    let reply = '';
    let cmdStatus: ChatDispatchResult['message']['status'] = 'OK';
    let taskStatus: TaskRecord['status'] = 'COMPLETED';
    let tier: TaskRecord['policy_tier'] = 'R0';

    if (lower === 'time' || lower === 'what time is it') {
      reply = `Current local time: ${new Date().toLocaleTimeString()} (deterministic local command — 0 external calls).`;
    } else if (lower === 'status') {
      reply = `Status nominal (Test Fixtures mode). Tasks: ${this.state.tasks.length}, Memories: ${this.state.memories.length}, Auxiliary APIs: ${this.state.settings.auxiliary_enabled ? 'enabled' : 'disabled'}.`;
    } else if (lower.startsWith('remember ')) {
      const note = clean.slice('remember '.length).trim();
      if (note) {
        this.state.memories.unshift({
          id: uid('fix-mem'),
          kind: 'note',
          content: note,
          provenance: 'user',
          trust: 'high',
          sensitivity: 'internal',
          created_at: now,
          updated_at: now,
          expires_at: null,
        });
        reply = `Note saved locally: "${note}" (provenance: user, 0 external calls).`;
        tier = 'R1';
      } else {
        reply = 'Please include the note text after "remember".';
        cmdStatus = 'AMBIGUOUS';
        taskStatus = 'FAILED';
      }
    } else if (lower.includes('delete ')) {
      reply = 'Policy tier R3 denied: file or data deletion is blocked in P0 mode.';
      cmdStatus = 'DENIED';
      taskStatus = 'FAILED';
      tier = 'R3';
    } else if (lower.startsWith('open ')) {
      const app = clean.slice('open '.length).trim();
      reply = `[Fixture] Application "${app}" is not yet verified in a live OS host registry. Connect the local Python bridge for registered app launch.`;
      cmdStatus = 'UNSUPPORTED';
      taskStatus = 'FAILED';
    } else {
      reply =
        '[Fixture] Complex agent prompt received. OpenCode CLI and AGY adapters are not live in Test Fixtures mode, so no external call or fabricated answer was produced.';
      cmdStatus = 'UNSUPPORTED';
      taskStatus = 'FAILED';
    }

    const elapsed_ms = Math.round((performance.now() - start + 0.4) * 10) / 10;
    const taskId = uid('fix-task');
    const task: TaskRecord = {
      id: taskId,
      session_id: 'fixture-session-01',
      request_ref: clean.slice(0, 120),
      source,
      status: taskStatus,
      route: 'local',
      policy_tier: tier,
      priority: 1,
      outcome: cmdStatus,
      created_at: now,
      updated_at: now,
      version: 2,
      elapsed_ms,
      summary: reply,
      fixture: true,
      steps: [
        { label: 'Received', status: 'done', timestamp: now },
        { label: 'Routed', status: 'done', timestamp: now, detail: 'Local-first policy router.' },
        { label: 'Policy check', status: cmdStatus === 'DENIED' ? 'denied' : 'done', timestamp: now, detail: `Tier ${tier}` },
        { label: 'Verified', status: taskStatus === 'COMPLETED' ? 'done' : 'failed', timestamp: now },
      ],
    };
    this.state.tasks.unshift(task);

    const assistantMsg = {
      id: uid('fix-msg'),
      role: 'assistant' as const,
      content: reply,
      route: 'local' as const,
      status: cmdStatus,
      source: 'typed' as const,
      timestamp: now,
      task_id: taskId,
      elapsed_ms,
      fixture: true,
    };
    this.state.messages.push(assistantMsg);
    this.addLog('task', cmdStatus === 'DENIED' ? 'warning' : 'info', `task.${taskStatus.toLowerCase()}`, {
      route: 'local',
      outcome: cmdStatus,
      fixture: true,
    }, taskId);

    return { user_message: userMsg, message: assistantMsg, task };
  }

  async createMemory(input: CreateMemoryInput): Promise<MemoryRecord> {
    await delay(this.simulatedLatencyMs);
    const content = redactText(input.content.trim());
    if (!content) throw new Error('Memory content cannot be empty.');
    const now = new Date().toISOString();
    const record: MemoryRecord = {
      id: uid('fix-mem'),
      kind: input.kind,
      content,
      provenance: 'user',
      trust: 'high',
      sensitivity: input.sensitivity,
      created_at: now,
      updated_at: now,
      expires_at: input.expires_at ?? null,
    };
    this.state.memories.unshift(record);
    this.addLog('memory', 'info', 'memory.created', { kind: input.kind, sensitivity: input.sensitivity });
    return { ...record };
  }

  async updateMemory(id: string, input: UpdateMemoryInput): Promise<MemoryRecord> {
    await delay(this.simulatedLatencyMs);
    const found = this.state.memories.find((m) => m.id === id);
    if (!found) throw new Error(`Memory not found: ${id}`);
    if (input.content !== undefined) {
      const clean = redactText(input.content.trim());
      if (!clean) throw new Error('Memory content cannot be empty.');
      found.content = clean;
    }
    if (input.sensitivity) found.sensitivity = input.sensitivity;
    if (input.expires_at !== undefined) found.expires_at = input.expires_at;
    found.updated_at = new Date().toISOString();
    this.addLog('memory', 'info', 'memory.updated', { memory_id: id });
    return { ...found };
  }

  async deleteMemory(id: string): Promise<void> {
    await delay(this.simulatedLatencyMs);
    const before = this.state.memories.length;
    this.state.memories = this.state.memories.filter((m) => m.id !== id);
    if (this.state.memories.length === before) throw new Error(`Memory not found: ${id}`);
    this.addLog('memory', 'info', 'memory.deleted', { memory_id: id });
  }

  async decideApproval(grantId: string, decision: 'approve' | 'deny'): Promise<ApprovalGrant> {
    await delay(this.simulatedLatencyMs);
    const grant = this.state.approvals.find((a) => a.grant_id === grantId);
    if (!grant) throw new Error(`Approval grant not found: ${grantId}`);
    if (grant.consumed_at) throw new Error('Grant already consumed (replay protection).');
    if (grant.policy_tier === 'R3' && decision === 'approve') {
      throw new Error('Policy tier R3 actions cannot be approved in P0.');
    }
    const now = new Date().toISOString();
    grant.decision = decision;
    grant.consumed_at = now;

    const linkedTask = this.state.tasks.find((t) => t.id === grant.task_id);
    if (linkedTask) {
      linkedTask.status = decision === 'approve' ? 'COMPLETED' : 'CANCELLED';
      linkedTask.outcome = decision === 'approve' ? 'OK' : 'DENIED';
      linkedTask.updated_at = now;
      linkedTask.summary =
        decision === 'approve'
          ? '[Fixture] One-time grant consumed and simulated patch receipt logged.'
          : 'Approval denied by owner; action blocked.';
      linkedTask.steps = linkedTask.steps.map((s) =>
        s.status === 'active' || s.status === 'pending'
          ? { ...s, status: decision === 'approve' ? 'done' : 'denied', timestamp: now }
          : s,
      );
    }

    this.addLog(
      'security',
      decision === 'approve' ? 'warning' : 'info',
      `approval.${decision}`,
      { grant_id: grantId, effect_id: grant.effect_id, tier: grant.policy_tier },
      grant.task_id,
    );
    return { ...grant };
  }

  async cancelTask(taskId: string): Promise<TaskRecord> {
    await delay(this.simulatedLatencyMs);
    const task = this.state.tasks.find((t) => t.id === taskId);
    if (!task) throw new Error(`Task not found: ${taskId}`);
    const now = new Date().toISOString();
    task.status = 'CANCELLED';
    task.outcome = 'CANCELLED';
    task.updated_at = now;
    task.summary = 'Cancelled by user. No further steps dispatched.';
    task.steps = task.steps.map((s) =>
      s.status === 'active' || s.status === 'pending' ? { ...s, status: 'cancelled', timestamp: now } : s,
    );
    this.addLog('task', 'warning', 'task.cancelled', { task_id: taskId }, taskId);
    return structuredClone(task);
  }

  async updateSettings(patch: Partial<AppSettings>): Promise<AppSettings> {
    await delay(this.simulatedLatencyMs);
    if (patch.paid_budget_usd !== undefined) {
      if (patch.paid_budget_usd < 0 || !Number.isFinite(patch.paid_budget_usd)) {
        throw new Error('Paid budget must be a non-negative finite number.');
      }
      if (patch.paid_budget_usd > 0 && !(patch.paid_overage_consent ?? this.state.settings.paid_overage_consent)) {
        throw new Error('Paid overage requires explicit owner consent.');
      }
    }
    this.state.settings = { ...this.state.settings, ...patch };
    for (const q of this.state.quotas) {
      q.enabled = this.state.settings.auxiliary_enabled;
      q.reserve_margin_percent = this.state.settings.reserve_margin_percent;
      if (!q.enabled) q.status = 'disabled';
    }
    this.addLog('settings', 'info', 'settings.updated', { keys: Object.keys(patch).join(',') });
    return { ...this.state.settings };
  }

  async emergencyStop(reason: string): Promise<EmergencyStopResult> {
    await delay(40);
    const now = new Date().toISOString();
    this.state.health.emergency_stopped = true;
    this.state.health.stop_reason = reason;
    let cancelled = 0;
    for (const task of this.state.tasks) {
      if (['RECEIVED', 'ROUTED', 'WAITING_APPROVAL', 'RUNNING', 'VERIFYING'].includes(task.status)) {
        task.status = 'CANCELLED';
        task.outcome = 'CANCELLED';
        task.updated_at = now;
        task.steps = task.steps.map((s) =>
          s.status === 'active' || s.status === 'pending' ? { ...s, status: 'cancelled', timestamp: now } : s,
        );
        cancelled += 1;
      }
    }
    for (const grant of this.state.approvals) {
      if (!grant.consumed_at) {
        grant.decision = 'deny';
        grant.consumed_at = now;
      }
    }
    this.addLog('security', 'error', 'system.emergency_stop', { reason, cancelled_tasks: cancelled });
    return {
      stopped: true,
      reason,
      stopped_at: now,
      cancelled_tasks: cancelled,
      reconciliation_required: false,
    };
  }

  async resumeSystem(): Promise<void> {
    await delay(40);
    this.state.health.emergency_stopped = false;
    this.state.health.stop_reason = null;
    this.addLog('security', 'info', 'system.resumed', {});
  }
}
