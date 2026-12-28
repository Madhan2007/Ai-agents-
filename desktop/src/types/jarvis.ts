/** Canonical TypeScript contracts mirroring JARVIS LLD and domain types.
 *  No image, camera, video, or visual-screen input types are permitted.
 */

export type InputSource = 'typed' | 'voice';

export type TaskStatus =
  | 'RECEIVED'
  | 'ROUTED'
  | 'WAITING_INPUT'
  | 'WAITING_APPROVAL'
  | 'RUNNING'
  | 'VERIFYING'
  | 'RECONCILING'
  | 'PAUSED_QUOTA'
  | 'CANCELLING'
  | 'COMPLETED'
  | 'FAILED'
  | 'CANCELLED';

export type Route = 'local' | 'opencode' | 'agy' | 'groq' | 'openrouter' | 'gemini';

export type PolicyTier = 'R0' | 'R1' | 'R2' | 'R3' | 'UNKNOWN';

export type CommandStatus =
  | 'RECEIVED'
  | 'OK'
  | 'AMBIGUOUS'
  | 'DENIED'
  | 'UNSUPPORTED'
  | 'FAILED'
  | 'CANCELLED';

export type VoiceState =
  | 'IDLE'
  | 'LISTENING'
  | 'TRANSCRIBING'
  | 'REVIEW'
  | 'PROCESSING'
  | 'SPEAKING'
  | 'STOPPING'
  | 'CANCELLED'
  | 'ERROR';

export type ConnectionState = 'connected' | 'reconnecting' | 'disconnected' | 'fixtures' | 'offline';

export type PreflightStatus = 'ready' | 'warning' | 'unavailable' | 'error';

export interface PreflightCheck {
  id: 'python' | 'opencode' | 'agy' | 'voice_engine' | 'audio_devices' | 'database' | 'providers';
  label: string;
  status: PreflightStatus;
  summary: string;
  detail: string;
  remediation: string;
}

export interface PreflightReport {
  checked_at: string;
  fixture: boolean;
  platform: string;
  checks: PreflightCheck[];
  summary: {
    ready: number;
    warning: number;
    unavailable: number;
    error: number;
  };
  excluded_inputs: string[];
}

export interface VoiceTranscriptPayload {
  text: string;
  language?: string;
  confidence?: number;
  needs_review?: boolean;
}

export interface VoiceStatusContract {
  state: string;
  muted: boolean;
  emergency_stopped?: boolean;
  language: string;
  audio_device: string;
  tts_voice: string;
  push_to_talk_key: string;
  backend_connected: boolean;
  voice_worker_connected?: boolean;
  microphone_active?: boolean;
  stt_ready?: boolean;
  tts_ready?: boolean;
  capture_ready?: boolean;
  text_fallback_ready?: boolean;
  pending_transcript?: string | VoiceTranscriptPayload | null;
  review_required?: boolean;
  turn_id?: string | null;
  excluded_inputs?: string[];
  note?: string;
}

export interface VoiceStartRequest {
  device_id?: string;
  language?: string;
  max_duration_sec?: number;
}

export interface VoiceStartResult {
  ok: boolean;
  state: string;
  turn_id?: string | null;
  microphone_active?: boolean;
  error_code?: string | null;
  error_message?: string | null;
}

export interface VoiceStopResult {
  ok: boolean;
  state: string;
  turn_id?: string | null;
  transcript?: VoiceTranscriptPayload | null;
  review_required?: boolean;
  error_code?: string | null;
  error_message?: string | null;
}

export interface VoiceReviewRequest {
  accepted: boolean;
  edited_text?: string;
  speak_reply?: boolean;
  grant_id?: string;
}

export interface VoiceReviewResult {
  ok: boolean;
  accepted: boolean;
  turn_id?: string | null;
  state?: string;
  edited?: boolean;
  chat?: ChatDispatchResult;
  tts?: VoiceSpeakResult | null;
  error_code?: string | null;
  error_message?: string | null;
}

