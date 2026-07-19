import React from 'react';
import { LLMUsageRecord } from '../../../types';
import './LLMUsageTab.css';

interface LLMUsageTabProps {
  records: LLMUsageRecord[];
}

const LLMUsageTab: React.FC<LLMUsageTabProps> = ({ records }) => {
  if (records.length === 0) {
    return (
      <div className="llm-usage-tab__empty">
        No LLM usage data yet. Send a message to see token usage.
      </div>
    );
  }

  const totalTokens = records.reduce((s, r) => s + r.totalTokens, 0);
  const totalLatency = records.reduce((s, r) => s + r.latencyMs, 0);

  return (
    <div className="llm-usage-tab">
      {/* Summary Bar */}
      <div className="llm-usage-tab__summary">
        <div className="llm-usage-tab__summary-item">
          <span className="llm-usage-tab__summary-value">{totalTokens.toLocaleString()}</span>
          <span className="llm-usage-tab__summary-label">Total Tokens</span>
        </div>
        <div className="llm-usage-tab__summary-divider" aria-hidden="true" />
        <div className="llm-usage-tab__summary-item">
          <span className="llm-usage-tab__summary-value">{totalLatency.toLocaleString()}ms</span>
          <span className="llm-usage-tab__summary-label">Total Latency</span>
        </div>
        <div className="llm-usage-tab__summary-divider" aria-hidden="true" />
        <div className="llm-usage-tab__summary-item">
          <span className="llm-usage-tab__summary-value">{records.length}</span>
          <span className="llm-usage-tab__summary-label">LLM Calls</span>
        </div>
      </div>

      {/* Individual Records */}
      {records.map((record, idx) => (
        <div key={record.id} className="llm-usage-record">
          <div className="llm-usage-record__header">
            <span className="llm-usage-record__call-label">Call {idx + 1}</span>
            <span className="llm-usage-record__latency">{record.latencyMs}ms</span>
          </div>

          <div className="llm-usage-record__row">
            <span className="llm-usage-record__key">Provider</span>
            <span className="llm-usage-record__value">{record.provider}</span>
          </div>
          <div className="llm-usage-record__row">
            <span className="llm-usage-record__key">Model</span>
            <span className="llm-usage-record__value llm-usage-record__value--mono">{record.model}</span>
          </div>

          <div className="llm-usage-record__tokens">
            <div className="llm-usage-record__token-item">
              <span className="llm-usage-record__token-label">Prompt</span>
              <span className="llm-usage-record__token-value">{record.promptTokens.toLocaleString()}</span>
            </div>
            <div className="llm-usage-record__token-item">
              <span className="llm-usage-record__token-label">Completion</span>
              <span className="llm-usage-record__token-value">{record.completionTokens.toLocaleString()}</span>
            </div>
            <div className="llm-usage-record__token-item llm-usage-record__token-item--total">
              <span className="llm-usage-record__token-label">Total</span>
              <span className="llm-usage-record__token-value">{record.totalTokens.toLocaleString()}</span>
            </div>
          </div>
        </div>
      ))}
    </div>
  );
};

export default LLMUsageTab;
