import { useState, type FormEvent } from 'react';
import type {
  DocumentUploadItem,
  PacketCreatePayload,
  PacketSummary,
  WorkflowRun,
} from '../types/api';

interface PacketSidebarProps {
  packets: PacketSummary[];
  selectedPacketId: string | null;
  workflows: WorkflowRun[];
  activeWorkflowId: string | null;
  onSelectPacket: (packetId: string) => void;
  onSelectWorkflow: (workflowId: string) => void;
  onCreatePacket: (payload: PacketCreatePayload) => Promise<void>;
}

const DEFAULT_DOCS: DocumentUploadItem[] = [
  {
    doc_id: 'SOP-NEW-01',
    title: 'Internal Security & Compliance SOP',
    doc_type: 'sop',
    version: '1.0',
    content:
      'STANDARD OPERATING PROCEDURE SOP-NEW-01\n' +
      'SecOps must notify the CISO within 4 hours of initial detection of any security incident.\n' +
      'All immutable audit logs must be retained for at least 7 years.\n',
  },
  {
    doc_id: 'MSA-NEW-01',
    title: 'Vendor Master Services Agreement',
    doc_type: 'msa',
    version: '1.0',
    content:
      'MASTER SERVICES AGREEMENT MSA-NEW-01\n' +
      'Vendor will notify Customer of a confirmed data breach within 72 hours after internal triage.\n' +
      'Vendor will retain operational audit logs for 90 days before archival purge.\n',
  },
];