export interface VoiceSpeakRequest {
  text: string;
  voice_id?: string;
  rate_wpm?: number;
  volume?: number;
}

export interface VoiceSpeakResult {
  ok: boolean;
  state?: string;
  error_code?: string | null;
  error_message?: string | null;
}

export interface TrayStateSnapshot {
  voice_state: string;
  tooltip: string;
  microphone_active: boolean;
  muted: boolean;
  backend_connected: boolean;
  emergency_stopped: boolean;
  pending_approvals: number;
  active_tasks: number;
}

export type StreamEvent =
  | { event: 'task.received'; data: { task_id: string; status: string } }
  | { event: 'task.routed'; data: { task_id: string; route: string } }
  | { event: 'message.delta'; data: { delta: string } }
  | { event: 'done'; data: ChatDispatchResult };

export type BridgeMode = 'fixtures' | 'live' | 'offline';

export type ViewId =
  | 'chat'
  | 'voice'
  | 'active-task'
  | 'history'
  | 'permissions'
  | 'memory'
  | 'logs'
  | 'engines'
  | 'quota'
  | 'settings'
  | 'wizard';

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  route: Route;
  status: CommandStatus;
  source: InputSource;
  timestamp: string;
  task_id?: string;
  elapsed_ms?: number;
  fixture?: boolean;
}

export interface TaskStep {
  label: string;
  status: 'pending' | 'active' | 'done' | 'failed' | 'denied' | 'cancelled';
  timestamp?: string;
  detail?: string;
}

export interface TaskRecord {
  id: string;
  session_id: string;
  request_ref: string;
  source: InputSource;
  status: TaskStatus;
  route: Route;
  policy_tier: PolicyTier;
  priority: number;
  outcome: string | null;
  created_at: string;
  updated_at: string;
  version: number;
  steps: TaskStep[];
  elapsed_ms?: number;
  summary?: string;
  fixture?: boolean;
}

export type MemoryKind = 'note' | 'preference' | 'instruction' | 'context';
export type MemorySensitivity = 'public' | 'internal' | 'sensitive';
export type MemoryTrust = 'high' | 'medium' | 'low';

export interface MemoryRecord {
  id: string;
  kind: MemoryKind;
  content: string;
  provenance: string;
  trust: MemoryTrust;
  sensitivity: MemorySensitivity;
  created_at: string;
  updated_at: string;
  expires_at: string | null;
}

export interface ApprovalGrant {
  grant_id: string;
  task_id: string;
  effect_id: string;
  tool_id: string;
  policy_tier: PolicyTier;
  target: string;
  args_preview: string;
  args_hash: string;
  diff_preview?: string;
  scope: string;
  consequence: string;
  expiry: string;
  decision: 'pending' | 'approve' | 'deny';
  consumed_at: string | null;
  created_at: string;
}

export interface EngineStatus {
  id: 'opencode' | 'agy';
  name: string;
  role: 'primary' | 'backup';
  enabled: boolean;
  status: 'ready' | 'degraded' | 'offline' | 'busy' | 'cooldown';
  version: string;
  model_allowlist: string[];
  sandbox_verified: boolean;
  capabilities: string[];
  session_id: string | null;
  last_probe_at: string | null;
  note: string;
}

export interface QuotaProvider {
  provider: 'groq' | 'openrouter' | 'gemini';
  label: string;
  order: number;
  enabled: boolean;
  status: 'healthy' | 'cooldown' | 'exhausted' | 'disabled' | 'unknown';
  usage_certainty: 'actual' | 'estimated' | 'unknown';
  rpm_used: number;
  rpm_limit: number | null;
  tpm_used: number;
  tpm_limit: number | null;
  rpd_used: number;
  rpd_limit: number | null;
  reserve_margin_percent: number;
  cooldown_until: string | null;
  paid_fallback_blocked: boolean;
  note: string;
}

export type LogCategory = 'system' | 'task' | 'security' | 'memory' | 'voice' | 'quota' | 'settings';
export type LogLevel = 'info' | 'warning' | 'error';

