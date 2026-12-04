import type { SSEEventPayload, WorkflowRun, WorkflowStage } from '../types/api';

interface PipelineTrackerProps {
  workflow: WorkflowRun | null;
  liveEvents: SSEEventPayload[];
  streaming: boolean;
}

const STAGES: { key: WorkflowStage; label: string; desc: string }[] = [
  { key: 'retrieval', label: '1. Retrieval', desc: 'Chunking & cache key' },
  { key: 'synthesis', label: '2. Synthesis', desc: 'Obligations & conflicts' },
  { key: 'verification', label: '3. Verification', desc: 'Verbatim span gate' },
  { key: 'output', label: '4. Output', desc: 'Persisted audit trail' },
];

const STAGE_ORDER: Record<WorkflowStage, number> = {
  retrieval: 0,
  synthesis: 1,
  verification: 2,
  output: 3,
};

export function PipelineTracker({ workflow, liveEvents, streaming }: PipelineTrackerProps) {
  const latestEvt = liveEvents.length > 0 ? liveEvents[liveEvents.length - 1] : null;
  const activeStage: WorkflowStage | null = latestEvt?.stage || workflow?.current_stage || null;
  const isCompleted = workflow?.status === 'completed' || latestEvt?.event_type === 'workflow_completed';
  const isFailed = workflow?.status === 'failed' || latestEvt?.event_type === 'error';

  function getStageState(stageKey: WorkflowStage): 'idle' | 'active' | 'done' | 'error' {
    if (!activeStage) return 'idle';
    if (isCompleted) return 'done';
    const currentIdx = STAGE_ORDER[activeStage];
    const idx = STAGE_ORDER[stageKey];
    if (isFailed && idx === currentIdx) return 'error';
    if (idx < currentIdx) return 'done';
    if (idx === currentIdx) return 'active';
    return 'idle';
  }

  const cacheHitPct = workflow ? (workflow.usage.cache_hit_ratio * 100).toFixed(1) : '0.0';
  const verifiedPct = workflow?.deliverable
    ? (workflow.deliverable.verified_citation_rate * 100).toFixed(1)
    : '--';

  return (
    <section className="pipeline-panel" data-testid="pipeline-tracker">
      <div className="stage-stepper">
        {STAGES.map((stage) => {
          const st = getStageState(stage.key);
          const timing = workflow?.stage_timings_ms?.[stage.key];
          return (
            <div
              key={stage.key}
              data-testid={`stage-${stage.key}`}
              data-state={st}
              className={`stage-card ${st !== 'idle' ? st : ''}`}
            >
              <div className="stage-head">
                <span>{stage.label}</span>
                <span className="stage-timing">
                  {timing !== undefined ? `${timing.toFixed(1)}ms` : st.toUpperCase()}
                </span>
              </div>
              <div className="stage-desc">{stage.desc}</div>
            </div>
          );
        })}
      </div>

      <div className="telemetry-bar">
        <span className="metric-pill">
          Status: <strong>{streaming ? 'STREAMING SSE' : (workflow?.status || 'READY').toUpperCase()}</strong>
        </span>
        <span className="metric-pill">
          Provider: <strong>{(workflow?.provider || 'anthropic').toUpperCase()}</strong>
        </span>
        <span className="metric-pill">
          Prompt Cache Hit: <strong>{cacheHitPct}%</strong>
        </span>
        <span className="metric-pill">
          Citation Grounding: <strong>{verifiedPct}%</strong>
        </span>
        <span className="metric-pill">
          Token Cost:{' '}
          <strong>
            ${workflow ? workflow.usage.estimated_cost_usd.toFixed(5) : '0.00000'}
          </strong>
        </span>
        <span className="metric-pill">
          Latency: <strong>{workflow ? `${workflow.latency_ms.toFixed(1)}ms` : '--'}</strong>
        </span>
      </div>

      {liveEvents.length > 0 && (
        <div className="sse-log" data-testid="sse-event-log">
          {liveEvents.map((evt) => (
            <div key={evt.sequence_num} className="sse-line">
              <span style={{ color: '#64748b' }}>#{String(evt.sequence_num).padStart(2, '0')}</span>
              <span className="sse-type">{evt.event_type}</span>
              <span className="sse-stage">[{evt.stage}]</span>
              <span>{evt.message}</span>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
