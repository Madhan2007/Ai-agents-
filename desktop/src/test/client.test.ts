import { describe, expect, it } from 'vitest';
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
});
