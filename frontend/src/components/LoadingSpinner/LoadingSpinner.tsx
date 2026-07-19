import React from 'react';
import './LoadingSpinner.css';

interface LoadingSpinnerProps {
  size?: 'sm' | 'md' | 'lg';
  label?: string;
}

const LoadingSpinner: React.FC<LoadingSpinnerProps> = ({ size = 'md', label }) => (
  <div className={`loading-spinner loading-spinner--${size}`} role="status" aria-label={label || 'Loading'}>
    <div className="loading-spinner__circle" aria-hidden="true" />
    {label && <span className="loading-spinner__label">{label}</span>}
  </div>
);

export default LoadingSpinner;
