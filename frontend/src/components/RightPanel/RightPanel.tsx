import React, { useState } from 'react';
import { ExecutionStep, LLMUsageRecord, SAPCall, WorkflowStep, LLMCallTrace } from '../../types';
import ExecutionTab from './tabs/ExecutionTab';
import WorkflowTab from './tabs/WorkflowTab';
import SAPCallsTab from './tabs/SAPCallsTab';
import LLMUsageTab from './tabs/LLMUsageTab';
import LLMTracesTab from './tabs/LLMTracesTab';
import './RightPanel.css';

type TabId = 'execution' | 'llm' | 'workflow' | 'sap' | 'llmtraces';

interface RightPanelProps {
  executionSteps: ExecutionStep[];
  workflowSteps: WorkflowStep[];
  sapCalls: SAPCall[];
  llmCalls: LLMCallTrace[];
  llmUsage: LLMUsageRecord[];
}

const TABS: { id: TabId; label: string }[] = [
  { id: 'execution', label: 'Execution' },
  { id: 'workflow', label: 'Workflow' },
  { id: 'sap', label: 'SAP Calls' },
  { id: 'llmtraces', label: 'LLM Traces' },
  { id: 'llm', label: 'LLM Usage' },
];

const RightPanel: React.FC<RightPanelProps> = ({
  executionSteps,
  workflowSteps,
  sapCalls,
  llmCalls,
  llmUsage,
}) => {
  const [activeTab, setActiveTab] = useState<TabId>('execution');

  return (
    <aside className="right-panel" aria-label="Analytics panel">
      <div className="right-panel__header">
        <div className="right-panel__title">Analytics</div>
        <div className="right-panel__tabs" role="tablist" aria-label="Analytics tabs">
          {TABS.map((tab) => (
            <button
              key={tab.id}
              id={`tab-${tab.id}`}
              role="tab"
              aria-selected={activeTab === tab.id}
              aria-controls={`tabpanel-${tab.id}`}
              className={`right-panel__tab${activeTab === tab.id ? ' active' : ''}`}
              onClick={() => setActiveTab(tab.id)}
            >
              {tab.label}
            </button>
          ))}
        </div>
      </div>

      <div
        className="right-panel__content"
        role="tabpanel"
        id={`tabpanel-${activeTab}`}
        aria-labelledby={`tab-${activeTab}`}
      >
        {activeTab === 'execution' && <ExecutionTab steps={executionSteps} />}
        {activeTab === 'workflow' && <WorkflowTab steps={workflowSteps} />}
        {activeTab === 'sap' && <SAPCallsTab calls={sapCalls} />}
        {activeTab === 'llmtraces' && <LLMTracesTab calls={llmCalls} />}
        {activeTab === 'llm' && <LLMUsageTab records={llmUsage} />}
      </div>
    </aside>
  );
};

export default RightPanel;
