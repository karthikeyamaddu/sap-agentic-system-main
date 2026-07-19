# Enterprise SAP AI Copilot — Frontend

A clean, professional React + TypeScript frontend for the Enterprise Multi-Agent SAP AI Copilot system.

---

## Tech Stack

| Technology | Version | Purpose |
|---|---|---|
| React | 18 | UI framework |
| Vite | 6 | Build tool & dev server |
| TypeScript | 5 | Type safety |
| React Router | 6 | Client-side routing |
| Axios | 1.x | HTTP client (ready for backend) |
| react-markdown | 9.x | Markdown rendering |
| remark-gfm | 4.x | GitHub-flavored markdown (tables, code) |
| Plain CSS | — | Styling (no framework) |

---

## Installation

```bash
# 1. Navigate to the frontend directory
cd frontend

# 2. Install dependencies
npm install

# 3. Start the dev server
npm run dev
```

The app will be available at **http://localhost:5173**

---

## Project Structure

```
frontend/
├── public/
├── src/
│   ├── components/
│   │   ├── ChatInput/          # Message input with auto-grow textarea
│   │   ├── ChatWindow/         # Message list with auto-scroll
│   │   ├── Header/             # Top bar with provider, model, status
│   │   ├── LoadingSpinner/     # Reusable spinner
│   │   ├── MessageBubble/      # User & assistant message bubbles
│   │   ├── RightPanel/         # Collapsible analytics panel
│   │   │   └── tabs/
│   │   │       ├── ExecutionTab.tsx   # Agent pipeline visualization
│   │   │       ├── LLMUsageTab.tsx    # Token usage stats
│   │   │       ├── SAPCallsTab.tsx    # OData call details
│   │   │       └── WorkflowTab.tsx    # Planner steps
│   │   ├── Sidebar/            # Navigation & chat history
│   │   └── TypingIndicator/    # Animated "thinking" indicator
│   ├── pages/
│   │   ├── ChatPage/           # Main chat interface
│   │   └── SettingsPage/       # LLM configuration page
│   ├── services/
│   │   └── mockApi.ts          # All mock API responses (replace with real calls)
│   ├── styles/
│   │   └── globals.css         # CSS variables, reset, typography
│   ├── types/
│   │   └── index.ts            # Shared TypeScript types
│   ├── App.tsx                 # Router + lazy loading
│   └── main.tsx                # React entry point
├── index.html
├── .env                        # Environment variables
├── package.json
├── tsconfig.json
└── vite.config.ts
```

---

## Features

### Chat Interface
- Multi-conversation sidebar with history
- Auto-scrolling message list
- Typing indicator while waiting for response
- Markdown rendering (headings, bold, italic, links)
- Code blocks with syntax highlighting styling
- Table rendering (GFM)
- Copy response button with visual confirmation
- Suggestion prompts on empty chat
- Shift+Enter for newline, Enter to send
- Clear conversation button

### Analytics Right Panel (Collapsible)
| Tab | Content |
|---|---|
| **Execution** | Agent pipeline: Supervisor → Planner → SAP Agent → Formatter with status badges |
| **Workflow** | Numbered planner steps with descriptions and status |
| **SAP Calls** | OData endpoint, HTTP method, status code, latency, rows returned, expandable JSON |
| **LLM Usage** | Summary totals + per-call: provider, model, prompt/completion/total tokens, latency |

### Settings Page
- Provider dropdown (OpenAI, Anthropic, Google Gemini, Azure OpenAI)
- Model text input with datalist suggestions
- Temperature slider (0–2)
- Top P slider (0–1)
- Max Tokens number input
- Save with "Settings saved" confirmation

---

## Connecting to the Backend

All mock API functions are in [`src/services/mockApi.ts`](src/services/mockApi.ts).

To connect the real backend, replace each mock function body with an Axios call:

```typescript
// Before (mock)
export async function sendMessage(userMessage: string): Promise<ChatResponse> {
  await delay(1800);
  return { message: mockAssistantMsg, ... };
}

// After (real backend)
export async function sendMessage(userMessage: string, conversationId?: string): Promise<ChatResponse> {
  const response = await apiClient.post('/api/chat', {
    message: userMessage,
    conversation_id: conversationId,
  });
  return response.data;
}
```

Set the backend URL in `.env`:

```env
VITE_API_BASE_URL=http://localhost:8000
```

The `apiClient` Axios instance is already configured and exported from `mockApi.ts`.

---

## Environment Variables

| Variable | Default | Description |
|---|---|---|
| `VITE_API_BASE_URL` | `http://localhost:8000` | Backend API base URL |

---

## Scripts

| Command | Description |
|---|---|
| `npm run dev` | Start development server |
| `npm run build` | Build for production |
| `npm run preview` | Preview production build locally |
| `npm run lint` | Run ESLint |

---

## Design Tokens

All design values live in CSS variables in [`src/styles/globals.css`](src/styles/globals.css):

```css
--accent: #2563eb        /* Primary blue */
--bg-page: #f4f6f8       /* Light gray background */
--bg-card: #ffffff       /* White cards */
--bg-sidebar: #1e293b    /* Dark sidebar */
--radius: 8px            /* Border radius */
--font-sans: 'Inter'     /* UI font */
--font-mono: 'Fira Code' /* Code font */
```
