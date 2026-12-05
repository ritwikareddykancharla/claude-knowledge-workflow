import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { AuditResultsPane } from './components/AuditResultsPane';
import { DocumentViewer } from './components/DocumentViewer';
import { HeaderBar } from './components/HeaderBar';
import { PacketSidebar } from './components/PacketSidebar';
import { PipelineTracker } from './components/PipelineTracker';
import { api } from './lib/api';
import type {
  CitationSpan,
  PacketCreatePayload,
  PacketDetail,
  PacketSummary,
  ProviderConfig,
  ProviderName,
  SSEEventPayload,
  UserOut,
  WorkflowRun,
} from './types/api';

const TOKEN_STORAGE_KEY = 'ckw_jwt_token';
const LAST_WORKFLOW_KEY = 'ckw_last_workflow_id';

export default function App() {
  const [token, setToken] = useState<string | null>(() => localStorage.getItem(TOKEN_STORAGE_KEY));
  const [user, setUser] = useState<UserOut | null>(null);
  const [demoMode, setDemoMode] = useState<boolean>(false);
  const [signedOutManually, setSignedOutManually] = useState<boolean>(false);
  const [authMode, setAuthMode] = useState<'login' | 'register'>('login');
  const [email, setEmail] = useState('analyst@enterprise.demo');
  const [password, setPassword] = useState('EnterpriseClaude2026!');
  const [fullName, setFullName] = useState('');
  const [authError, setAuthError] = useState<string | null>(null);
  const [authLoading, setAuthLoading] = useState(false);

  const [providerConfig, setProviderConfig] = useState<ProviderConfig | null>(null);
  const [selectedProvider, setSelectedProvider] = useState<ProviderName>('anthropic');
  const [promptCaching, setPromptCaching] = useState<boolean>(true);

  const [packets, setPackets] = useState<PacketSummary[]>([]);
  const [selectedPacketId, setSelectedPacketId] = useState<string | null>(null);
  const [packetDetail, setPacketDetail] = useState<PacketDetail | null>(null);

  const [workflows, setWorkflows] = useState<WorkflowRun[]>([]);
  const [activeWorkflow, setActiveWorkflow] = useState<WorkflowRun | null>(null);
  const [liveEvents, setLiveEvents] = useState<SSEEventPayload[]>([]);
  const [streaming, setStreaming] = useState<boolean>(false);
  const [appError, setAppError] = useState<string | null>(null);

  const [activeDocId, setActiveDocId] = useState<string | null>(null);
  const [activeCitation, setActiveCitation] = useState<CitationSpan | null>(null);

  const abortStreamRef = useRef<(() => void) | null>(null);

  const handleLogout = useCallback(() => {
    abortStreamRef.current?.();
    localStorage.removeItem(TOKEN_STORAGE_KEY);
    localStorage.removeItem(LAST_WORKFLOW_KEY);
    setSignedOutManually(true);
    setToken(null);
    setUser(null);
    setActiveWorkflow(null);
    setLiveEvents([]);
  }, []);

  // On static hosting (e.g., GitHub Pages) where FastAPI is unavailable, auto-login seamlessly into Live Interactive Demo Mode
  useEffect(() => {
    if (token || signedOutManually) return;
    let cancelled = false;
    (async () => {
      const probe = await api.checkBackendOrActivateDemo();
      if (cancelled) return;
      if (!probe.backendLive && probe.demoSession) {
        setDemoMode(true);
        setToken(probe.demoSession.access_token);
        setUser(probe.demoSession.user);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [token, signedOutManually]);

  const loadPacketDetail = useCallback(async (jwt: string, packetId: string) => {
    const detail = await api.getPacket(jwt, packetId);
    setPacketDetail(detail);
    setActiveDocId(detail.documents[0]?.doc_id || null);
    setActiveCitation(null);
  }, []);

  const loadPersistedWorkflow = useCallback(
    async (jwt: string, workflowId: string) => {
      const wf = await api.getWorkflow(jwt, workflowId);
      setActiveWorkflow(wf);
      setLiveEvents(wf.events.map((e) => e.payload));
      setSelectedPacketId(wf.packet_id);
      localStorage.setItem(LAST_WORKFLOW_KEY, wf.id);
      await loadPacketDetail(jwt, wf.packet_id);
    },
    [loadPacketDetail],
  );

  useEffect(() => {
    if (!token) return;
    let cancelled = false;

    (async () => {
      try {
        const [me, prov, pkts, runs] = await Promise.all([
          api.getMe(token),
          api.getProviderConfig(token),
          api.listPackets(token),
          api.listWorkflows(token),
        ]);
        if (cancelled) return;
        setUser(me);
        setDemoMode(api.isDemoMode());
        setProviderConfig(prov);
        setSelectedProvider(prov.active_provider === 'bedrock' ? 'bedrock' : 'anthropic');
        setPromptCaching(prov.prompt_caching_enabled);
        setPackets(pkts);
        setWorkflows(runs);

        const lastWfId = localStorage.getItem(LAST_WORKFLOW_KEY);
        if (lastWfId && runs.some((r) => r.id === lastWfId)) {
          await loadPersistedWorkflow(token, lastWfId);
        } else if (api.isDemoMode() && runs.length > 0) {
          await loadPersistedWorkflow(token, runs[0].id);
        } else if (pkts.length > 0) {
          setSelectedPacketId(pkts[0].id);
          await loadPacketDetail(token, pkts[0].id);
        }
      } catch {
        if (!cancelled) {
          handleLogout();
        }
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [token, handleLogout, loadPacketDetail, loadPersistedWorkflow]);

  async function handleAuthSubmit(e: FormEvent) {
    e.preventDefault();
    setAuthError(null);
    setAuthLoading(true);
    try {
      const res =
        authMode === 'login'
          ? await api.login(email, password)
          : await api.register(email, password, fullName || 'Enterprise Analyst');
      localStorage.setItem(TOKEN_STORAGE_KEY, res.access_token);
      setSignedOutManually(false);
      setDemoMode(api.isDemoMode());
      setToken(res.access_token);
      setUser(res.user);
    } catch (err) {
      setAuthError((err as Error).message || 'Authentication failed');
    } finally {
      setAuthLoading(false);
    }
  }

  async function handleSelectProvider(provider: ProviderName) {
    setSelectedProvider(provider);
    if (!token) return;
    try {
      const updated = await api.switchProvider(token, provider, promptCaching);
      setProviderConfig(updated);
    } catch (err) {
      setAppError((err as Error).message);
    }
  }

  async function handleTogglePromptCaching(enabled: boolean) {
    setPromptCaching(enabled);
    if (!token) return;
    try {
      const updated = await api.switchProvider(token, selectedProvider, enabled);
      setProviderConfig(updated);
    } catch (err) {
      setAppError((err as Error).message);
    }
  }

  async function handleSelectPacket(packetId: string) {
    if (!token) return;
    setSelectedPacketId(packetId);
    setAppError(null);
    await loadPacketDetail(token, packetId);
  }

  async function handleCreatePacket(payload: PacketCreatePayload) {
    if (!token) return;
    const created = await api.createPacket(token, payload);
    const updatedList = await api.listPackets(token);
    setPackets(updatedList);
    setSelectedPacketId(created.id);
    setPacketDetail(created);
    setActiveDocId(created.documents[0]?.doc_id || null);
    setActiveCitation(null);
  }

  async function handleRunWorkflow() {
    if (!token || !selectedPacketId) return;
    setAppError(null);
    abortStreamRef.current?.();
    setLiveEvents([]);
    setActiveCitation(null);

    try {
      const created = await api.createWorkflow(
        token,
        selectedPacketId,
        selectedProvider,
        promptCaching,
      );
      setActiveWorkflow(created);
      localStorage.setItem(LAST_WORKFLOW_KEY, created.id);
      setStreaming(true);

      abortStreamRef.current = api.streamWorkflowEvents(
        token,
        created.id,
        (evt) => {
          setLiveEvents((prev) => {
            if (prev.some((existing) => existing.sequence_num === evt.sequence_num)) {
              return prev;
            }
            return [...prev, evt];
          });
        },
        async () => {
          setStreaming(false);
          try {
            const [finalState, refreshedRuns] = await Promise.all([
              api.getWorkflow(token, created.id),
              api.listWorkflows(token),
            ]);
            setActiveWorkflow(finalState);
            setWorkflows(refreshedRuns);
          } catch (err) {
            setAppError((err as Error).message);
          }
        },
        (errMsg) => {
          setStreaming(false);
          setAppError(errMsg);
        },
      );
    } catch (err) {
      setStreaming(false);
      setAppError((err as Error).message || 'Failed to start workflow');
    }
  }

  function handleSelectCitation(citation: CitationSpan) {
    setActiveCitation(citation);
    setActiveDocId(citation.document_id);
  }

  if (!token || !user) {
    return (
      <main className="auth-screen">
        <div className="auth-card">
          <div className="auth-kicker">Enterprise Knowledge &amp; Workflow Platform</div>
          <h1 className="auth-title">Claude Audit Studio</h1>
          <p className="auth-subtitle">
            Sign in with JWT authentication to analyze multi-document SOP, Vendor MSA, and Runbook
            packets across Anthropic API and AWS Bedrock with verbatim citation verification.
          </p>

          {authError && <div className="error-banner">{authError}</div>}

          <form onSubmit={handleAuthSubmit}>
            {authMode === 'register' && (
              <div className="form-field">
                <label htmlFor="auth-name">Full Name</label>
                <input
                  id="auth-name"
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  placeholder="Principal Compliance Engineer"
                  required
                />
              </div>
            )}
            <div className="form-field">
              <label htmlFor="auth-email">Enterprise Email</label>
              <input
                id="auth-email"
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
              />
            </div>
            <div className="form-field">
              <label htmlFor="auth-password">Password</label>
              <input
                id="auth-password"
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
              />
            </div>

            <div style={{ display: 'flex', gap: 8, marginTop: 18 }}>
              <button
                type="submit"
                className="btn btn-primary"
                data-testid="auth-submit-btn"
                disabled={authLoading}
                style={{ flex: 1 }}
              >
                {authLoading
                  ? 'Authenticating...'
                  : authMode === 'login'
                    ? 'Sign In'
                    : 'Create Account'}
              </button>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => setAuthMode(authMode === 'login' ? 'register' : 'login')}
              >
                {authMode === 'login' ? 'Register' : 'Back to Login'}
              </button>
            </div>
          </form>
        </div>
      </main>
    );
  }

  return (
    <div className="app-shell">
      <HeaderBar
        user={user}
        providerConfig={providerConfig}
        selectedProvider={selectedProvider}
        promptCaching={promptCaching}
        demoMode={demoMode}
        onSelectProvider={handleSelectProvider}
        onTogglePromptCaching={handleTogglePromptCaching}
        onLogout={handleLogout}
      />

      <div className="workspace">
        <PacketSidebar
          packets={packets}
          selectedPacketId={selectedPacketId}
          workflows={workflows}
          activeWorkflowId={activeWorkflow?.id || null}
          onSelectPacket={handleSelectPacket}
          onSelectWorkflow={(wfId) => loadPersistedWorkflow(token, wfId)}
          onCreatePacket={handleCreatePacket}
        />

        <main className="main-column">
          <div className="action-strip">
            <div className="action-strip-info">
              <h1>{packetDetail?.title || 'Select an Enterprise Packet'}</h1>
              <p>
                {packetDetail?.description ||
                  'Choose a preloaded SOP + MSA + Runbook packet or upload your own.'}
              </p>
            </div>
            <button
              type="button"
              className="btn btn-primary"
              data-testid="run-workflow-btn"
              disabled={!selectedPacketId || streaming}
              onClick={handleRunWorkflow}
            >
              {streaming ? 'Streaming Pipeline...' : 'Run Audit Workflow'}
            </button>
          </div>

          {appError && (
            <div className="error-banner" style={{ margin: '10px 18px 0' }}>
              {appError}
            </div>
          )}

          <PipelineTracker
            workflow={activeWorkflow}
            liveEvents={liveEvents}
            streaming={streaming}
          />

          <div className="split-pane">
            <AuditResultsPane
              deliverable={activeWorkflow?.deliverable || null}
              activeCitation={activeCitation}
              onSelectCitation={handleSelectCitation}
            />
            <DocumentViewer
              documents={packetDetail?.documents || []}
              activeDocId={activeDocId}
              activeCitation={activeCitation}
              onSelectDoc={(docId) => setActiveDocId(docId)}
            />
          </div>
        </main>
      </div>
    </div>
  );
}
