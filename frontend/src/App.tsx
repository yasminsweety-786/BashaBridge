import React, { useCallback, useEffect, useState } from 'react';
import { api } from './api/client';
import type { HealthResponse } from './types/api';
import { Layout, type NavSection } from './components/Layout';
import { Dashboard } from './pages/Dashboard';
import { VoiceAssistant } from './pages/VoiceAssistant';
import { OrderingWorkflows } from './pages/OrderingWorkflows';
import { RequestHistory } from './pages/RequestHistory';
import { Analytics } from './pages/Analytics';
import { Settings } from './pages/Settings';

const SESSION_KEY = 'bhashabridge_session_id';

function loadOrCreateSessionId(): string {
  try {
    const existing = localStorage.getItem(SESSION_KEY);
    if (existing && /^[a-zA-Z0-9_\-:.]{1,64}$/.test(existing)) {
      return existing;
    }
    const created = `sess-${Math.random().toString(36).slice(2, 10)}`;
    localStorage.setItem(SESSION_KEY, created);
    return created;
  } catch {
    return 'default-session';
  }
}

export const App: React.FC = () => {
  const [section, setSection] = useState<NavSection>('assistant');
  const [sessionId, setSessionId] = useState<string>(() => loadOrCreateSessionId());
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [backendHealthy, setBackendHealthy] = useState<boolean | null>(null);

  const refreshHealth = useCallback(async () => {
    try {
      const h = await api.getHealth();
      setHealth(h);
      setBackendHealthy(h.database_connected);
    } catch {
      setHealth(null);
      setBackendHealthy(false);
    }
  }, []);

  useEffect(() => {
    void refreshHealth();
  }, [refreshHealth]);

  const handleSessionIdChange = (id: string) => {
    const cleaned = id.replace(/[^a-zA-Z0-9_\-:.]/g, '');
    setSessionId(cleaned || 'default-session');
    try {
      localStorage.setItem(SESSION_KEY, cleaned || 'default-session');
    } catch {
      // ignore
    }
  };

  return (
    <Layout
      active={section}
      onNavigate={setSection}
      backendHealthy={backendHealthy}
      sttAvailable={health ? health.stt_available : null}
    >
      {section === 'dashboard' && <Dashboard onNavigate={setSection} />}
      {section === 'assistant' && (
        <VoiceAssistant
          sessionId={sessionId}
          onSessionIdChange={handleSessionIdChange}
          health={health}
        />
      )}
      {section === 'ordering' && (
        <OrderingWorkflows
          sessionId={sessionId}
          onSessionIdChange={handleSessionIdChange}
        />
      )}
      {section === 'history' && <RequestHistory />}
      {section === 'analytics' && <Analytics />}
      {section === 'settings' && (
        <Settings health={health} onRefreshHealth={refreshHealth} />
      )}
    </Layout>
  );
};

export default App;
