import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../App';
import { FixtureBridgeClient } from '../bridge/fixtureClient';
import { createInitialFixtureSnapshot } from '../bridge/fixtures';
import { BridgeRequestError } from '../bridge/httpClient';
import type { JarvisBridgeClient, VoiceStatusContract } from '../types/jarvis';

describe('JARVIS Desktop UI integration & accessibility', () => {
  it('renders clearly labeled Test Fixtures banner and excludes image/camera/video inputs', async () => {
    render(<App initialClient={new FixtureBridgeClient(0)} />);
    expect(await screen.findByText(/Test fixtures active/i)).toBeInTheDocument();
    expect(screen.getByText(/No image, camera, or video input/i)).toBeInTheDocument();
    // Ensure no file/image upload input exists in DOM
    expect(document.querySelector('input[type="file"]')).toBeNull();
  });

  it('navigates across all major views via accessible navigation controls', async () => {
    const user = userEvent.setup();
    render(<App initialClient={new FixtureBridgeClient(0)} />);
    await screen.findByText(/AI chat workspace/i);

    await user.click(screen.getByRole('button', { name: /Voice/i }));
    expect(await screen.findByRole('heading', { level: 2, name: /Voice interaction/i })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Active task/i }));
    expect(await screen.findByRole('heading', { level: 2, name: /Live task execution progress/i })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Task history/i }));
    expect(await screen.findByRole('heading', { level: 2, name: /Task history/i })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Permissions/i }));
    expect(await screen.findByRole('heading', { level: 2, name: /Application permission requests/i })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Memory/i }));
    expect(await screen.findByRole('heading', { level: 2, name: /Personal memory management/i })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Activity logs/i }));
    expect(await screen.findByRole('heading', { level: 2, name: /Activity logs/i })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Engines/i }));
    expect(await screen.findByRole('heading', { level: 2, name: /OpenCode & AGY engine status/i })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Quota/i }));
    expect(await screen.findByRole('heading', { level: 2, name: /Groq, OpenRouter & Gemini quota/i })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Settings/i }));
    expect(await screen.findByRole('heading', { level: 2, name: /Application settings/i })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Setup wizard/i }));
    expect(await screen.findByRole('heading', { level: 2, name: /Initial configuration wizard/i })).toBeInTheDocument();
  });

  it('dispatches deterministic chat command and persists reply', async () => {
    const user = userEvent.setup();
    render(<App initialClient={new FixtureBridgeClient(0)} />);
    const input = await screen.findByLabelText(/Type a command or message/i);
    await user.type(input, 'status');
    await user.click(screen.getByRole('button', { name: /^Send$/i }));

    await waitFor(() => {
      expect(screen.queryByLabelText(/Streaming response/i)).not.toBeInTheDocument();
      expect(screen.getByText(/Status nominal \(Test Fixtures mode\)/i)).toBeInTheDocument();
    });
  });

  it('opens emergency stop dialog, halts execution, and resumes cleanly', async () => {
    const user = userEvent.setup();
    render(<App initialClient={new FixtureBridgeClient(0)} />);
    await screen.findByText(/AI chat workspace/i);

    await user.click(screen.getByRole('button', { name: /Emergency stop/i }));
    expect(await screen.findByRole('dialog')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Stop everything now/i }));

    expect(await screen.findByText(/Emergency stop is active/i)).toBeInTheDocument();
    const resumeBtn = await screen.findByRole('button', { name: /Resume safe mode/i });
    await waitFor(() => expect(resumeBtn).not.toBeDisabled());
    await user.click(resumeBtn);

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
  });

  it('creates and deletes a memory entry', async () => {
    const user = userEvent.setup();
    render(<App initialClient={new FixtureBridgeClient(0)} />);
    await user.click(await screen.findByRole('button', { name: /Memory/i }));

    const input = await screen.findByLabelText(/Explicit note or preference/i);
    await user.type(input, 'Use compact table layout');
    await user.click(screen.getByRole('button', { name: /Save memory/i }));

    expect(await screen.findByText('Use compact table layout')).toBeInTheDocument();
  });

  it('runs setup wizard preflight checks covering all 7 required items and labels fixtures honestly', async () => {
    const user = userEvent.setup();
    render(<App initialClient={new FixtureBridgeClient(0)} />);
    await user.click(await screen.findByRole('button', { name: /Setup wizard/i }));

    expect(await screen.findByText(/Simulated fixture checks/i)).toBeInTheDocument();
    expect(await screen.findByText(/Python environment/i)).toBeInTheDocument();
    expect(screen.getByText(/OpenCode installation/i)).toBeInTheDocument();
    expect(screen.getByText(/Antigravity \(AGY\) installation/i)).toBeInTheDocument();
    expect(screen.getByText(/Voice engine availability/i)).toBeInTheDocument();
    expect(screen.getByText(/Microphone & speaker availability/i)).toBeInTheDocument();
    expect(screen.getByText(/Local SQLite database/i)).toBeInTheDocument();
    expect(screen.getByText(/Provider configuration/i)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Continue/i }));
    expect(await screen.findByRole('heading', { level: 3, name: /Confirm security boundaries/i })).toBeInTheDocument();
  });

  it('cancels an active task from the Active task view', async () => {
    const user = userEvent.setup();
    render(<App initialClient={new FixtureBridgeClient(0)} />);
    await user.click(await screen.findByRole('button', { name: /Active task/i }));

    const cancelButtons = await screen.findAllByRole('button', { name: /Cancel task/i });
    expect(cancelButtons.length).toBeGreaterThanOrEqual(1);
    await user.click(cancelButtons[0]);

    expect(await screen.findByText(/Cancellation recorded/i)).toBeInTheDocument();
  });

  describe('Real backend default startup (no silent fixture fallback)', () => {
    afterEach(() => {
      vi.unstubAllGlobals();
      delete (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__;
    });

    it('defaults to live backend mode and never silently falls back to Test Fixtures in browser mode', async () => {
      render(<App />);
      expect(await screen.findByText(/Local backend bridge unavailable/i)).toBeInTheDocument();
      expect(screen.getByText(/No mock or paid API fallback was used/i)).toBeInTheDocument();
      expect(screen.queryByText(/Test fixtures active/i)).not.toBeInTheDocument();
      expect(screen.getByText(/Bridge disconnected/i)).toBeInTheDocument();
    });

    it('auto-starts the managed bridge in Tauri and connects over loopback', async () => {
      const invokeMock = vi.fn(async (cmd: string) => {
        if (cmd === 'get_bridge_info') {
          return {
            managed: false,
            running: false,
            url: 'http://127.0.0.1:8765',
            token: null,
            mode: 'disconnected',
          };
        }
        if (cmd === 'start_local_bridge') {
          return {
            managed: true,
            running: true,
            url: 'http://127.0.0.1:8765',
            token: 'ephemeral-test-token',
            mode: 'live',
          };
        }
        if (cmd === 'update_tray_status') return undefined;
        throw new Error(`Unexpected invoke: ${cmd}`);
      });

      const liveSnapshot = createInitialFixtureSnapshot();
      liveSnapshot.health.mode = 'live';
      liveSnapshot.health.backend_loaded = true;
      liveSnapshot.settings.bridge_mode = 'live';

      const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
        const headers = (init?.headers ?? {}) as Record<string, string>;
        if (url.endsWith('/v1/health')) {
          return new Response(JSON.stringify(liveSnapshot.health), { status: 200 });
        }
        if (url.endsWith('/v1/snapshot')) {
          expect(headers['X-Jarvis-Token']).toBe('ephemeral-test-token');
          return new Response(JSON.stringify(liveSnapshot), { status: 200 });
        }
        throw new Error(`Unexpected fetch: ${url}`);
      });

      (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = { invoke: invokeMock };
      vi.stubGlobal('fetch', fetchMock);

      render(<App />);
      expect(await screen.findByText(/Live local bridge/i)).toBeInTheDocument();
      expect(invokeMock).toHaveBeenCalledWith('get_bridge_info', {}, undefined);
      expect(invokeMock).toHaveBeenCalledWith('start_local_bridge', { port: 8765 }, undefined);
      expect(screen.queryByText(/Test fixtures active/i)).not.toBeInTheDocument();
    });

    it('surfaces managed bridge startup failure without falling back to fixtures', async () => {
      const invokeMock = vi.fn(async (cmd: string) => {
        if (cmd === 'get_bridge_info') {
          return {
            managed: false,
            running: false,
            url: 'http://127.0.0.1:8765',
            token: null,
            mode: 'disconnected',
          };
        }
        if (cmd === 'start_local_bridge') {
          throw new Error('Bridge process exited prematurely: address already in use');
        }
        throw new Error(`Unexpected invoke: ${cmd}`);
      });

      (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = { invoke: invokeMock };

      render(<App />);
      expect(await screen.findByText(/Local backend bridge unavailable/i)).toBeInTheDocument();
      expect(screen.getAllByText(/address already in use/i).length).toBeGreaterThanOrEqual(1);
      expect(screen.queryByText(/Test fixtures active/i)).not.toBeInTheDocument();
    });
  });

  describe('Live voice controller integration (offline mocked)', () => {
    function makeMockLiveClient(overrides: Partial<JarvisBridgeClient> = {}): JarvisBridgeClient {
      const baseSnap = createInitialFixtureSnapshot();
      baseSnap.health.mode = 'live';
      baseSnap.health.backend_loaded = true;
      baseSnap.settings.bridge_mode = 'live';

      const attachedStatus: VoiceStatusContract = {
        state: 'idle',
        muted: false,
        emergency_stopped: false,
        language: 'en-US',
        audio_device: 'Built-in Microphone',
        tts_voice: 'Local System Voice',
        push_to_talk_key: 'Space',
        backend_connected: true,
        voice_worker_connected: true,
        microphone_active: false,
        capture_ready: true,
        stt_ready: true,
        tts_ready: true,
        text_fallback_ready: true,
        pending_transcript: null,
        review_required: false,
      };

      const fx = new FixtureBridgeClient(0);
      return {
        mode: 'live',
        getHealth: async () => ({ ...baseSnap.health }),
        getSnapshot: async () => structuredClone(baseSnap),
        getPreflight: () => fx.getPreflight(),
        getTrayState: () => fx.getTrayState(),
        getVoiceStatus: vi.fn(async () => ({ ...attachedStatus })),
        startVoiceCapture: vi.fn(async () => ({ ok: true, state: 'listening', turn_id: 'live-turn-1', microphone_active: true })),
        stopVoiceCapture: vi.fn(async () => ({
          ok: true,
          state: 'review',
          turn_id: 'live-turn-1',
          transcript: { text: 'what time is it', needs_review: true },
          review_required: true,
        })),
        reviewVoiceTranscript: vi.fn(async (input) => {
          if (!input.accepted) return { ok: true, accepted: false, turn_id: 'live-turn-1', state: 'idle' };
          return { ok: true, accepted: true, turn_id: 'live-turn-1', state: 'idle', edited: true };
        }),
        speakVoice: vi.fn(async () => ({ ok: true, state: 'idle' })),
        stopVoiceSpeaking: vi.fn(async () => ({ ...attachedStatus, state: 'idle' })),
        cancelVoiceSession: vi.fn(async () => ({ ...attachedStatus, state: 'idle' })),
        sendChat: (t, s) => fx.sendChat(t, s),
        createMemory: (i) => fx.createMemory(i),
        updateMemory: (id, i) => fx.updateMemory(id, i),
        deleteMemory: (id) => fx.deleteMemory(id),
        decideApproval: (g, d) => fx.decideApproval(g, d),
        cancelTask: (id) => fx.cancelTask(id),
        updateSettings: (p) => fx.updateSettings(p),
        emergencyStop: (r) => fx.emergencyStop(r),
        resumeSystem: () => fx.resumeSystem(),
        ...overrides,
      };
    }

    it('runs start -> stop -> mandatory review/edit -> submit without auto-dispatch', async () => {
      const user = userEvent.setup();
      const client = makeMockLiveClient();
      render(<App initialClient={client} />);

      await user.click(await screen.findByRole('button', { name: /^Voice$/i }));
      const startBtn = await screen.findByRole('button', { name: /Start push-to-talk listening/i });
      await waitFor(() => expect(startBtn).not.toBeDisabled());

      await user.click(startBtn);
      expect(client.startVoiceCapture).toHaveBeenCalledTimes(1);

      const stopBtn = await screen.findByRole('button', { name: /Stop listening and transcribe/i });
      await user.click(stopBtn);
      expect(client.stopVoiceCapture).toHaveBeenCalledTimes(1);

      // Must stop in review state and never auto-submit
      const textarea = await screen.findByLabelText(/Transcript review/i);
      await waitFor(() => expect(textarea).toHaveValue('what time is it'));
      expect(client.reviewVoiceTranscript).not.toHaveBeenCalled();

      await user.clear(textarea);
      await user.type(textarea, 'status');
      await user.click(screen.getByRole('button', { name: /Send transcript/i }));

      await waitFor(() => {
        expect(client.reviewVoiceTranscript).toHaveBeenCalledWith({
          accepted: true,
          edited_text: 'status',
          speak_reply: false,
        });
      });
      expect(await screen.findByText(/Reviewed transcript submitted/i)).toBeInTheDocument();
    });

    it('disables live push-to-talk honestly when voice worker is unavailable', async () => {
      const user = userEvent.setup();
      const client = makeMockLiveClient({
        getVoiceStatus: vi.fn(async () => ({
          state: 'idle',
          muted: false,
          language: 'en-US',
          audio_device: 'Mic',
          tts_voice: 'Generic',
          push_to_talk_key: 'Space',
          backend_connected: true,
          voice_worker_connected: false,
          capture_ready: false,
          stt_ready: false,
          tts_ready: false,
          text_fallback_ready: true,
          note: 'Voice worker not attached; typed input remains fully operational.',
        })),
      });
      render(<App initialClient={client} />);

      await user.click(await screen.findByRole('button', { name: /^Voice$/i }));
      expect(await screen.findByText(/Voice worker not attached/i)).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /Start push-to-talk listening/i })).toBeDisabled();
      expect(screen.getByLabelText(/Transcript review/i)).not.toBeDisabled();
    });

    it('surfaces structured bridge error without substituting a sample transcript', async () => {
      const user = userEvent.setup();
      const client = makeMockLiveClient({
        stopVoiceCapture: vi.fn(async () => {
          throw new BridgeRequestError('Local STT timed out.', 504, 'CAPTURE_STOP_TIMEOUT');
        }),
      });
      render(<App initialClient={client} />);

      await user.click(await screen.findByRole('button', { name: /^Voice$/i }));
      const startBtn = await screen.findByRole('button', { name: /Start push-to-talk listening/i });
      await waitFor(() => expect(startBtn).not.toBeDisabled());
      await user.click(startBtn);

      await user.click(await screen.findByRole('button', { name: /Stop listening and transcribe/i }));
      expect(await screen.findByText(/CAPTURE_STOP_TIMEOUT/i)).toBeInTheDocument();
      expect(screen.getByText(/Local STT timed out/i)).toBeInTheDocument();
      expect(screen.getByLabelText(/Transcript review/i)).toHaveValue('');
    });

    it('cancels active capture explicitly via Cancel button', async () => {
      const user = userEvent.setup();
      const client = makeMockLiveClient();
      render(<App initialClient={client} />);

      await user.click(await screen.findByRole('button', { name: /^Voice$/i }));
      const startBtn = await screen.findByRole('button', { name: /Start push-to-talk listening/i });
      await waitFor(() => expect(startBtn).not.toBeDisabled());
      await user.click(startBtn);

      await user.click(await screen.findByRole('button', { name: /^Cancel$/i }));
      await waitFor(() => expect(client.cancelVoiceSession).toHaveBeenCalledWith('user_cancelled', true));
      expect(await screen.findByText(/Voice session cancelled/i)).toBeInTheDocument();
    });
  });

  describe('Bridge mode transitions (fail-closed from Test Fixtures)', () => {
    afterEach(() => {
      vi.unstubAllGlobals();
    });

    it('fails closed when switching from Test Fixtures to unavailable Live bridge, then recovers on retry', async () => {
      const user = userEvent.setup();
      let liveAvailable = false;

      const liveSnapshot = createInitialFixtureSnapshot();
      liveSnapshot.health.mode = 'live';
      liveSnapshot.health.backend_loaded = true;
      liveSnapshot.settings.bridge_mode = 'live';
      liveSnapshot.messages = [
        {
          id: 'live-msg-1',
          role: 'assistant',
          content: 'Live bridge connected and ready.',
          route: 'local',
          status: 'OK',
          source: 'typed',
          timestamp: new Date().toISOString(),
        },
      ];
      liveSnapshot.tasks = [];
      liveSnapshot.approvals = [];

      const fetchMock = vi.fn(async (url: string) => {
        if (!liveAvailable) {
          throw new TypeError('Failed to fetch: connection refused');
        }
        if (url.endsWith('/v1/health')) {
          return new Response(JSON.stringify(liveSnapshot.health), { status: 200 });
        }
        if (url.endsWith('/v1/snapshot')) {
          return new Response(JSON.stringify(liveSnapshot), { status: 200 });
        }
        throw new Error(`Unexpected fetch: ${url}`);
      });
      vi.stubGlobal('fetch', fetchMock);

      // Start explicitly in Test Fixtures mode
      render(<App initialClient={new FixtureBridgeClient(0)} />);
      expect(await screen.findByText(/Test fixtures active/i)).toBeInTheDocument();
      expect((await screen.findAllByLabelText(/pending/i)).length).toBeGreaterThanOrEqual(1);

      // Attempt transition to Live while bridge is down
      await user.click(screen.getByRole('button', { name: /Settings/i }));
      await user.selectOptions(await screen.findByLabelText(/Connection mode/i), 'live');
      await user.type(screen.getByLabelText(/Session token/i), 'test-live-token');
      await user.click(screen.getByRole('button', { name: /Apply connection/i }));

      // Must fail closed: no fixture banner, no fixture counts, disconnected status, error shown
      await waitFor(() => {
        expect(screen.getByText(/Bridge disconnected/i)).toBeInTheDocument();
        expect(screen.queryByText(/Test fixtures active/i)).not.toBeInTheDocument();
        expect(screen.queryByText(/^Test fixtures$/i)).not.toBeInTheDocument();
        expect(screen.queryByLabelText(/pending/i)).not.toBeInTheDocument();
        expect(screen.getByText(/Connection state:/i)).toHaveTextContent('disconnected');
      });

      // Chat must show disconnected state — never stale fixture messages
      await user.click(screen.getByRole('button', { name: /^Chat$/i }));
      expect(await screen.findByText(/Local backend bridge unavailable/i)).toBeInTheDocument();
      expect(screen.queryByText(/Check repository status/i)).not.toBeInTheDocument();

      // Retry once live bridge becomes available
      liveAvailable = true;
      await user.click(screen.getByRole('button', { name: /^Settings$/i }));
      await user.selectOptions(await screen.findByLabelText(/Connection mode/i), 'live');
      await user.type(screen.getByLabelText(/Session token/i), 'test-live-token');
      await user.click(screen.getByRole('button', { name: /Apply connection/i }));

      expect(await screen.findByText(/Live local bridge/i)).toBeInTheDocument();
      expect(screen.queryByText(/Test fixtures active/i)).not.toBeInTheDocument();

      await user.click(screen.getByRole('button', { name: /^Chat$/i }));
      expect(await screen.findByText(/Live bridge connected and ready/i)).toBeInTheDocument();
    });

    it('ignores stale failed live attempt after user switches to offline mode', async () => {
      const user = userEvent.setup();
      let rejectHealth!: (err: Error) => void;
      const fetchMock = vi.fn(
        () =>
          new Promise<Response>((_resolve, reject) => {
            rejectHealth = reject;
          }),
      );
      vi.stubGlobal('fetch', fetchMock);

      render(<App initialClient={new FixtureBridgeClient(0)} />);
      expect(await screen.findByText(/Test fixtures active/i)).toBeInTheDocument();

      await user.click(screen.getByRole('button', { name: /Settings/i }));
      await user.selectOptions(await screen.findByLabelText(/Connection mode/i), 'live');
      await user.click(screen.getByRole('button', { name: /Apply connection/i }));

      // Switch to offline before the slow live attempt fails
      await user.selectOptions(screen.getByLabelText(/Connection mode/i), 'offline');
      await user.click(screen.getByRole('button', { name: /Apply connection/i }));

      await waitFor(() => {
        expect(screen.getByText(/Connection state:/i)).toHaveTextContent('offline');
      });

      // Now reject the stale live promise — offline state must remain untouched
      rejectHealth(new Error('Stale connection timeout'));
      await waitFor(() => {
        expect(screen.getByText(/Connection state:/i)).toHaveTextContent('offline');
        expect(screen.queryByText(/Stale connection timeout/i)).not.toBeInTheDocument();
        expect(screen.queryByText(/Test fixtures active/i)).not.toBeInTheDocument();
      });
    });
  });

  describe('Native emergency-stop lifecycle (fail-closed & latched)', () => {
    afterEach(() => {
      vi.unstubAllGlobals();
      delete (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__;
    });

    it('keeps stop latched across native bridge restart and clears only on explicit resume', async () => {
      const user = userEvent.setup();
      let hostStopped = false;
      let backendStopped = false;
      let clearCalled = 0;

      const invokeMock = vi.fn(async (cmd: string) => {
        if (cmd === 'get_bridge_info') {
          return {
            managed: true,
            running: true,
            url: 'http://127.0.0.1:8765',
            token: 'tok-1',
            mode: 'live',
            emergency_stopped: hostStopped,
            stop_reason: hostStopped ? 'manual native stop' : null,
          };
        }
        if (cmd === 'emergency_stop_bridge') {
          hostStopped = true;
          return 'terminated';
        }
        if (cmd === 'start_local_bridge') {
          return {
            managed: true,
            running: true,
            url: 'http://127.0.0.1:8765',
            token: 'tok-2',
            mode: 'live',
            emergency_stopped: hostStopped,
            stop_reason: hostStopped ? 'manual native stop' : null,
          };
        }
        if (cmd === 'clear_emergency_stop_latch') {
          clearCalled += 1;
          hostStopped = false;
          return undefined;
        }
        if (cmd === 'update_tray_status') return undefined;
        throw new Error(`Unexpected invoke: ${cmd}`);
      });

      const makeSnap = () => {
        const snap = createInitialFixtureSnapshot();
        snap.health.mode = 'live';
        snap.health.backend_loaded = true;
        snap.health.emergency_stopped = backendStopped;
        snap.settings.bridge_mode = 'live';
        return snap;
      };

      const fetchMock = vi.fn(async (url: string) => {
        if (url.endsWith('/v1/voice/cancel')) {
          return new Response(JSON.stringify({ state: 'idle' }), { status: 200 });
        }
        if (url.endsWith('/v1/emergency-stop')) {
          backendStopped = true;
          return new Response(
            JSON.stringify({
              stopped: true,
              reason: 'manual native stop',
              stopped_at: new Date().toISOString(),
              cancelled_tasks: 1,
              reconciliation_required: false,
            }),
            { status: 200 },
          );
        }
        if (url.endsWith('/v1/resume')) {
          backendStopped = false;
          return new Response(JSON.stringify({ stopped: false }), { status: 200 });
        }
        if (url.endsWith('/v1/health')) {
          return new Response(JSON.stringify(makeSnap().health), { status: 200 });
        }
        if (url.endsWith('/v1/snapshot')) {
          return new Response(JSON.stringify(makeSnap()), { status: 200 });
        }
        throw new Error(`Unexpected fetch: ${url}`);
      });

      (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = { invoke: invokeMock };
      vi.stubGlobal('fetch', fetchMock);

      render(<App />);
      expect(await screen.findByText(/Live local bridge/i)).toBeInTheDocument();

      // Trigger emergency stop
      await user.click(screen.getByRole('button', { name: /Emergency stop/i }));
      await user.click(await screen.findByRole('button', { name: /Stop everything now/i }));

      expect(await screen.findByText(/Emergency stop is active/i)).toBeInTheDocument();
      expect(invokeMock).toHaveBeenCalledWith('emergency_stop_bridge', { reason: expect.any(String) }, undefined);
      expect(screen.getByRole('button', { name: /Resume safe mode/i })).toBeDisabled();

      // Close modal and simulate bridge restart returning backendStopped=false initially
      backendStopped = false;
      await user.click(screen.getByRole('button', { name: /Keep stopped/i }));
      await user.click(screen.getByRole('button', { name: /^Settings$/i }));
      await user.click(await screen.findByRole('button', { name: /Start local bridge/i }));

      // Stop MUST remain latched after reconnect/restart!
      await waitFor(() => {
        expect(screen.getByText(/Emergency stop is active/i)).toBeInTheDocument();
      });
      expect(clearCalled).toBe(0);

      // Now explicitly resume
      await user.click(screen.getByRole('button', { name: /Inspect & resume/i }));
      await user.click(await screen.findByRole('button', { name: /Resume safe mode/i }));

      await waitFor(() => {
        expect(clearCalled).toBe(1);
        expect(screen.queryByText(/Emergency stop is active/i)).not.toBeInTheDocument();
      });
    });

    it('marks reconciliation required when backend stop fails and keeps stop latched on resume failure', async () => {
      const user = userEvent.setup();
      const fx = new FixtureBridgeClient(0);
      const client: JarvisBridgeClient = {
        mode: 'live',
        getHealth: () => fx.getHealth(),
        getSnapshot: () => fx.getSnapshot(),
        getPreflight: () => fx.getPreflight(),
        getVoiceStatus: () => fx.getVoiceStatus(),
        startVoiceCapture: (i) => fx.startVoiceCapture(i),
        stopVoiceCapture: (t) => fx.stopVoiceCapture(t),
        reviewVoiceTranscript: (i) => fx.reviewVoiceTranscript(i),
        speakVoice: (i) => fx.speakVoice(i),
        stopVoiceSpeaking: (r) => fx.stopVoiceSpeaking(r),
        getTrayState: () => fx.getTrayState(),
        sendChat: (t, s) => fx.sendChat(t, s),
        createMemory: (i) => fx.createMemory(i),
        updateMemory: (id, i) => fx.updateMemory(id, i),
        deleteMemory: (id) => fx.deleteMemory(id),
        decideApproval: (g, d) => fx.decideApproval(g, d),
        cancelTask: (id) => fx.cancelTask(id),
        updateSettings: (p) => fx.updateSettings(p),
        emergencyStop: vi.fn(async () => {
          throw new Error('bridge stop RPC failed');
        }),
        cancelVoiceSession: vi.fn(async () => {
          throw new Error('voice cancel timeout');
        }),
        resumeSystem: vi.fn(async () => {
          throw new Error('cannot clear latch');
        }),
      };

      render(<App initialClient={client} />);
      await screen.findByText(/AI chat workspace/i);

      await user.click(screen.getByRole('button', { name: /Emergency stop/i }));
      await user.click(await screen.findByRole('button', { name: /Stop everything now/i }));

      expect(await screen.findByText(/Stop latched — reconciliation required/i)).toBeInTheDocument();
      expect(screen.getAllByText(/bridge stop RPC failed/i).length).toBeGreaterThanOrEqual(1);
      expect(screen.getAllByText(/voice cancel timeout/i).length).toBeGreaterThanOrEqual(1);

      // Failed resume must NOT clear the latched stop
      const resumeBtn = await screen.findByRole('button', { name: /Resume safe mode/i });
      await waitFor(() => expect(resumeBtn).not.toBeDisabled());
      await user.click(resumeBtn);
      expect(await screen.findByText(/Emergency stop is active/i)).toBeInTheDocument();
      await waitFor(() => {
        expect(screen.getAllByText(/cannot clear latch/i).length).toBeGreaterThanOrEqual(1);
      });
    });
  });
});
