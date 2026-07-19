import React from 'react';
import { ConnectionStatus, LLMProvider } from '../../types';
import './Header.css';

interface HeaderProps {
  title: string;
  provider: LLMProvider;
  model: string;
  connectionStatus: ConnectionStatus;
  isPanelOpen: boolean;
  onTogglePanel: () => void;
}

const Header: React.FC<HeaderProps> = ({
  title,
  provider,
  model,
  connectionStatus,
  isPanelOpen,
  onTogglePanel,
}) => {
  const statusLabel =
    connectionStatus === 'connected'
      ? 'Connected'
      : connectionStatus === 'connecting'
        ? 'Connecting...'
        : 'Disconnected';

  return (
    <header className="header" aria-label="Top header">
      <h1 className="header__title">{title}</h1>

      <div className="header__meta">
        {/* Provider Pill */}
        <div className="header__pill" aria-label={`Provider: ${provider}`}>
          <span className="header__pill-label">Provider</span>
          <span className="header__pill-value" style={{ textTransform: 'capitalize' }}>{provider}</span>
        </div>

        {/* Model Pill */}
        <div className="header__pill" aria-label={`Model: ${model}`}>
          <span className="header__pill-label">Model</span>
          <span className="header__pill-value">{model}</span>
        </div>

        {/* Connection Status */}
        <div className="header__status" aria-label={`Status: ${statusLabel}`}>
          <span
            className={`header__status-dot header__status-dot--${connectionStatus}`}
            aria-hidden="true"
          />
          <span className={`header__status-text--${connectionStatus}`}>{statusLabel}</span>
        </div>

        {/* Panel Toggle */}
        <button
          id="panel-toggle-btn"
          className={`header__panel-toggle${isPanelOpen ? ' active' : ''}`}
          onClick={onTogglePanel}
          aria-label={isPanelOpen ? 'Close analytics panel' : 'Open analytics panel'}
          aria-pressed={isPanelOpen}
        >
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <rect x="3" y="3" width="18" height="18" rx="2" ry="2" />
            <line x1="16" y1="3" x2="16" y2="21" />
          </svg>
        </button>
      </div>
    </header>
  );
};

export default Header;
