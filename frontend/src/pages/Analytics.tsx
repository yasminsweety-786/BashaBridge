import React, { useEffect, useState } from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { Info, Loader2, RefreshCw } from 'lucide-react';
import { api, ApiError } from '../api/client';
import type { AnalyticsResponse, AppointmentRecord, ComplaintRecord } from '../types/api';
import { EmptyState } from '../components/EmptyState';

const PIE_COLORS = ['#059669', '#dc2626', '#64748b', '#d97706'];

export const Analytics: React.FC = () => {
  const [data, setData] = useState<AnalyticsResponse | null>(null);
  const [appointments, setAppointments] = useState<AppointmentRecord[]>([]);
  const [complaints, setComplaints] = useState<ComplaintRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const [a, apts, cmps] = await Promise.all([
        api.getAnalytics(),
        api.getAppointments(),
        api.getComplaints(),
      ]);
      setData(a);
      setAppointments(apts.items);
      setComplaints(cmps.items);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to load analytics.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const intentData = data
    ? Object.entries(data.by_intent).map(([k, v]) => ({
        name: k.replace(/_/g, ' '),
        count: v,
        avgConfidence: data.avg_confidence_by_intent[k] ?? 0,
      }))
    : [];

  const outcomeData = data
    ? [
        { name: 'Executed', value: data.action_outcomes.executed || 0 },
        { name: 'Failed', value: data.action_outcomes.failed || 0 },
        { name: 'Cancelled', value: data.action_outcomes.cancelled || 0 },
        { name: 'Pending', value: data.action_outcomes.pending_action || 0 },
      ].filter((d) => d.value > 0)
    : [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">Analytics</h2>
          <p className="text-sm text-slate-600 mt-0.5">
            Operational statistics derived from actual SQLite records. No fabricated accuracy metrics are shown.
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

      {error && (
        <div className="p-3 rounded-md bg-rose-50 border border-rose-200 text-xs text-rose-800">
          {error}
        </div>
      )}

      {loading && !data ? (
        <div className="card p-10 flex items-center justify-center gap-2 text-sm text-slate-600">
          <Loader2 className="w-4 h-4 animate-spin" />
          Computing analytics...
        </div>
      ) : data ? (
        <>
          <div className="flex items-start gap-2 p-3 rounded-md bg-slate-100 border border-slate-200 text-xs text-slate-700">
            <Info className="w-4 h-4 text-slate-500 shrink-0 mt-0.5" />
            <div>
              <strong>Evaluation Status:</strong> {data.evaluation_status}{' '}
              Use <code className="font-mono">evaluation/evaluate.py</code> once your 1-hour annotated Telugu-English speech dataset is collected.
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <div className="card p-4">
              <div className="text-xs font-medium text-slate-500">Clarification Frequency</div>
              <div className="text-2xl font-bold text-slate-900 mt-1 font-mono">
                {data.clarification_rate !== null
                  ? `${(data.clarification_rate * 100).toFixed(1)}%`
                  : 'N/A'}
              </div>
              <div className="text-[11px] text-slate-500 mt-1">
                {data.clarification_count} of {data.total_requests} requests
              </div>
            </div>
            <div className="card p-4">
              <div className="text-xs font-medium text-slate-500">Avg Processing Time</div>
              <div className="text-2xl font-bold text-slate-900 mt-1 font-mono">
                {data.avg_processing_time_ms !== null ? `${data.avg_processing_time_ms.toFixed(1)} ms` : 'N/A'}
              </div>
              <div className="text-[11px] text-slate-500 mt-1">
                Min {data.min_processing_time_ms?.toFixed(1) ?? '—'} · Max {data.max_processing_time_ms?.toFixed(1) ?? '—'} ms
              </div>
            </div>
            <div className="card p-4">
              <div className="text-xs font-medium text-slate-500">Saved Appointments</div>
              <div className="text-2xl font-bold text-indigo-700 mt-1 font-mono">
                {data.appointments_count}
              </div>
              <div className="text-[11px] text-slate-500 mt-1">Stored in local SQLite</div>
            </div>
            <div className="card p-4">
              <div className="text-xs font-medium text-slate-500">Saved Complaints</div>
              <div className="text-2xl font-bold text-amber-700 mt-1 font-mono">
                {data.complaints_count}
              </div>
              <div className="text-[11px] text-slate-500 mt-1">Stored in local SQLite</div>
            </div>
          </div>

          {data.total_requests === 0 ? (
            <EmptyState
              title="Not enough data for charts yet"
              description="Process some Telugu-English text or audio requests to populate real analytics charts."
            />
          ) : (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
              <div className="card p-5">
                <h3 className="text-sm font-semibold text-slate-900">Requests by Intent</h3>
                <p className="text-xs text-slate-500 mb-4">Volume across supported intents and UNKNOWN.</p>
                <div className="h-60 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={intentData} margin={{ top: 8, right: 12, left: -12, bottom: 8 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                      <XAxis dataKey="name" tick={{ fontSize: 10, fill: '#475569' }} />
                      <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: '#475569' }} />
                      <Tooltip />
                      <Bar dataKey="count" fill="#4f46e5" radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </div>

              <div className="card p-5">
                <h3 className="text-sm font-semibold text-slate-900">Action Outcomes</h3>
                <p className="text-xs text-slate-500 mb-4">
                  Text: {data.by_input_type.text || 0} · Audio: {data.by_input_type.audio || 0}
                </p>
                <div className="h-60 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <PieChart>
                      <Pie data={outcomeData} dataKey="value" nameKey="name" outerRadius={80} label>
                        {outcomeData.map((_, idx) => (
                          <Cell key={idx} fill={PIE_COLORS[idx % PIE_COLORS.length]} />
                        ))}
                      </Pie>
                      <Tooltip />
                    </PieChart>
                  </ResponsiveContainer>
                </div>
              </div>
            </div>
          )}

          {/* Real persisted Appointments & Complaints */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <div className="card p-5">
              <h3 className="text-sm font-semibold text-slate-900 mb-2">Booked Appointments (SQLite)</h3>
              {appointments.length === 0 ? (
                <p className="text-xs text-slate-500 py-4">No appointments booked yet.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-xs text-left">
                    <thead className="bg-slate-50 border-y border-slate-200 text-slate-600">
                      <tr>
                        <th className="py-1.5 px-2 font-semibold">ID</th>
                        <th className="py-1.5 px-2 font-semibold">Date</th>
                        <th className="py-1.5 px-2 font-semibold">Time</th>
                        <th className="py-1.5 px-2 font-semibold">Service / Person</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {appointments.map((a) => (
                        <tr key={a.id}>
                          <td className="py-2 px-2 font-mono">{a.id}</td>
                          <td className="py-2 px-2">{a.appointment_date}</td>
                          <td className="py-2 px-2">{a.appointment_time}</td>
                          <td className="py-2 px-2">{a.service_or_person || '—'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>

            <div className="card p-5">
              <h3 className="text-sm font-semibold text-slate-900 mb-2">Registered Complaints (SQLite)</h3>
              {complaints.length === 0 ? (
                <p className="text-xs text-slate-500 py-4">No complaints registered yet.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-xs text-left">
                    <thead className="bg-slate-50 border-y border-slate-200 text-slate-600">
                      <tr>
                        <th className="py-1.5 px-2 font-semibold">Ticket</th>
                        <th className="py-1.5 px-2 font-semibold">Category</th>
                        <th className="py-1.5 px-2 font-semibold">Description</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {complaints.map((c) => (
                        <tr key={c.id}>
                          <td className="py-2 px-2 font-mono">{c.ticket_number}</td>
                          <td className="py-2 px-2">{c.category}</td>
                          <td className="py-2 px-2 max-w-[200px] truncate">{c.complaint_description}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>

          <p className="text-[11px] text-slate-500">{data.confidence_disclaimer}</p>
        </>
      ) : null}
    </div>
  );
};
