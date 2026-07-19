import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import type { LLMProvider, Settings } from '../../types';
import { getSettings, saveSettings, getProviders, getModels } from '../../services/api';
import LoadingSpinner from '../../components/LoadingSpinner/LoadingSpinner';
import './SettingsPage.css';

const SettingsPage: React.FC = () => {
  const [settings, setSettings] = useState<Settings>({
    provider: 'gemini',
    model: 'gemini-2.5-flash',
    temperature: 0.7,
    topP: 1.0,
    maxTokens: 2048,
  });

  // Dynamic lists from backend
  const [providers, setProviders] = useState<string[]>([]);
  const [models, setModels] = useState<string[]>([]);

  const [isLoading, setIsLoading] = useState(true);
  const [isSaving, setIsSaving] = useState(false);
  const [saved, setSaved] = useState(false);

  // 1. Initial Load: Fetch settings + providers
  useEffect(() => {
    Promise.all([getSettings(), getProviders()]).then(([s, p]) => {
      setSettings(s);
      setProviders(p);
      setIsLoading(false);
    });
  }, []);

  // 2. Fetch models whenever the selected provider changes
  useEffect(() => {
    if (isLoading) return; // wait until initial load completes
    getModels(settings.provider).then((m) => {
      setModels(m);
      
      // If the current settings.model is not in the newly fetched models list,
      // fallback to the first model in the list, or just clear it if empty.
      // But only if we actually fetched models to avoid blanking it out immediately.
      if (m.length > 0 && !m.includes(settings.model)) {
        setSettings((prev) => ({ ...prev, model: m[0] }));
      }
    });
  }, [settings.provider, isLoading]); // only run when provider changes

  const handleProviderChange = (provider: LLMProvider) => {
    setSettings((prev) => ({
      ...prev,
      provider,
    }));
  };

  const handleSave = async () => {
    setIsSaving(true);
    await saveSettings(settings);
    setIsSaving(false);
    setSaved(true);
    setTimeout(() => setSaved(false), 3000);
  };

  if (isLoading) {
    return (
      <div className="settings-page">
        <div style={{ flex: 1, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
          <LoadingSpinner size="lg" label="Loading settings..." />
        </div>
      </div>
    );
  }

  return (
    <div className="settings-page">
      {/* Page Header */}
      <header className="settings-page__header" aria-label="Settings header">
        <Link to="/" className="settings-page__back-btn" aria-label="Back to chat">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <line x1="19" y1="12" x2="5" y2="12" />
            <polyline points="12 19 5 12 12 5" />
          </svg>
          Back to Chat
        </Link>
        <h1 className="settings-page__header-title">Settings</h1>
      </header>

      {/* Content */}
      <main className="settings-page__content">
        <div className="settings-card">
          <div className="settings-card__title">LLM Configuration</div>
          <div className="settings-card__subtitle">
            Configure the language model provider and parameters used by the SAP AI Copilot.
          </div>

          <form
            className="settings-form"
            onSubmit={(e) => { e.preventDefault(); handleSave(); }}
            aria-label="LLM settings form"
          >
            {/* Provider */}
            <div className="settings-field">
              <label className="settings-field__label" htmlFor="settings-provider">
                Provider
              </label>
              <select
                id="settings-provider"
                className="settings-field__select"
                value={settings.provider}
                onChange={(e) => handleProviderChange(e.target.value as LLMProvider)}
                style={{ textTransform: 'capitalize' }}
              >
                {providers.map((p) => (
                  <option key={p} value={p}>{p}</option>
                ))}
              </select>
            </div>

            {/* Model */}
            <div className="settings-field">
              <label className="settings-field__label" htmlFor="settings-model">
                Model
              </label>
              <input
                id="settings-model"
                type="text"
                className="settings-field__input"
                value={settings.model}
                onChange={(e) => setSettings((prev) => ({ ...prev, model: e.target.value }))}
                placeholder="e.g. gpt-4o"
                list="model-suggestions"
              />
              <datalist id="model-suggestions">
                {models.map((m) => (
                  <option key={m} value={m} />
                ))}
              </datalist>
              <div className="settings-field__hint">
                Suggested: {models.join(', ') || 'Loading...'}
              </div>
            </div>

            <hr className="settings-card__divider" />

            {/* Temperature */}
            <div className="settings-field">
              <label className="settings-field__label" htmlFor="settings-temperature">
                Temperature
              </label>
              <div className="settings-field__range-row">
                <input
                  id="settings-temperature"
                  type="range"
                  className="settings-field__range"
                  min={0}
                  max={2}
                  step={0.05}
                  value={settings.temperature}
                  onChange={(e) => setSettings((prev) => ({ ...prev, temperature: parseFloat(e.target.value) }))}
                />
                <span className="settings-field__range-value">{settings.temperature.toFixed(2)}</span>
              </div>
              <div className="settings-field__hint">
                Controls randomness. Lower = more deterministic. Higher = more creative.
              </div>
            </div>

            {/* Top P */}
            <div className="settings-field">
              <label className="settings-field__label" htmlFor="settings-top-p">
                Top P
              </label>
              <div className="settings-field__range-row">
                <input
                  id="settings-top-p"
                  type="range"
                  className="settings-field__range"
                  min={0}
                  max={1}
                  step={0.01}
                  value={settings.topP}
                  onChange={(e) => setSettings((prev) => ({ ...prev, topP: parseFloat(e.target.value) }))}
                />
                <span className="settings-field__range-value">{settings.topP.toFixed(2)}</span>
              </div>
              <div className="settings-field__hint">
                Nucleus sampling. 1.0 = consider all tokens.
              </div>
            </div>

            {/* Max Tokens */}
            <div className="settings-field">
              <label className="settings-field__label" htmlFor="settings-max-tokens">
                Max Tokens
              </label>
              <input
                id="settings-max-tokens"
                type="number"
                className="settings-field__input"
                min={64}
                max={32768}
                step={64}
                value={settings.maxTokens}
                onChange={(e) => setSettings((prev) => ({ ...prev, maxTokens: parseInt(e.target.value, 10) }))}
              />
              <div className="settings-field__hint">
                Maximum tokens in the response. Range: 64 – 32,768.
              </div>
            </div>

            {/* Footer */}
            <div className="settings-card__footer">
              <span
                className={`settings-card__save-status${saved ? ' settings-card__save-status--visible' : ''}`}
                aria-live="polite"
              >
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                  <polyline points="20 6 9 17 4 12" />
                </svg>
                Settings saved
              </span>

              <button
                id="save-settings-btn"
                type="submit"
                className="settings-card__save-btn"
                disabled={isSaving}
              >
                {isSaving ? 'Saving…' : 'Save Settings'}
              </button>
            </div>
          </form>
        </div>
      </main>
    </div>
  );
};

export default SettingsPage;
