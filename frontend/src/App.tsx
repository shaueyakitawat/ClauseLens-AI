import { useState, type ReactNode } from 'react';
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { AppShell } from '@/components/layout/AppShell';
import { useBackendStatus } from '@/hooks/useBackendStatus';
import { NewReviewPage } from '@/pages/NewReviewPage';
import { PlaybookPage } from '@/pages/PlaybookPage';
import { ReviewWorkspacePage } from '@/pages/ReviewWorkspacePage';

function AppContent() {
  const { pathname } = useLocation();
  const { loading, connected, health, playbook, refreshHealth } = useBackendStatus();
  const [contextualActions, setContextualActions] = useState<ReactNode>(null);
  const isWorkspace = pathname.startsWith('/review/');

  return (
    <AppShell
      health={health}
      connected={connected}
      contextualActions={isWorkspace ? contextualActions : null}
      fullBleed={isWorkspace}
    >
      <Routes>
        <Route
          path="/"
          element={
            <NewReviewPage
              defaultPlaybook={playbook}
              playbookLoading={loading}
              backendConnected={connected}
              health={health}
            />
          }
        />
        <Route path="/review" element={<Navigate to="/" replace />} />
        <Route
          path="/review/:reviewId"
          element={
            <ReviewWorkspacePage
              onSetContextualActions={setContextualActions}
              onRefreshHealth={refreshHealth}
            />
          }
        />
        <Route
          path="/playbook"
          element={<PlaybookPage defaultPlaybook={playbook} loading={loading} />}
        />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </AppShell>
  );
}

export function App() {
  return (
    <BrowserRouter>
      <AppContent />
    </BrowserRouter>
  );
}

export default App;
