import React, { useEffect, useState } from 'react';
import { Agent } from '../../types';
import { getAgents } from '../../services/api';
import './AgentsPage.css';
import LoadingSpinner from '../../components/LoadingSpinner/LoadingSpinner';

const AgentsPage: React.FC = () => {
  const [agents, setAgents] = useState<Agent[]>([]);
  const [isLoading, setIsLoading] = useState(true);

  useEffect(() => {
    getAgents().then((data) => {
      setAgents(data);
      setIsLoading(false);
    });
  }, []);

  return (
    <div className="agents-page">
      <div className="agents-page__content">
        <h1 className="agents-page__title">Agent Directory</h1>
        <p className="agents-page__subtitle">
          View the capabilities, tools, and prompts of all active agents in the system.
        </p>

        {isLoading ? (
          <LoadingSpinner size="lg" label="Loading agents..." />
        ) : (
          <div className="agents-grid">
            {agents.map((agent) => (
              <div key={agent.id} className="agent-card">
                <div className="agent-card__header">
                  <div className="agent-card__icon">🤖</div>
                  <h2 className="agent-card__name">{agent.name}</h2>
                </div>
                
                <div className="agent-card__body">
                  <div className="agent-card__section">
                    <h3 className="agent-card__section-title">Description</h3>
                    <p className="agent-card__description">{agent.description}</p>
                  </div>

                  {agent.tools.length > 0 && (
                    <div className="agent-card__section">
                      <h3 className="agent-card__section-title">Tools</h3>
                      <div className="agent-card__tools">
                        {agent.tools.map(tool => (
                          <span key={tool} className="agent-card__tool-badge">{tool}</span>
                        ))}
                      </div>
                    </div>
                  )}

                  {agent.prompt && (
                    <div className="agent-card__section">
                      <h3 className="agent-card__section-title">System Prompt</h3>
                      <div className="agent-card__prompt-box">
                        {agent.prompt}
                      </div>
                    </div>
                  )}

                  {agent.model && (
                    <div className="agent-card__section">
                      <h3 className="agent-card__section-title">Model</h3>
                      <span className="agent-card__model-badge">{agent.model}</span>
                    </div>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};

export default AgentsPage;
