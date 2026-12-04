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

const API_BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined) || '/api/v1';

class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

async function requestJson<T>(
  path: string,
  options: RequestInit = {},
  token?: string | null,
): Promise<T> {
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...((options.headers as Record<string, string>) || {}),
  };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  const resp = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });
  if (!resp.ok) {
    let detail = `Request failed (${resp.status})`;
    try {
      const errBody = (await resp.json()) as { detail?: string };
      if (errBody.detail) detail = errBody.detail;
    } catch {
      // ignore parse errors
    }
    throw new ApiError(detail, resp.status);
  }
  return (await resp.json()) as T;
}

export const api = {
  login(email: string, password: string): Promise<TokenResponse> {
    return requestJson<TokenResponse>('/auth/login', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    });
  },

  register(email: string, password: string, full_name: string): Promise<TokenResponse> {
    return requestJson<TokenResponse>('/auth/register', {
      method: 'POST',
      body: JSON.stringify({ email, password, full_name }),
    });
  },

  getMe(token: string): Promise<UserOut> {
    return requestJson<UserOut>('/auth/me', {}, token);
  },

  listPackets(token: string): Promise<PacketSummary[]> {
    return requestJson<PacketSummary[]>('/packets', {}, token);
  },

  getPacket(token: string, packetId: string): Promise<PacketDetail> {
    return requestJson<PacketDetail>(`/packets/${encodeURIComponent(packetId)}`, {}, token);
  },

  createPacket(token: string, payload: PacketCreatePayload): Promise<PacketDetail> {
    return requestJson<PacketDetail>(
      '/packets',
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
      token,
    );
  },

  getProviderConfig(token: string): Promise<ProviderConfig> {
    return requestJson<ProviderConfig>('/providers', {}, token);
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
    );
  },

  listWorkflows(token: string): Promise<WorkflowRun[]> {
    return requestJson<WorkflowRun[]>('/workflows?limit=20', {}, token);
  },

  getWorkflow(token: string, workflowId: string): Promise<WorkflowRun> {
    return requestJson<WorkflowRun>(`/workflows/${encodeURIComponent(workflowId)}`, {}, token);
  },

  streamWorkflowEvents(
    token: string,
    workflowId: string,
    onEvent: (evt: SSEEventPayload) => void,
    onDone: () => void,
    onError: (err: string) => void,
  ): () => void {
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
