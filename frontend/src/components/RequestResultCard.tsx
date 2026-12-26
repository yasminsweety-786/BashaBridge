import React, { useEffect, useState } from 'react';
import {
  AlertCircle,
  Check,
  CheckCircle2,
  Code2,
  Database,
  Edit3,
  Loader2,
  Send,
  X,
} from 'lucide-react';
import { api, ApiError } from '../api/client';
import type { IntentType, StructuredActionResponse } from '../types/api';
import { ConfidenceMeter } from './ConfidenceMeter';
import { IntentBadge, StatusBadge } from './StatusBadge';

const EDITABLE_FIELDS: Record<IntentType, { key: string; label: string; placeholder: string; required?: boolean }[]> = {
  BOOK_APPOINTMENT: [
    { key: 'date', label: 'Date', placeholder: 'e.g. 2027-01-10 or tomorrow', required: true },
    { key: 'time', label: 'Time', placeholder: 'e.g. 10:00 AM', required: true },
    { key: 'service_or_person', label: 'Service / Person (optional)', placeholder: 'e.g. Dr. Rao, Dental Checkup' },
  ],
  CHECK_ORDER_STATUS: [
    { key: 'order_id', label: 'Order ID', placeholder: 'e.g. ORD-1001', required: true },
  ],
  REGISTER_COMPLAINT: [
    { key: 'complaint_description', label: 'Complaint Description', placeholder: 'Describe the issue clearly', required: true },
    { key: 'order_id', label: 'Order ID (optional)', placeholder: 'e.g. ORD-1001' },
    { key: 'category', label: 'Category (optional)', placeholder: 'delivery_delay, damaged_item, etc.' },
  ],
  UNKNOWN: [],
};

interface RequestResultCardProps {
  request: StructuredActionResponse;
  onUpdated: (updated: StructuredActionResponse) => void;
  titlePrefix?: string;
}

