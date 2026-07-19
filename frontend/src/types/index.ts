// ─── Message Types ───────────────────────────────────────────────────────────

export type MessageRole = 'user' | 'assistant';

export interface Message {
  id: string;
  role: MessageRole;
  content: string;
  timestamp: Date;
}

// ─── Conversation ─────────────────────────────────────────────────────────────

export interface Conversation {
  id: string;
  title: string;
  messages: Message[];
  createdAt: Date;
  updatedAt: Date;
}

// ─── Execution Trace ──────────────────────────────────────────────────────────

export type StepStatus = 'completed' | 'running' | 'failed' | 'pending';

export interface ExecutionStep {
  id: string;
  name: string;
  status: StepStatus;
  startedAt?: Date;
  completedAt?: Date;
  details?: string;
}

// ─── Workflow ─────────────────────────────────────────────────────────────────

export interface WorkflowStep {
  id: string;
  stepNumber: number;
  title: string;
  status: StepStatus;
  description?: string;
}

// ─── SAP Calls ────────────────────────────────────────────────────────────────

export interface SAPCall {
  id: string;
  endpoint: string;
  method: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  statusCode: number;
  latencyMs: number;
  rowsReturned: number;
  requestBody?: object;
  responseBody?: object;
}

// ─── LLM Usage ────────────────────────────────────────────────────────────────

export interface LLMUsageRecord {
  id: string;
  provider: string;
  model: string;
  promptTokens: number;
  completionTokens: number;
  totalTokens: number;
  latencyMs: number;
}

export interface LLMCallTrace {
  id: string;
  provider: string;
  model: string;
  systemPrompt: string;
  userPrompt: string;
  response: string;
  promptTokens: number;
  completionTokens: number;
  latencyMs: number;
  timestamp: number;
}

// ─── Agents ───────────────────────────────────────────────────────────────────

export interface Agent {
  id: string;
  name: string;
  description?: string;
  tools: string[];
  prompt?: string;
  model?: string;
}

// ─── Settings ─────────────────────────────────────────────────────────────────

export type LLMProvider = string;

export interface Settings {
  provider: LLMProvider;
  model: string;
  temperature: number;
  topP: number;
  maxTokens: number;
}

// ─── Chat Response ────────────────────────────────────────────────────────────

export interface ChatResponse {
  message: Message;
  executionSteps: ExecutionStep[];
  workflowSteps: WorkflowStep[];
  sapCalls: SAPCall[];
  llmCalls: LLMCallTrace[];
  llmUsage: LLMUsageRecord[];
  conversationId?: string;
}

// ─── Connection Status ────────────────────────────────────────────────────────

export type ConnectionStatus = 'connected' | 'disconnected' | 'connecting';

export interface ProviderInfo {
  provider: LLMProvider;
  model: string;
  status: ConnectionStatus;
}
