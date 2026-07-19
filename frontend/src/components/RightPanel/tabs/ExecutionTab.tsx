import React from 'react';
import { ExecutionStep, StepStatus } from '../../../types';
import './ExecutionTab.css';

interface ExecutionTabProps {
  steps: ExecutionStep[];
}

const STATUS_ICONS: Record<StepStatus, string> = {
  completed: '✓',
  running: '◉',
  failed: '✗',
  pending: '○',
};

const ExecutionTab: React.FC<ExecutionTabProps> = ({ steps }) => {
  if (steps.length === 0) {
    return (
      <div className="execution-tab__empty">
        No execution data yet. Send a message to see the agent pipeline.
      </div>
    );
  }

  return (
    <div className="execution-tab">
      <div className="execution-tab__pipeline">
        {steps.map((step, index) => (
          <React.Fragment key={step.id}>
            <div className={`execution-tab__step execution-tab__step--${step.status}`}>
              <div className="execution-tab__step-icon" aria-hidden="true">
                {STATUS_ICONS[step.status]}
              </div>
              <div className="execution-tab__step-content">
                <div className="execution-tab__step-name">{step.name}</div>
                {step.details && (
                  <div className="execution-tab__step-details">{step.details}</div>
                )}
              </div>
              <div className={`execution-tab__step-badge execution-tab__step-badge--${step.status}`}>
                {step.status}
              </div>
            </div>
            {index < steps.length - 1 && (
              <div className="execution-tab__connector" aria-hidden="true">↓</div>
            )}
          </React.Fragment>
        ))}
      </div>
    </div>
  );
};

export default ExecutionTab;
