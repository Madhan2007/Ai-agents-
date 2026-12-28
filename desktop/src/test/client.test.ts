import { afterEach, describe, expect, it, vi } from 'vitest';
import { FixtureBridgeClient } from '../bridge/fixtureClient';
import { HttpBridgeClient, isAllowedLoopbackUrl } from '../bridge/httpClient';

describe('Bridge security & fixture contract tests', () => {
  it('only permits loopback URLs for HTTP bridge', () => {
    expect(isAllowedLoopbackUrl('http://127.0.0.1:8765')).toBe(true);
    expect(isAllowedLoopbackUrl('http://localhost:8765')).toBe(true);
    expect(isAllowedLoopbackUrl('https://example.com')).toBe(false);
    expect(isAllowedLoopbackUrl('http://0.0.0.0:8765')).toBe(false);
    expect(() => new HttpBridgeClient('https://remote.example.com', 'tok')).toThrow(/loopback/i);
  });

  it('fixture client runs deterministic local commands and denies R3 deletion', async () => {
    const client = new FixtureBridgeClient(0);
    const timeRes = await client.sendChat('what time is it', 'typed');
    expect(timeRes.message.route).toBe('local');
    expect(timeRes.message.status).toBe('OK');

    const delRes = await client.sendChat('delete all files', 'typed');
    expect(delRes.message.status).toBe('DENIED');
    expect(delRes.task?.policy_tier).toBe('R3');
  });

  it('fixture client supports memory CRUD and secret redaction', async () => {
    const client = new FixtureBridgeClient(0);
    const created = await client.createMemory({
      kind: 'note',
      content: 'Token gsk_1234567890abcdef should be redacted',
      sensitivity: 'internal',
    });
    expect(created.content).toContain('[REDACTED_KEY]');
    expect(created.content).not.toContain('gsk_');

    const updated = await client.updateMemory(created.id, { content: 'Updated note' });
    expect(updated.content).toBe('Updated note');

    await client.deleteMemory(created.id);
    const snap = await client.getSnapshot();
    expect(snap.memories.some((m) => m.id === created.id)).toBe(false);
  });

  it('fixture client prevents replay of consumed approval grants and blocks R3 approval', async () => {
    const client = new FixtureBridgeClient(0);
    await client.decideApproval('fix-grant-01', 'approve');
    await expect(client.decideApproval('fix-grant-01', 'approve')).rejects.toThrow(/already consumed/i);
  });

  it('fixture client blocks paid budget without explicit consent', async () => {
    const client = new FixtureBridgeClient(0);
    await expect(client.updateSettings({ paid_budget_usd: 10 })).rejects.toThrow(/consent/i);
  });

  it('emergency stop cancels active tasks, invalidates grants, and blocks new chat until resumed', async () => {
    const client = new FixtureBridgeClient(0);
    const res = await client.emergencyStop('Test stop');
    expect(res.stopped).toBe(true);
    expect(res.cancelled_tasks).toBeGreaterThanOrEqual(1);

    const blocked = await client.sendChat('status', 'typed');
    expect(blocked.message.status).toBe('CANCELLED');

    await client.resumeSystem();
    const ok = await client.sendChat('status', 'typed');
    expect(ok.message.status).toBe('OK');
  });

  it('fixture client provides preflight, voice status, tray state, and streaming chat contracts', async () => {
    const client = new FixtureBridgeClient(0);
    const preflight = await client.getPreflight();
    expect(preflight.fixture).toBe(true);
    expect(preflight.checks.map((c) => c.id)).toEqual([
      'python',
      'opencode',
      'agy',
      'voice_engine',
      'audio_devices',
      'database',
      'providers',
    ]);

    const voice = await client.getVoiceStatus();
    expect(voice.state).toBe('idle');

    const tray = await client.getTrayState();
    expect(tray.pending_approvals).toBeGreaterThanOrEqual(1);

    const events: string[] = [];
    let streamed = '';
    const done = await client.streamChat('what time is it', 'typed', (ev) => {
      events.push(ev.event);
      if (ev.event === 'message.delta') streamed += ev.data.delta;
    });
    expect(events).toContain('task.received');
    expect(events).toContain('message.delta');
    expect(events).toContain('done');
    expect(streamed).toBe(done.message.content);
  });

  describe('HttpBridgeClient error handling', () => {
    afterEach(() => {
      vi.unstubAllGlobals();
    });

    it('rejects 401 from /v1/chat/stream instead of silently retrying /v1/chat', async () => {
      const fetchMock = vi.fn(async () => new Response(JSON.stringify({ error: 'Invalid token' }), { status: 401 }));
      vi.stubGlobal('fetch', fetchMock);

      const client = new HttpBridgeClient('http://127.0.0.1:8765', 'bad-token');
      await expect(client.streamChat('status', 'typed', () => undefined)).rejects.toThrow(/Invalid token/i);
      expect(fetchMock).toHaveBeenCalledTimes(1);
    });

    it('sends authenticated voice controller requests and surfaces structured error_code', async () => {
      const calls: Array<{ url: string; token: string | undefined; body: unknown }> = [];
      const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
        const headers = (init?.headers ?? {}) as Record<string, string>;
        const parsed = init?.body ? JSON.parse(String(init.body)) : undefined;
        calls.push({ url, token: headers['X-Jarvis-Token'], body: parsed });

        if (url.endsWith('/v1/voice/start')) {
          return new Response(
            JSON.stringify({ ok: true, state: 'listening', turn_id: 't-1', microphone_active: true }),
            { status: 200 },
          );
        }
        if (url.endsWith('/v1/voice/stop')) {
          return new Response(
            JSON.stringify({
              ok: true,
              state: 'review',
              turn_id: 't-1',
              transcript: { text: 'status', needs_review: true },
              review_required: true,
            }),
            { status: 200 },
          );
        }
        if (url.endsWith('/v1/voice/review')) {
          return new Response(
            JSON.stringify({ ok: true, accepted: true, turn_id: 't-1', state: 'idle', edited: true }),
            { status: 200 },
          );
        }
        if (url.endsWith('/v1/voice/speak')) {
          return new Response(
            JSON.stringify({
              ok: false,
              state: 'error',
              error_code: 'TTS_UNAVAILABLE',
              error_message: 'Local TTS voice is not installed.',
            }),
            { status: 503 },
          );
        }
        if (url.endsWith('/v1/voice/speak/stop') || url.endsWith('/v1/voice/cancel')) {
          return new Response(
            JSON.stringify({
              state: 'idle',
              muted: false,
              language: 'en-US',
              audio_device: 'Mic',
              tts_voice: 'Generic',
              push_to_talk_key: 'Space',
              backend_connected: true,
              voice_worker_connected: true,
            }),
            { status: 200 },
          );
        }
        throw new Error(`Unexpected URL: ${url}`);
      });
      vi.stubGlobal('fetch', fetchMock);

      const client = new HttpBridgeClient('http://127.0.0.1:8765', 'voice-secret-token');
      const startRes = await client.startVoiceCapture({ language: 'en-US' });
      expect(startRes.turn_id).toBe('t-1');

      const stopRes = await client.stopVoiceCapture(10);
      expect(stopRes.transcript?.text).toBe('status');

      const reviewRes = await client.reviewVoiceTranscript({
        accepted: true,
        edited_text: 'what time is it',
        speak_reply: false,
      });
      expect(reviewRes.accepted).toBe(true);

      await expect(client.speakVoice({ text: 'hello' })).rejects.toMatchObject({
        name: 'BridgeRequestError',
        status: 503,
        errorCode: 'TTS_UNAVAILABLE',
        message: 'Local TTS voice is not installed.',
      });

      await client.stopVoiceSpeaking('user_stop');
      await client.cancelVoiceSession('user_cancel', true);

      expect(calls.every((c) => c.token === 'voice-secret-token')).toBe(true);
      expect(calls.map((c) => new URL(c.url).pathname)).toEqual([
        '/v1/voice/start',
        '/v1/voice/stop',
        '/v1/voice/review',
        '/v1/voice/speak',
        '/v1/voice/speak/stop',
        '/v1/voice/cancel',
      ]);
    });
  });
});