export function PacketSidebar({
  packets,
  selectedPacketId,
  workflows,
  activeWorkflowId,
  onSelectPacket,
  onSelectWorkflow,
  onCreatePacket,
}: PacketSidebarProps) {
  const [modalOpen, setModalOpen] = useState(false);
  const [title, setTitle] = useState('Custom Vendor Compliance Audit Packet');
  const [domain, setDomain] = useState('enterprise_compliance');
  const [description, setDescription] = useState(
    'Multi-document packet combining internal SOP and vendor MSA for contradiction verification.',
  );
  const [docs, setDocs] = useState<DocumentUploadItem[]>(DEFAULT_DOCS);
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  function addDocRow() {
    const idx = docs.length + 1;
    setDocs([
      ...docs,
      {
        doc_id: `RBK-NEW-0${idx}`,
        title: `Operational Runbook #${idx}`,
        doc_type: 'runbook',
        version: '1.0',
        content:
          'OPERATIONAL RUNBOOK\n' +
          'Platform Operations executes regional failover targeting a service restoration RTO of 8 hours.\n',
      },
    ]);
  }

  function updateDoc(index: number, patch: Partial<DocumentUploadItem>) {
    setDocs((prev) => prev.map((d, i) => (i === index ? { ...d, ...patch } : d)));
  }

  function removeDoc(index: number) {
    if (docs.length <= 1) return;
    setDocs((prev) => prev.filter((_, i) => i !== index));
  }

  async function handleFileImport(index: number, file: File | null) {
    if (!file) return;
    const text = await file.text();
    updateDoc(index, {
      title: file.name.replace(/\.[^.]+$/, ''),
      content: text,
    });
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setFormError(null);
    setSubmitting(true);
    try {
      await onCreatePacket({ title, domain, description, documents: docs });
      setModalOpen(false);
    } catch (err) {
      setFormError((err as Error).message || 'Failed to upload packet');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <aside className="sidebar">
      <div className="sidebar-section-header">
        <h2>Document Packets ({packets.length})</h2>
        <button
          type="button"
          className="btn btn-secondary"
          data-testid="open-upload-modal"
          onClick={() => setModalOpen(true)}
          style={{ padding: '5px 9px', fontSize: '11px' }}
        >
          + Upload Packet
        </button>
      </div>

      <div className="packet-list">
        {packets.map((pkt) => (
          <button
            key={pkt.id}
            type="button"
            data-testid={`packet-item-${pkt.id}`}
            className={`packet-card ${pkt.id === selectedPacketId ? 'selected' : ''}`}
            onClick={() => onSelectPacket(pkt.id)}
          >
            <div className="packet-card-title">{pkt.title}</div>
            <div className="packet-card-meta">
              <span className="domain-chip">{pkt.domain.replace(/_/g, ' ')}</span>
              <span>
                {pkt.document_count} docs | {(pkt.total_chars / 1000).toFixed(1)}k chars
              </span>
            </div>
          </button>
        ))}
      </div>

      <div className="sidebar-section-header" style={{ borderTop: '1px solid var(--border)' }}>
        <h2>Persisted Runs ({workflows.length})</h2>
      </div>
      <div className="runs-history">
        {workflows.length === 0 ? (
          <div style={{ fontSize: 11, color: 'var(--text-light)', padding: '6px 8px' }}>
            No workflow runs recorded yet.
          </div>
        ) : (
          workflows.map((wf) => (
            <button
              key={wf.id}
              type="button"
              className={`run-item ${wf.id === activeWorkflowId ? 'active' : ''}`}
              onClick={() => onSelectWorkflow(wf.id)}
            >
              <span>
                {wf.provider.toUpperCase()} | {wf.id.slice(0, 8)}
              </span>
              <span>{wf.status}</span>
            </button>
          ))
        )}
      </div>

      {modalOpen && (
        <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="Upload Packet">
          <div className="modal-card">
            <div className="modal-header">
              <h2>Upload Multi-Document Enterprise Packet</h2>
              <button type="button" className="btn btn-secondary" onClick={() => setModalOpen(false)}>
                Close
              </button>
            </div>
            {formError && <div className="error-banner">{formError}</div>}
            <form onSubmit={handleSubmit}>
              <div className="form-field">
                <label htmlFor="pkt-title">Packet Title</label>
                <input
                  id="pkt-title"
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  required
                />
              </div>
              <div className="form-field">
                <label htmlFor="pkt-domain">Compliance Domain</label>
                <input
                  id="pkt-domain"
                  value={domain}
                  onChange={(e) => setDomain(e.target.value)}
                  required
                />
              </div>
              <div className="form-field">
                <label htmlFor="pkt-desc">Description</label>
                <input
                  id="pkt-desc"
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                />
              </div>

              {docs.map((doc, idx) => (
                <div key={idx} className="doc-editor-box">
                  <div className="doc-editor-grid">
                    <div className="form-field" style={{ marginBottom: 0 }}>
                      <label>Doc ID</label>
                      <input
                        value={doc.doc_id}
                        onChange={(e) => updateDoc(idx, { doc_id: e.target.value })}
                        required
                      />
                    </div>
                    <div className="form-field" style={{ marginBottom: 0 }}>
                      <label>Document Title</label>
                      <input
                        value={doc.title}
                        onChange={(e) => updateDoc(idx, { title: e.target.value })}
                        required
                      />
                    </div>
                    <div className="form-field" style={{ marginBottom: 0 }}>
                      <label>Type</label>
                      <select
                        value={doc.doc_type}
                        onChange={(e) =>
                          updateDoc(idx, {
                            doc_type: e.target.value as DocumentUploadItem['doc_type'],
                          })
                        }
                      >
                        <option value="sop">SOP</option>
                        <option value="msa">Vendor MSA</option>
                        <option value="runbook">Runbook</option>
                        <option value="dpa">DPA</option>
                        <option value="sla">SLA</option>
                        <option value="policy">Policy</option>
                      </select>
                    </div>
                  </div>
                  <div className="form-field" style={{ marginBottom: 6 }}>
                    <label>Content (or import .txt / .md file)</label>
                    <input
                      type="file"
                      accept=".txt,.md,.json"
                      onChange={(e) => handleFileImport(idx, e.target.files?.[0] || null)}
                      style={{ marginBottom: 6, fontSize: 11 }}
                    />
                    <textarea
                      rows={4}
                      value={doc.content}
                      onChange={(e) => updateDoc(idx, { content: e.target.value })}
                      required
                    />
                  </div>
                  {docs.length > 1 && (
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() => removeDoc(idx)}
                      style={{ padding: '4px 8px', fontSize: 11 }}
                    >
                      Remove Document
                    </button>
                  )}
                </div>
              ))}

              <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 14 }}>
                <button type="button" className="btn btn-secondary" onClick={addDocRow}>
                  + Add Document
                </button>
                <button type="submit" className="btn btn-primary" disabled={submitting}>
                  {submitting ? 'Uploading...' : 'Create Packet'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </aside>
  );
}
