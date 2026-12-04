import { useEffect, useRef } from 'react';
import type { CitationSpan, PacketDocument } from '../types/api';

interface DocumentViewerProps {
  documents: PacketDocument[];
  activeDocId: string | null;
  activeCitation: CitationSpan | null;
  onSelectDoc: (docId: string) => void;
}

export function DocumentViewer({
  documents,
  activeDocId,
  activeCitation,
  onSelectDoc,
}: DocumentViewerProps) {
  const highlightRef = useRef<HTMLElement | null>(null);

  const currentDoc =
    documents.find((d) => d.doc_id === activeDocId) || (documents.length > 0 ? documents[0] : null);

  const hasHighlight =
    currentDoc !== null &&
    activeCitation !== null &&
    activeCitation.document_id === currentDoc.doc_id &&
    activeCitation.span_start >= 0 &&
    activeCitation.span_end <= currentDoc.content.length &&
    activeCitation.span_end > activeCitation.span_start;

  useEffect(() => {
    if (hasHighlight && highlightRef.current) {
      highlightRef.current.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
  }, [hasHighlight, activeCitation]);

  if (!currentDoc) {
    return (
      <div className="doc-pane">
        <div className="empty-state">Select a packet to inspect its source documents.</div>
      </div>
    );
  }

  const content = currentDoc.content;
  const before = hasHighlight && activeCitation ? content.slice(0, activeCitation.span_start) : content;
  const highlighted =
    hasHighlight && activeCitation
      ? content.slice(activeCitation.span_start, activeCitation.span_end)
      : '';
  const after = hasHighlight && activeCitation ? content.slice(activeCitation.span_end) : '';

  return (
    <div className="doc-pane" data-testid="document-viewer">
      <div className="doc-header">
        <div className="doc-tabs" role="tablist">
          {documents.map((doc) => (
            <button
              key={doc.doc_id}
              type="button"
              role="tab"
              aria-selected={doc.doc_id === currentDoc.doc_id}
              data-testid={`doc-tab-${doc.doc_id}`}
              className={`tab-btn ${doc.doc_id === currentDoc.doc_id ? 'active' : ''}`}
              onClick={() => onSelectDoc(doc.doc_id)}
            >
              {doc.doc_id} ({doc.doc_type.toUpperCase()})
            </button>
          ))}
        </div>
        {hasHighlight && activeCitation && (
          <span className="badge badge-verified" data-testid="active-span-badge">
            Span [{activeCitation.span_start}..{activeCitation.span_end}]
          </span>
        )}
      </div>

      <div className="doc-content" data-testid="document-content">
        {hasHighlight ? (
          <>
            <span>{before}</span>
            <mark ref={highlightRef} className="span-highlight" data-testid="highlighted-span">
              {highlighted}
            </mark>
            <span>{after}</span>
          </>
        ) : (
          content
        )}
      </div>

      <div className="doc-meta-bar">
        <span>
          {currentDoc.title} (v{currentDoc.version})
        </span>
        <span>
          {currentDoc.char_count} chars | sha256:{currentDoc.sha256.slice(0, 12)}
        </span>
      </div>
    </div>
  );
}