export interface ActivityLog {
  id: string;
  timestamp: string;
  category: LogCategory;
  level: LogLevel;
  event: string;
  task_id: string | null;
  detail: Record<string, string | number | boolean | null>;
}

export interface AppSettings {
  bridge_mode: BridgeMode;
  bridge_url: string;
  audio_device: string;
  tts_voice: string;
  tts_speed: number;
  voice_language: string;
  voice_muted: boolean;
  push_to_talk_key: string;
  retention_days: number;
  auxiliary_enabled: boolean;
  paid_overage_consent: boolean;
  paid_budget_usd: number;
  default_policy_tier: PolicyTier;
  opencode_enabled: boolean;
  agy_backup_enabled: boolean;
  reserve_margin_percent: number;
  wizard_completed: boolean;
  workspace_path: string;
}

export interface BridgeHealth {
  ok: boolean;
  mode: BridgeMode;
  backend_loaded: boolean;
  policy_broker_loaded?: boolean;
  sqlite_connected: boolean;
  emergency_stopped: boolean;
  stop_reason: string | null;
  reconciliation_required?: boolean;
  timestamp: string;
  excluded_inputs: string[];
}

export interface EmergencyStopResult {
  stopped: boolean;
  reason: string;
  stopped_at: string;
  cancelled_tasks: number;
  reconciliation_required: boolean;
  error?: string;
}

export interface JarvisSnapshot {
  health: BridgeHealth;
  messages: ChatMessage[];
  tasks: TaskRecord[];
  memories: MemoryRecord[];
  approvals: ApprovalGrant[];
  engines: EngineStatus[];
  quotas: QuotaProvider[];
  logs: ActivityLog[];
  settings: AppSettings;
}

export interface ChatDispatchResult {
  user_message?: ChatMessage;
  message: ChatMessage;
  task: TaskRecord | null;
}

export interface CreateMemoryInput {
  kind: MemoryKind;
  content: string;
  sensitivity: MemorySensitivity;
  expires_at?: string | null;
}

export interface UpdateMemoryInput {
  content?: string;
  sensitivity?: MemorySensitivity;
  expires_at?: string | null;
}

export interface JarvisBridgeClient {
  readonly mode: BridgeMode;
  getHealth(): Promise<BridgeHealth>;
  getSnapshot(): Promise<JarvisSnapshot>;
  getPreflight(): Promise<PreflightReport>;
  getVoiceStatus(): Promise<VoiceStatusContract>;
  startVoiceCapture(input?: VoiceStartRequest): Promise<VoiceStartResult>;
  stopVoiceCapture(timeoutSec?: number): Promise<VoiceStopResult>;
  reviewVoiceTranscript(input: VoiceReviewRequest): Promise<VoiceReviewResult>;
  speakVoice(input: VoiceSpeakRequest): Promise<VoiceSpeakResult>;
  stopVoiceSpeaking(reason?: string): Promise<VoiceStatusContract>;
  cancelVoiceSession(reason?: string, clearReview?: boolean): Promise<VoiceStatusContract>;
  getTrayState(): Promise<TrayStateSnapshot>;
  sendChat(text: string, source: InputSource): Promise<ChatDispatchResult>;
  streamChat?(
    text: string,
    source: InputSource,
    onEvent: (event: StreamEvent) => void,
    signal?: AbortSignal,
  ): Promise<ChatDispatchResult>;
  createMemory(input: CreateMemoryInput): Promise<MemoryRecord>;
  updateMemory(id: string, input: UpdateMemoryInput): Promise<MemoryRecord>;
  deleteMemory(id: string): Promise<void>;
  decideApproval(grantId: string, decision: 'approve' | 'deny'): Promise<ApprovalGrant>;
  cancelTask(taskId: string): Promise<TaskRecord>;
  updateSettings(patch: Partial<AppSettings>): Promise<AppSettings>;
  emergencyStop(reason: string): Promise<EmergencyStopResult>;
  resumeSystem(): Promise<void>;
}
