import { AppShell } from './components/layout/AppShell';
import { ActiveTaskView } from './components/views/ActiveTaskView';
import { ChatView } from './components/views/ChatView';
import { EmergencyStopModal } from './components/views/EmergencyStopModal';
import { EnginesView } from './components/views/EnginesView';
import { LogsView } from './components/views/LogsView';
import { MemoryView } from './components/views/MemoryView';
import { PermissionsView } from './components/views/PermissionsView';
import { QuotaView } from './components/views/QuotaView';
import { SettingsView } from './components/views/SettingsView';
import { TaskHistoryView } from './components/views/TaskHistoryView';
import { VoiceView } from './components/views/VoiceView';
import { WizardView } from './components/views/WizardView';
import { JarvisProvider, useJarvis } from './context/JarvisContext';
import type { JarvisBridgeClient } from './types/jarvis';

function ActiveViewRouter() {
  const { activeView } = useJarvis();
  switch (activeView) {
    case 'chat':
      return <ChatView />;
    case 'voice':
      return <VoiceView />;
    case 'active-task':
      return <ActiveTaskView />;
    case 'history':
      return <TaskHistoryView />;
    case 'permissions':
      return <PermissionsView />;
    case 'memory':
      return <MemoryView />;
    case 'logs':
      return <LogsView />;
    case 'engines':
      return <EnginesView />;
    case 'quota':
      return <QuotaView />;
    case 'settings':
      return <SettingsView />;
    case 'wizard':
      return <WizardView />;
  }
}

export function App({ initialClient }: { initialClient?: JarvisBridgeClient }) {
  return (
    <JarvisProvider initialClient={initialClient}>
      <AppShell>
        <ActiveViewRouter />
      </AppShell>
      <EmergencyStopModal />
    </JarvisProvider>
  );
}

export default App;
