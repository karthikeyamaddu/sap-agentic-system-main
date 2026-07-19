import React, { useState } from 'react';
import { LLMCallTrace } from '../../../types';
import './SAPCallsTab.css';

interface LLMTracesTabProps {
  calls: LLMCallTrace[];
}

const LLMTracesTab: React.FC<LLMTracesTabProps> = ({ calls }) => {
  const [expandedCallId, setExpandedCallId] = useState<string | null>(null);

  if (!calls || calls.length === 0) {
    return (
      <div className="tab-empty-state">
        <div className="tab-empty-state__icon">🕵️‍♂️</div>
        <div className="tab-empty-state__text">No LLM traces recorded yet</div>
      </div>
    );
  }

  const toggleCall = (id: string) => {
    setExpandedCallId(expandedCallId === id ? null : id);
  };

  return (
    <div className="tab-container">
      <div className="sap-calls-list">
        {calls.map((call) => {
          const isExpanded = expandedCallId === call.id;

          return (
            <div
              key={call.id}
              className={`sap-call-item ${isExpanded ? 'expanded' : ''}`}
            >
              <div
                className="sap-call-item__header"
                onClick={() => toggleCall(call.id)}
                role="button"
                aria-expanded={isExpanded}
              >
                <div className="sap-call-item__meta">
                  <span className={`method-badge status-200`}>
                    {call.provider}
                  </span>
                  <span className="sap-call-item__endpoint">{call.model}</span>
                </div>
                <div className="sap-call-item__stats">
                  <span>{call.latencyMs.toFixed(0)}ms</span>
                  <span className="stats-divider">•</span>
                  <span>{call.promptTokens + call.completionTokens} tokens</span>
                  <span className="expand-icon">{isExpanded ? '▼' : '▶'}</span>
                </div>
              </div>

              {isExpanded && (
                <div className="sap-call-item__body">
                  <div className="data-section">
                    <div className="data-section__title">System Prompt ({call.promptTokens} tokens)</div>
                    <pre className="data-section__content">
                      {call.systemPrompt || '(none)'}
                    </pre>
                  </div>

                  <div className="data-section">
                    <div className="data-section__title">User Prompt</div>
                    <pre className="data-section__content">
                      {call.userPrompt || '(none)'}
                    </pre>
                  </div>

                  <div className="data-section">
                    <div className="data-section__title">Response ({call.completionTokens} tokens)</div>
                    <pre className="data-section__content">
                      {call.response}
                    </pre>
                  </div>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
};

export default LLMTracesTab;
