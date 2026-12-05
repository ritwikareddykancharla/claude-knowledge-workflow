import type {
  PacketCreatePayload,
  PacketDetail,
  PacketSummary,
  ProviderConfig,
  ProviderName,
  SSEEventPayload,
  TokenResponse,
  UserOut,
  WorkflowRun,
} from '../types/api';
import { DEMO_TOKEN, demoStore } from './demoEngine';

const API_BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined) || '/api/v1';

class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

let demoModeActive = false;

function isJsonResponse(resp: Response): boolean {
  const ct = resp.headers.get('content-type') || '';
  return ct.toLowerCase().includes('application/json');
}

async function detectBackendReachable(): Promise<boolean> {
  const healthUrl = API_BASE.endsWith('/api/v1')
    ? API_BASE.replace(/\/api\/v1$/, '/health')
    : '/health';
  try {
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), 1600);
    const resp = await fetch(healthUrl, { signal: controller.signal });
    window.clearTimeout(timer);
    if (resp.ok && isJsonResponse(resp)) {
      demoModeActive = false;
      return true;
    }
  } catch {
    // Backend unavailable (e.g., static GitHub Pages host)
  }
  demoModeActive = true;
  return false;
}

async function requestJson<T>(
  path: string,
  options: RequestInit = {},
  token?: string | null,
  fallback?: () => T,
): Promise<T> {
  if ((demoModeActive || token === DEMO_TOKEN) && fallback) {
    demoModeActive = true;
    return fallback();
  }

  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...((options.headers as Record<string, string>) || {}),
  };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  try {
    const resp = await fetch(`${API_BASE}${path}`, {
      ...options,
      headers,
    });

    if (resp.ok && isJsonResponse(resp)) {
      demoModeActive = false;
      return (await resp.json()) as T;
    }

    // Preserve real FastAPI JSON errors (e.g., 401/400/422)
    if (isJsonResponse(resp)) {
      let detail = `Request failed (${resp.status})`;
      try {
        const errBody = (await resp.json()) as { detail?: string };
        if (errBody.detail) detail = errBody.detail;
      } catch {
        // ignore parse errors
      }
      throw new ApiError(detail, resp.status);
    }

    // Non-JSON response (GitHub Pages 404/405 HTML page) -> activate Demo Mode
    if (fallback) {
      demoModeActive = true;
      return fallback();
    }
    throw new ApiError(`Request failed (${resp.status})`, resp.status);
  } catch (err) {
    if (err instanceof ApiError) {
      throw err;
    }
    if (fallback) {
      demoModeActive = true;
      return fallback();
    }
    throw err;
  }
}

export const api = {
  isDemoMode(): boolean {
    return demoModeActive;
  },

  async checkBackendOrActivateDemo(): Promise<{ backendLive: boolean; demoSession?: TokenResponse }> {
    const live = await detectBackendReachable();
    if (!live) {
      return { backendLive: false, demoSession: demoStore.login() };
    }
    return { backendLive: true };
  },

  login(email: string, password: string): Promise<TokenResponse> {
    return requestJson<TokenResponse>(
      '/auth/login',
      {
        method: 'POST',
        body: JSON.stringify({ email, password }),
      },
      null,
      () => demoStore.login(email),
    );
  },

  register(email: string, password: string, full_name: string): Promise<TokenResponse> {
    return requestJson<TokenResponse>(
      '/auth/register',
      {
        method: 'POST',
        body: JSON.stringify({ email, password, full_name }),
      },
      null,
      () => demoStore.login(email, full_name),
    );
  },

  getMe(token: string): Promise<UserOut> {
    return requestJson<UserOut>('/auth/me', {}, token, () => demoStore.login().user);
  },

  listPackets(token: string): Promise<PacketSummary[]> {
    return requestJson<PacketSummary[]>('/packets', {}, token, () => demoStore.listPackets());
  },

  getPacket(token: string, packetId: string): Promise<PacketDetail> {
    return requestJson<PacketDetail>(
      `/packets/${encodeURIComponent(packetId)}`,
      {},
      token,
      () => demoStore.getPacket(packetId),
    );
  },

  createPacket(token: string, payload: PacketCreatePayload): Promise<PacketDetail> {
    return requestJson<PacketDetail>(
      '/packets',
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
      token,
      () => demoStore.createPacket(payload),
    );
  },

  getProviderConfig(token: string): Promise<ProviderConfig> {
    return requestJson<ProviderConfig>(
      '/providers',
      {},
      token,
      () => ({ ...demoStore.providerConfig }),
    );
  },

  switchProvider(
    token: string,
    provider: ProviderName,
    prompt_caching_enabled?: boolean,
  ): Promise<ProviderConfig> {
    return requestJson<ProviderConfig>(
      '/providers/active',
      {
        method: 'PUT',
        body: JSON.stringify({ provider, prompt_caching_enabled }),
      },
      token,
      () => demoStore.switchProvider(provider, prompt_caching_enabled),
    );
  },

  createWorkflow(
    token: string,
    packet_id: string,
    provider: ProviderName,
    prompt_caching_enabled: boolean,
  ): Promise<WorkflowRun> {
    return requestJson<WorkflowRun>(
      '/workflows',
      {
        method: 'POST',
        body: JSON.stringify({ packet_id, provider, prompt_caching_enabled }),
      },
      token,
      () => demoStore.createWorkflow(packet_id, provider, prompt_caching_enabled),
    );
  },

  listWorkflows(token: string): Promise<WorkflowRun[]> {
    return requestJson<WorkflowRun[]>('/workflows?limit=20', {}, token, () =>
      demoStore.listWorkflows(),
    );
  },

  getWorkflow(token: string, workflowId: string): Promise<WorkflowRun> {
    return requestJson<WorkflowRun>(
      `/workflows/${encodeURIComponent(workflowId)}`,
      {},
      token,
      () => demoStore.getWorkflow(workflowId),
    );
  },

  streamWorkflowEvents(
    token: string,
    workflowId: string,
    onEvent: (evt: SSEEventPayload) => void,
    onDone: () => void,
    onError: (err: string) => void,
  ): () => void {
    if (demoModeActive || token === DEMO_TOKEN) {
      return demoStore.streamWorkflow(workflowId, onEvent, onDone);
    }

    const controller = new AbortController();

    (async () => {
      try {
        const resp = await fetch(`${API_BASE}/workflows/${encodeURIComponent(workflowId)}/stream`, {
          method: 'GET',
          headers: {
            Authorization: `Bearer ${token}`,
            Accept: 'text/event-stream',
          },
          signal: controller.signal,
        });

        if (!resp.ok || !resp.body) {
          onError(`SSE stream failed with HTTP ${resp.status}`);
          return;
        }

        const reader = resp.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';

        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });

          const blocks = buffer.split('\n\n');
          buffer = blocks.pop() || '';

          for (const block of blocks) {
            const lines = block.split('\n');
            let dataLine = '';
            for (const line of lines) {
              if (line.startsWith('data: ')) {
                dataLine = line.slice(6);
              }
            }
            if (!dataLine) continue;
            const parsed = JSON.parse(dataLine) as SSEEventPayload;
            onEvent(parsed);
            if (parsed.event_type === 'workflow_completed' || parsed.event_type === 'error') {
              onDone();
              return;
            }
          }
        }
        onDone();
      } catch (err) {
        if ((err as Error).name === 'AbortError') return;
        onError((err as Error).message || 'SSE connection interrupted');
      }
    })();

    return () => controller.abort();
  },
};
