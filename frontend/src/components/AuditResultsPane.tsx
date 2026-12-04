import { useState } from 'react';
import type { AuditDeliverable, CitationSpan } from '../types/api';

interface AuditResultsPaneProps {
  deliverable: AuditDeliverable | null;
  activeCitation: CitationSpan | null;
  onSelectCitation: (citation: CitationSpan) => void;
}

type ResultTab = 'contradictions' | 'obligations' | 'audit_trail';

export function AuditResultsPane({
  deliverable,
  activeCitation,
  onSelectCitation,
}: AuditResultsPaneProps) {
  const [tab, setTab] = useState<ResultTab>('contradictions');

  function isSelected(cit: CitationSpan): boolean {
    if (!activeCitation) return false;
    return (
      activeCitation.document_id === cit.document_id &&
      activeCitation.span_start === cit.span_start &&
      activeCitation.span_end === cit.span_end
    );
  }

  if (!deliverable) {
    return (
      <div className="audit-pane">
        <div className="empty-state">
          Select an enterprise document packet and click <strong>Run Audit Workflow</strong> to
          extract citation-grounded obligations, cross-document contradictions, and a verified audit
          trail.
        </div>
      </div>
    );
  }

  return (
    <div className="audit-pane" data-testid="audit-results-pane">
      <div className="tabs-bar" role="tablist">
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'contradictions'}
          data-testid="tab-contradictions"
          className={`tab-btn ${tab === 'contradictions' ? 'active' : ''}`}
          onClick={() => setTab('contradictions')}
        >
          Contradictions ({deliverable.contradictions.length})
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'obligations'}
          data-testid="tab-obligations"
          className={`tab-btn ${tab === 'obligations' ? 'active' : ''}`}
          onClick={() => setTab('obligations')}
        >
          Obligations ({deliverable.obligations.length})
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'audit_trail'}
          data-testid="tab-audit-trail"
          className={`tab-btn ${tab === 'audit_trail' ? 'active' : ''}`}
          onClick={() => setTab('audit_trail')}
        >
          Verification &amp; Remediation ({deliverable.remediation_actions.length})
        </button>
      </div>

      <div className="pane-scroll">
        <div className="summary-box">
          <div className="summary-header">
            <strong style={{ fontSize: 13 }}>Executive Audit Summary</strong>
            <div style={{ display: 'flex', gap: 6 }}>
              <span className={`badge badge-${deliverable.overall_risk_level}`}>
                Risk: {deliverable.overall_risk_level}
              </span>
              <span className="badge badge-verified">
                Score: {deliverable.compliance_score}/100
              </span>
            </div>
          </div>
          <p className="finding-desc" style={{ marginBottom: 0 }}>
            {deliverable.executive_summary}
          </p>
        </div>

        {tab === 'contradictions' && (
          <div>
            {deliverable.contradictions.length === 0 ? (
              <div className="empty-state">No cross-document contradictions detected.</div>
            ) : (
              deliverable.contradictions.map((ctr) => (
                <article
                  key={ctr.contradiction_id}
                  className="finding-card"
                  data-testid={`contradiction-card-${ctr.contradiction_id}`}
                >
                  <div className="finding-top">
                    <span className="finding-title">
                      {ctr.contradiction_id}: {ctr.topic}
                    </span>
                    <div style={{ display: 'flex', gap: 6 }}>
                      <span className={`badge badge-${ctr.severity}`}>{ctr.severity}</span>
                      {ctr.verified && <span className="badge badge-verified">VERIFIED</span>}
                    </div>
                  </div>
                  <div className="conflict-values">
                    <span className="val-chip">
                      {ctr.citation_a.document_id}: {ctr.value_a}
                    </span>
                    <span style={{ color: 'var(--critical)', fontWeight: 700 }}>vs</span>
                    <span className="val-chip">
                      {ctr.citation_b.document_id}: {ctr.value_b}
                    </span>
                  </div>
                  <p className="finding-desc">{ctr.description}</p>
                  <div className="citation-row">
                    <button
                      type="button"
                      data-testid={`cite-btn-${ctr.contradiction_id}-a`}
                      className={`cite-btn ${isSelected(ctr.citation_a) ? 'selected' : ''}`}
                      onClick={() => onSelectCitation(ctr.citation_a)}
                    >
                      Cite A: {ctr.citation_a.document_id} [{ctr.citation_a.span_start}..
                      {ctr.citation_a.span_end}]
                    </button>
                    <button
                      type="button"
                      data-testid={`cite-btn-${ctr.contradiction_id}-b`}
                      className={`cite-btn ${isSelected(ctr.citation_b) ? 'selected' : ''}`}
                      onClick={() => onSelectCitation(ctr.citation_b)}
                    >
                      Cite B: {ctr.citation_b.document_id} [{ctr.citation_b.span_start}..
                      {ctr.citation_b.span_end}]
                    </button>
                  </div>
                  <div className="resolution-note">
                    <strong>Recommended Resolution:</strong> {ctr.recommended_resolution}
                  </div>
                </article>
              ))
            )}
          </div>
        )}

        {tab === 'obligations' && (
          <div>
            {deliverable.obligations.map((obl) => (
              <article key={obl.obligation_id} className="finding-card">
                <div className="finding-top">
                  <span className="finding-title">
                    {obl.obligation_id} ({obl.category.replace(/_/g, ' ')})
                  </span>
                  <div style={{ display: 'flex', gap: 6 }}>
                    <span className={`badge badge-${obl.severity}`}>{obl.severity}</span>
                    {obl.verified && <span className="badge badge-verified">VERIFIED</span>}
                  </div>
                </div>
                <p className="finding-desc">{obl.requirement}</p>
                <div style={{ fontSize: 11, color: 'var(--text-light)', marginBottom: 6 }}>
                  Owner: <strong>{obl.owner}</strong>
                  {obl.metric_value ? ` | Control Metric: ${obl.metric_value}` : ''}
                </div>
                <div className="citation-row">
                  <button
                    type="button"
                    className={`cite-btn ${isSelected(obl.citation) ? 'selected' : ''}`}
                    onClick={() => onSelectCitation(obl.citation)}
                  >
                    Inspect Source: {obl.citation.document_id} [{obl.citation.span_start}..
                    {obl.citation.span_end}]
                  </button>
                </div>
              </article>
            ))}
          </div>
        )}

        {tab === 'audit_trail' && (
          <div>
            <div className="finding-card">
              <div className="finding-top">
                <span className="finding-title">Stage 3 Citation Verification Gate</span>
                <span className="badge badge-verified">
                  {(deliverable.verification_report.citation_accuracy * 100).toFixed(1)}% Grounded
                </span>
              </div>
              <p className="finding-desc">{deliverable.verification_report.verifier_notes}</p>
              <div className="telemetry-bar">
                <span className="metric-pill">
                  Checked: <strong>{deliverable.verification_report.total_claims_checked}</strong>
                </span>
                <span className="metric-pill">
                  Verified: <strong>{deliverable.verification_report.verified_claims}</strong>
                </span>
                <span className="metric-pill">
                  Rejected Ungrounded:{' '}
                  <strong>{deliverable.verification_report.rejected_claims_count}</strong>
                </span>
              </div>
            </div>

            {deliverable.remediation_actions.map((act) => (
              <article key={act.action_id} className="finding-card">
                <div className="finding-top">
                  <span className="finding-title">
                    {act.action_id}: {act.title}
                  </span>
                  <span
                    className={`badge ${
                      act.priority === 'P0'
                        ? 'badge-critical'
                        : act.priority === 'P1'
                          ? 'badge-high'
                          : 'badge-low'
                    }`}
                  >
                    {act.priority}
                  </span>
                </div>
                <p className="finding-desc">{act.rationale}</p>
                <div style={{ fontSize: 11, color: 'var(--text-light)' }}>
                  Owner: <strong>{act.owner}</strong>
                </div>
              </article>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
