import React, { useState } from 'react';
import { SAPCall } from '../../../types';
import './SAPCallsTab.css';

interface SAPCallsTabProps {
  calls: SAPCall[];
}

const METHOD_COLORS: Record<string, string> = {
  GET: 'method--get',
  POST: 'method--post',
  PUT: 'method--put',
  PATCH: 'method--patch',
  DELETE: 'method--delete',
};

const SAPCallsTab: React.FC<SAPCallsTabProps> = ({ calls }) => {
  const [expandedId, setExpandedId] = useState<string | null>(null);

  if (calls.length === 0) {
    return (
      <div className="sap-calls-tab__empty">
        No SAP API calls yet. Send a message to see OData call details.
      </div>
    );
  }

  const toggle = (id: string) =>
    setExpandedId((prev) => (prev === id ? null : id));

  return (
    <div className="sap-calls-tab">
      {calls.map((call) => {
        const isExpanded = expandedId === call.id;
        return (
          <div key={call.id} className="sap-call">
            <button
              id={`sap-call-toggle-${call.id}`}
              className="sap-call__header"
              onClick={() => toggle(call.id)}
              aria-expanded={isExpanded}
            >
              <div className="sap-call__header-left">
                <span className={`sap-call__method ${METHOD_COLORS[call.method] || ''}`}>
                  {call.method}
                </span>
                <span className="sap-call__endpoint" title={call.endpoint}>
                  {call.endpoint.split('/').slice(-2).join('/')}
                </span>
              </div>
              <div className="sap-call__header-right">
                <span
                  className={`sap-call__status-code ${call.statusCode >= 400 ? 'sap-call__status-code--error' : 'sap-call__status-code--ok'}`}
                >
                  {call.statusCode}
                </span>
                <svg
                  className={`sap-call__chevron${isExpanded ? ' sap-call__chevron--open' : ''}`}
                  width="14" height="14" viewBox="0 0 24 24" fill="none"
                  stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"
                  aria-hidden="true"
                >
                  <polyline points="6 9 12 15 18 9" />
                </svg>
              </div>
            </button>

            {/* Stats row */}
            <div className="sap-call__stats">
              <div className="sap-call__stat">
                <span className="sap-call__stat-label">Latency</span>
                <span className="sap-call__stat-value">{call.latencyMs}ms</span>
              </div>
              <div className="sap-call__stat">
                <span className="sap-call__stat-label">Rows</span>
                <span className="sap-call__stat-value">{call.rowsReturned}</span>
              </div>
            </div>

            {/* Expandable JSON */}
            {isExpanded && (
              <div className="sap-call__json-wrapper" aria-label="Response JSON">
                <div className="sap-call__json-label">Response Body</div>
                <pre className="sap-call__json">
                  {JSON.stringify(call.responseBody, null, 2)}
                </pre>
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
};

export default SAPCallsTab;