export const RequestResultCard: React.FC<RequestResultCardProps> = ({
  request,
  onUpdated,
  titlePrefix,
}) => {
  const [draftEntities, setDraftEntities] = useState<Record<string, string>>({});
  const [isEditing, setIsEditing] = useState(false);
  const [clarifyText, setClarifyText] = useState('');
  const [showJson, setShowJson] = useState(false);
  const [busy, setBusy] = useState<'confirm' | 'clarify' | 'cancel' | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const initial: Record<string, string> = {};
    const fields = EDITABLE_FIELDS[request.intent] || [];
    for (const f of fields) {
      const val = request.entities[f.key];
      initial[f.key] = val !== undefined && val !== null ? String(val) : '';
    }
    setDraftEntities(initial);
    setError(null);
  }, [request]);

  const fields = EDITABLE_FIELDS[request.intent] || [];
  const isClosed = request.status === 'EXECUTED' || request.status === 'CANCELLED';
  const hasMissingInDraft = fields.some(
    (f) => f.required && !(draftEntities[f.key] || '').trim()
  );
  const canConfirm =
    !isClosed &&
    request.intent !== 'UNKNOWN' &&
    !hasMissingInDraft &&
    (request.status === 'AWAITING_CONFIRMATION' || (isEditing && !hasMissingInDraft));

  const handleConfirm = async () => {
    setBusy('confirm');
    setError(null);
    try {
      const payloadEntities: Record<string, string | null> = {};
      for (const f of fields) {
        payloadEntities[f.key] = (draftEntities[f.key] || '').trim() || null;
      }
      const updated = await api.confirmRequest(request.request_id, {
        entities: payloadEntities,
        idempotencyKey: `confirm-${request.request_id}`,
      });
      setIsEditing(false);
      onUpdated(updated);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to execute action.');
    } finally {
      setBusy(null);
    }
  };

  const handleClarify = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    setBusy('clarify');
    setError(null);
    try {
      const payloadEntities: Record<string, string | null> = {};
      for (const f of fields) {
        if ((draftEntities[f.key] || '').trim()) {
          payloadEntities[f.key] = draftEntities[f.key].trim();
        }
      }
      const updated = await api.clarifyRequest(request.request_id, {
        text: clarifyText.trim() || undefined,
        entities: request.intent !== 'UNKNOWN' ? payloadEntities : undefined,
        sessionId: request.session_id,
      });
      setClarifyText('');
      setIsEditing(false);
      onUpdated(updated);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to apply clarification.');
    } finally {
      setBusy(null);
    }
  };

  const handleCancel = async () => {
    setBusy('cancel');
    setError(null);
    try {
      const updated = await api.cancelRequest(request.request_id, 'Cancelled by user before execution.');
      onUpdated(updated);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to cancel request.');
    } finally {
      setBusy(null);
    }
  };

  const structuredPayload = {
    request_id: request.request_id,
    intent: request.intent,
    entities: request.entities,
    missing_entities: request.missing_entities,
    confidence: request.confidence,
    status: request.status,
    requires_clarification: request.requires_clarification,
    requires_confirmation: request.requires_confirmation,
  };

  return (
    <div className="card p-4 sm:p-5 space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            {titlePrefix && (
              <span className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                {titlePrefix}
              </span>
            )}
            <IntentBadge intent={request.intent} />
            <StatusBadge status={request.status} />
            <span className="text-xs text-slate-500 font-mono">
              ID: {request.request_id.slice(0, 8)}
            </span>
          </div>
          <p className="text-sm text-slate-800">
            <span className="text-slate-500 font-medium">Input:</span> &ldquo;{request.original_input}&rdquo;
          </p>
          {request.context_applied && request.context_note && (
            <p className="text-xs text-indigo-700 font-medium">Context: {request.context_note}</p>
          )}
        </div>

        <button
          type="button"
          onClick={() => setShowJson((v) => !v)}
          className="inline-flex items-center gap-1.5 text-xs font-medium px-2.5 py-1.5 rounded-md border border-slate-200 text-slate-700 hover:bg-slate-50"
        >
          <Code2 className="w-3.5 h-3.5" />
          {showJson ? 'Hide JSON' : 'Structured JSON'}
        </button>
      </div>

      <ConfidenceMeter score={request.confidence} breakdown={request.confidence_breakdown} />

      {request.clarification_prompt && !isClosed && (
        <div className="flex items-start gap-2 p-3 rounded-md bg-amber-50 border border-amber-200 text-xs text-amber-900">
          <AlertCircle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
          <div>
            <span className="font-semibold">Clarification needed: </span>
            {request.clarification_prompt}
          </div>
        </div>
      )}

      {fields.length > 0 && (
        <div className="space-y-2">
          <div className="flex items-center justify-between">
            <h4 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Extracted Entities
            </h4>
            {!isClosed && (
              <button
                type="button"
                onClick={() => setIsEditing((v) => !v)}
                className="inline-flex items-center gap-1 text-xs font-medium text-indigo-700 hover:text-indigo-900"
              >
                <Edit3 className="w-3.5 h-3.5" />
                {isEditing ? 'Done editing' : 'Edit details'}
              </button>
            )}
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
            {fields.map((f) => {
              const isMissing = request.missing_entities.includes(f.key);
              const detail = request.entity_details.find((d) => d.entity_type === f.key);
              return (
                <div
                  key={f.key}
                  className={`p-2.5 rounded-md border ${
                    isMissing
                      ? 'border-amber-300 bg-amber-50/50'
                      : 'border-slate-200 bg-slate-50/50'
                  }`}
                >
                  <label
                    htmlFor={`${request.request_id}-${f.key}`}
                    className="flex items-center justify-between text-[11px] font-medium text-slate-600 mb-1"
                  >
                    <span>
                      {f.label} {f.required && <span className="text-rose-600">*</span>}
                    </span>
                    {detail?.source && detail.source !== 'auto' && (
                      <span className="text-[10px] uppercase tracking-wider text-indigo-600">
                        {detail.source}
                      </span>
                    )}
                  </label>
                  {isEditing || isMissing ? (
                    <input
                      id={`${request.request_id}-${f.key}`}
                      type="text"
                      value={draftEntities[f.key] ?? ''}
                      onChange={(e) =>
                        setDraftEntities((prev) => ({ ...prev, [f.key]: e.target.value }))
                      }
                      placeholder={f.placeholder}
                      disabled={isClosed}
                      className="w-full px-2 py-1 text-xs rounded border border-slate-300 bg-white text-slate-900"
                    />
                  ) : (
                    <div className="text-sm font-medium text-slate-900 break-words">
                      {draftEntities[f.key] || <span className="text-slate-400 font-normal">Not provided</span>}
                    </div>
                  )}
                  {detail && !detail.is_valid && detail.validation_note && (
                    <p className="text-[11px] text-rose-700 mt-1">{detail.validation_note}</p>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Clarification box for missing details or UNKNOWN rephrasing */}
      {!isClosed && (request.requires_clarification || request.intent === 'UNKNOWN') && (
        <form onSubmit={handleClarify} className="flex flex-col sm:flex-row gap-2 pt-1">
          <input
            type="text"
            value={clarifyText}
            onChange={(e) => setClarifyText(e.target.value)}
            placeholder={
              request.intent === 'UNKNOWN'
                ? 'Rephrase request (e.g., Naaku tomorrow 10 AM ki appointment book cheyyali)'
                : 'Add missing details or corrections in Telugu-English...'
            }
            className="flex-1 px-3 py-2 text-xs rounded-md border border-slate-300 bg-white text-slate-900"
          />
          <button
            type="submit"
            disabled={busy !== null}
            className="inline-flex items-center justify-center gap-1.5 px-3 py-2 text-xs font-medium rounded-md bg-slate-900 text-white hover:bg-slate-800 disabled:opacity-50"
          >
            {busy === 'clarify' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Send className="w-3.5 h-3.5" />}
            Update & Validate
          </button>
        </form>
      )}

      {/* Execution Result */}
      {request.execution_result && (
        <div className="rounded-md border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-950 space-y-1.5">
          <div className="flex items-center justify-between gap-2 font-semibold">
            <span className="inline-flex items-center gap-1.5">
              <CheckCircle2 className="w-4 h-4 text-emerald-600" />
              Action Result (SQLite Database)
            </span>
            {Boolean(request.execution_result.is_demo_data || request.execution_result.is_simulated) && (
              <span className="px-2 py-0.5 rounded bg-amber-100 text-amber-900 border border-amber-300 text-[10px] font-bold uppercase tracking-wider">
                {request.execution_result.is_simulated ? 'Local Demo Action' : 'Demo Data'}
              </span>
            )}
          </div>
          <p>{String(request.execution_result.message || '')}</p>
          {Boolean(request.execution_result.disclaimer) && (
            <p className="text-[11px] text-emerald-800 inline-flex items-center gap-1">
              <Database className="w-3 h-3 shrink-0" />
              {String(request.execution_result.disclaimer)}
            </p>
          )}
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 pt-1 font-mono text-[11px]">
            {Object.entries(request.execution_result)
              .filter(
                ([k, v]) =>
                  !['message', 'disclaimer', 'storage', 'is_demo_data', 'is_simulated', 'action', 'available_demo_order_ids'].includes(k) &&
                  v !== null &&
                  v !== undefined
              )
              .map(([k, v]) => (
                <div key={k}>
                  <span className="font-sans text-emerald-800/80 block capitalize">
                    {k.replace(/_/g, ' ')}
                  </span>
                  <span className="font-semibold text-emerald-950">{String(v)}</span>
                </div>
              ))}
          </div>
        </div>
      )}

      {error && (
        <div className="p-2.5 rounded-md bg-rose-50 border border-rose-200 text-xs text-rose-800">
          {error}
        </div>
      )}

      {/* Action buttons */}
      {!isClosed && (
        <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-100">
          <p className="text-[11px] text-slate-500">
            {canConfirm
              ? 'Please review the extracted details and explicitly confirm to execute.'
              : request.intent === 'UNKNOWN'
                ? 'Cannot execute an unsupported request.'
                : 'Confirmation is disabled until all mandatory details are valid.'}
          </p>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleCancel}
              disabled={busy !== null}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-md border border-slate-300 text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              {busy === 'cancel' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <X className="w-3.5 h-3.5" />}
              Cancel
            </button>
            <button
              type="button"
              onClick={handleConfirm}
              disabled={!canConfirm || busy !== null}
              className="inline-flex items-center gap-1.5 px-3.5 py-1.5 text-xs font-semibold rounded-md bg-indigo-700 text-white hover:bg-indigo-800 disabled:opacity-40 disabled:cursor-not-allowed"
            >
              {busy === 'confirm' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Check className="w-3.5 h-3.5" />}
              Confirm & Execute
            </button>
          </div>
        </div>
      )}

      {showJson && (
        <pre className="p-3 rounded-md bg-slate-900 text-slate-100 text-[11px] font-mono overflow-x-auto leading-relaxed">
          {JSON.stringify(structuredPayload, null, 2)}
        </pre>
      )}
    </div>
  );
};
