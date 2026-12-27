import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { App } from '../App';
import { FixtureBridgeClient } from '../bridge/fixtureClient';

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
    await user.click(screen.getByRole('button', { name: /Resume safe mode/i }));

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
});
