import React, { Suspense } from 'react';
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import LoadingSpinner from './components/LoadingSpinner/LoadingSpinner';

const ChatPage = React.lazy(() => import('./pages/ChatPage/ChatPage'));
const SettingsPage = React.lazy(() => import('./pages/SettingsPage/SettingsPage'));
const AgentsPage = React.lazy(() => import('./pages/AgentsPage/AgentsPage'));

const App: React.FC = () => (
  <BrowserRouter>
    <Suspense
      fallback={
        <div style={{ display: 'flex', height: '100vh', alignItems: 'center', justifyContent: 'center' }}>
          <LoadingSpinner size="lg" label="Loading…" />
        </div>
      }
    >
      <Routes>
        <Route path="/" element={<ChatPage />} />
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="/agents" element={<AgentsPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Suspense>
  </BrowserRouter>
);

export default App;
