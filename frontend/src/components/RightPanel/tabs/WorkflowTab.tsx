import React from 'react';
import { WorkflowStep, StepStatus } from '../../../types';
import './WorkflowTab.css';

interface WorkflowTabProps {
  steps: WorkflowStep[];
}

const STATUS_LABELS: Record<StepStatus, string> = {
  completed: 'Completed',
  running: 'Running',
  failed: 'Failed',
  pending: 'Pending',
};

const WorkflowTab: React.FC<WorkflowTabProps> = ({ steps }) => {
  if (steps.length === 0) {
    return (
      <div className="workflow-tab__empty">
        No workflow data yet. Send a message to see the planner steps.
      </div>
    );
  }

  return (
    <div className="workflow-tab">
      {steps.map((step) => (
        <div key={step.id} className={`workflow-tab__step workflow-tab__step--${step.status}`}>
          <div className="workflow-tab__step-number" aria-hidden="true">
            {step.stepNumber}
          </div>
          <div className="workflow-tab__step-body">
            <div className="workflow-tab__step-title">{step.title}</div>
            {step.description && (
              <div className="workflow-tab__step-desc">{step.description}</div>
            )}
          </div>
          <span
            className={`workflow-tab__step-badge workflow-tab__step-badge--${step.status}`}
            aria-label={`Status: ${STATUS_LABELS[step.status]}`}
          >
            {STATUS_LABELS[step.status]}
          </span>
        </div>
      ))}
    </div>
  );
};

export default WorkflowTab;
