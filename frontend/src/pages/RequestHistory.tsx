import React, { useEffect, useState } from 'react';
import { Loader2, RefreshCw, X } from 'lucide-react';
import { api, ApiError } from '../api/client';
import type { StructuredActionResponse } from '../types/api';
import { EmptyState } from '../components/EmptyState';
import { IntentBadge, StatusBadge } from '../components/StatusBadge';
import { ConfidenceMeter } from '../components/ConfidenceMeter';

export const RequestHistory: React.FC = () => {
  const [items, setItems] = useState<StructuredActionResponse[]>([]);
  const [total, setTotal] = useState(0);
  const [intentFilter, setIntentFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<StructuredActionResponse | null>(null);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const resp = await api.listRequests({
        limit: 100,
        intent: intentFilter || undefined,
        status: statusFilter || undefined,
      });
      setItems(resp.items);
      setTotal(resp.total);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to load request history.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [intentFilter, statusFilter]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">Request History</h2>
          <p className="text-sm text-slate-600 mt-0.5">
            Stored requests from SQLite ({total} matching record{total === 1 ? '' : 's'}). Click a row to inspect full details.
          </p>
        </div>

        <button
          type="button"
          onClick={load}
          disabled={loading}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-md border border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
          Refresh
        </button>
      </div>

      {/* Filters */}
      <div className="card p-3 flex flex-wrap items-center gap-3 text-xs">
        <label className="flex items-center gap-2">
          <span className="font-medium text-slate-600">Intent:</span>
          <select
            value={intentFilter}
            onChange={(e) => setIntentFilter(e.target.value)}
            className="px-2.5 py-1.5 rounded border border-slate-300 bg-white"
          >
            <option value="">All intents</option>
            <option value="BOOK_APPOINTMENT">BOOK_APPOINTMENT</option>
            <option value="CHECK_ORDER_STATUS">CHECK_ORDER_STATUS</option>
            <option value="REGISTER_COMPLAINT">REGISTER_COMPLAINT</option>
            <option value="UNKNOWN">UNKNOWN</option>
          </select>
        </label>

        <label className="flex items-center gap-2">
          <span className="font-medium text-slate-600">Status:</span>
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="px-2.5 py-1.5 rounded border border-slate-300 bg-white"
          >
            <option value="">All statuses</option>
            <option value="EXECUTED">EXECUTED</option>
            <option value="AWAITING_CONFIRMATION">AWAITING_CONFIRMATION</option>
            <option value="NEEDS_CLARIFICATION">NEEDS_CLARIFICATION</option>
            <option value="UNKNOWN">UNKNOWN</option>
            <option value="CANCELLED">CANCELLED</option>
            <option value="FAILED">FAILED</option>
          </select>
        </label>
      </div>

      {error && (
        <div className="p-3 rounded-md bg-rose-50 border border-rose-200 text-xs text-rose-800">
          {error}
        </div>
      )}

      {loading && items.length === 0 ? (
        <div className="card p-10 flex items-center justify-center gap-2 text-sm text-slate-600">
          <Loader2 className="w-4 h-4 animate-spin" />
          Loading request history...
        </div>
      ) : items.length === 0 ? (
        <EmptyState
          title="No requests found"
          description="Try clearing the filters or submit a request in the Voice Assistant."
        />
      ) : (
        <div className="card overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="bg-slate-50 border-b border-slate-200 text-slate-600">
                <tr>
                  <th className="py-2.5 px-3 font-semibold">Input / Source</th>
                  <th className="py-2.5 px-3 font-semibold">Intent</th>
                  <th className="py-2.5 px-3 font-semibold">Extracted Entities</th>
                  <th className="py-2.5 px-3 font-semibold">Confidence</th>
                  <th className="py-2.5 px-3 font-semibold">Status</th>
                  <th className="py-2.5 px-3 font-semibold">Created</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {items.map((item) => (
                  <tr
                    key={item.request_id}
                    onClick={() => setSelected(item)}
                    className="hover:bg-indigo-50/40 cursor-pointer"
                  >
                    <td className="py-2.5 px-3 max-w-xs">
                      <div className="font-medium text-slate-900 truncate">{item.original_input}</div>
                      <div className="text-[11px] text-slate-500 uppercase font-mono">
                        {item.input_type}
                        {item.recognized_transcription ? ' · transcribed' : ''}
                      </div>
                    </td>
                    <td className="py-2.5 px-3">
                      <IntentBadge intent={item.intent} />
                    </td>
                    <td className="py-2.5 px-3 font-mono text-[11px] text-slate-700 max-w-xs truncate">
                      {Object.keys(item.entities).length > 0
                        ? Object.entries(item.entities)
                            .map(([k, v]) => `${k}=${v}`)
                            .join(', ')
                        : '—'}
                    </td>
                    <td className="py-2.5 px-3 font-mono text-slate-800">{item.confidence.toFixed(2)}</td>
                    <td className="py-2.5 px-3">
                      <StatusBadge status={item.status} />
                    </td>
                    <td className="py-2.5 px-3 text-slate-500 whitespace-nowrap">
                      {new Date(item.created_at).toLocaleString()}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Inspection Modal */}
      {selected && (
        <div
          className="fixed inset-0 z-50 bg-slate-900/40 flex items-center justify-center p-4"
          role="dialog"
          aria-modal="true"
          aria-label="Request inspection details"
        >
          <div className="bg-white rounded-lg border border-slate-200 shadow-xl w-full max-w-2xl max-h-[85vh] overflow-y-auto p-5 space-y-4">
            <div className="flex items-start justify-between gap-2 border-b border-slate-200 pb-3">
              <div>
                <h3 className="text-sm font-bold text-slate-900">Request Details</h3>
                <p className="text-xs font-mono text-slate-500">{selected.request_id}</p>
              </div>
              <button
                type="button"
                onClick={() => setSelected(null)}
                aria-label="Close modal"
                className="p-1.5 rounded hover:bg-slate-100 text-slate-500"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="flex flex-wrap gap-2 items-center">
              <IntentBadge intent={selected.intent} />
              <StatusBadge status={selected.status} />
              <span className="text-xs text-slate-500 font-mono">
                Session: {selected.session_id}
              </span>
              {selected.processing_time_ms !== null && (
                <span className="text-xs text-slate-500 font-mono">
                  {selected.processing_time_ms.toFixed(1)} ms
                </span>
              )}
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
              <div className="p-3 rounded bg-slate-50 border border-slate-200">
                <div className="text-slate-500 font-medium mb-1">Original Input</div>
                <div className="text-slate-900">{selected.original_input}</div>
              </div>
              <div className="p-3 rounded bg-slate-50 border border-slate-200">
                <div className="text-slate-500 font-medium mb-1">Recognized Transcription</div>
                <div className="text-slate-900">{selected.recognized_transcription ?? 'N/A (text input)'}</div>
              </div>
              <div className="p-3 rounded bg-slate-50 border border-slate-200 sm:col-span-2">
                <div className="text-slate-500 font-medium mb-1">Normalized Text</div>
                <div className="font-mono text-slate-800">{selected.normalized_text ?? '—'}</div>
              </div>
            </div>

            <ConfidenceMeter score={selected.confidence} breakdown={selected.confidence_breakdown} />

            <div>
              <h4 className="text-xs font-semibold text-slate-700 mb-1">Full Stored JSON</h4>
              <pre className="p-3 rounded-md bg-slate-900 text-slate-100 text-[11px] font-mono overflow-x-auto max-h-72">
                {JSON.stringify(selected, null, 2)}
              </pre>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
