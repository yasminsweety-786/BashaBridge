import React, { useEffect, useState } from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  ClipboardList,
  Loader2,
  RefreshCw,
  XCircle,
} from 'lucide-react';
import { api, ApiError } from '../api/client';
import type { DashboardStatsResponse } from '../types/api';
import { EmptyState } from '../components/EmptyState';
import { IntentBadge, StatusBadge } from '../components/StatusBadge';
import type { NavSection } from '../components/Layout';

interface DashboardProps {
  onNavigate: (section: NavSection) => void;
}

export const Dashboard: React.FC<DashboardProps> = ({ onNavigate }) => {
  const [stats, setStats] = useState<DashboardStatsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await api.getDashboardStats();
      setStats(data);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to load dashboard statistics.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const intentChartData = stats
    ? Object.entries(stats.intent_distribution).map(([intent, count]) => ({
        intent: intent.replace(/_/g, ' '),
        count,
      }))
    : [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">Dashboard</h2>
          <p className="text-sm text-slate-600 mt-0.5">
            Live summary computed directly from SQLite database records.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={load}
            disabled={loading}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-md border border-slate-300 bg-white text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
          <button
            type="button"
            onClick={() => onNavigate('assistant')}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-md bg-indigo-700 text-white hover:bg-indigo-800"
          >
            Open Voice Assistant
            <ArrowRight className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      {error && (
        <div className="p-3 rounded-md bg-rose-50 border border-rose-200 text-sm text-rose-800">
          {error}
        </div>
      )}

      {loading && !stats ? (
        <div className="card p-10 flex items-center justify-center gap-2 text-sm text-slate-600">
          <Loader2 className="w-4 h-4 animate-spin" />
          Loading dashboard data...
        </div>
      ) : stats ? (
        <>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <div className="card p-4">
              <div className="flex items-center justify-between text-xs font-medium text-slate-500">
                <span>Total Processed</span>
                <ClipboardList className="w-4 h-4 text-slate-400" />
              </div>
              <div className="text-2xl font-bold text-slate-900 mt-2 font-mono">
                {stats.total_requests}
              </div>
              <p className="text-[11px] text-slate-500 mt-1">
                {stats.awaiting_confirmation} awaiting confirmation
              </p>
            </div>

            <div className="card p-4">
              <div className="flex items-center justify-between text-xs font-medium text-slate-500">
                <span>Executed Actions</span>
                <CheckCircle2 className="w-4 h-4 text-emerald-600" />
              </div>
              <div className="text-2xl font-bold text-emerald-700 mt-2 font-mono">
                {stats.executed_requests}
              </div>
              <p className="text-[11px] text-slate-500 mt-1">
                Confirmed and persisted in SQLite
              </p>
            </div>

            <div className="card p-4">
              <div className="flex items-center justify-between text-xs font-medium text-slate-500">
                <span>Needs Clarification</span>
                <AlertTriangle className="w-4 h-4 text-amber-600" />
              </div>
              <div className="text-2xl font-bold text-amber-700 mt-2 font-mono">
                {stats.needs_clarification}
              </div>
              <p className="text-[11px] text-slate-500 mt-1">
                {stats.unknown_requests} unknown/unsupported
              </p>
            </div>

            <div className="card p-4">
              <div className="flex items-center justify-between text-xs font-medium text-slate-500">
                <span>Failed Requests</span>
                <XCircle className="w-4 h-4 text-rose-600" />
              </div>
              <div className="text-2xl font-bold text-rose-700 mt-2 font-mono">
                {stats.failed_requests}
              </div>
              <p className="text-[11px] text-slate-500 mt-1">
                {stats.cancelled_requests} cancelled by user
              </p>
            </div>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            <div className="card p-5 lg:col-span-2">
              <h3 className="text-sm font-semibold text-slate-900">Intent Distribution</h3>
              <p className="text-xs text-slate-500 mt-0.5 mb-4">
                Count of processed requests grouped by detected intent.
              </p>
              {stats.total_requests === 0 ? (
                <EmptyState
                  title="No requests yet"
                  description="Submit a Telugu-English voice or text instruction to see real intent counts."
                  action={
                    <button
                      type="button"
                      onClick={() => onNavigate('assistant')}
                      className="px-3 py-1.5 text-xs font-medium rounded-md bg-indigo-700 text-white hover:bg-indigo-800"
                    >
                      Try Voice Assistant
                    </button>
                  }
                />
              ) : (
                <div className="h-60 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={intentChartData} margin={{ top: 8, right: 12, left: -12, bottom: 8 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                      <XAxis dataKey="intent" tick={{ fontSize: 11, fill: '#475569' }} />
                      <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: '#475569' }} />
                      <Tooltip />
                      <Bar dataKey="count" fill="#4f46e5" radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </div>

            <div className="card p-5 space-y-3">
              <h3 className="text-sm font-semibold text-slate-900">Status Breakdown</h3>
              <p className="text-xs text-slate-500">Current lifecycle state of stored requests.</p>
              {Object.keys(stats.status_distribution).length === 0 ? (
                <p className="text-xs text-slate-500 py-6 text-center">No status records yet.</p>
              ) : (
                <ul className="space-y-2.5 pt-1">
                  {Object.entries(stats.status_distribution).map(([st, cnt]) => {
                    const pct = stats.total_requests > 0 ? (cnt / stats.total_requests) * 100 : 0;
                    return (
                      <li key={st} className="space-y-1">
                        <div className="flex items-center justify-between text-xs">
                          <span className="font-medium text-slate-700">{st.replace(/_/g, ' ')}</span>
                          <span className="font-mono text-slate-900">{cnt}</span>
                        </div>
                        <div className="h-1.5 w-full bg-slate-100 rounded-full overflow-hidden">
                          <div className="h-full bg-indigo-600" style={{ width: `${pct}%` }} />
                        </div>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
          </div>

          <div className="card p-5">
            <div className="flex items-center justify-between mb-3">
              <div>
                <h3 className="text-sm font-semibold text-slate-900">Recent Activity</h3>
                <p className="text-xs text-slate-500">Most recent processed instructions.</p>
              </div>
              <button
                type="button"
                onClick={() => onNavigate('history')}
                className="text-xs font-medium text-indigo-700 hover:text-indigo-900"
              >
                View full history
              </button>
            </div>

            {stats.recent_activity.length === 0 ? (
              <EmptyState
                title="No recent activity"
                description="Once you process text or voice requests, they will appear here automatically."
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-50 border-y border-slate-200 text-slate-600">
                    <tr>
                      <th className="py-2 px-3 font-semibold">Input</th>
                      <th className="py-2 px-3 font-semibold">Intent</th>
                      <th className="py-2 px-3 font-semibold">Confidence</th>
                      <th className="py-2 px-3 font-semibold">Status</th>
                      <th className="py-2 px-3 font-semibold">Timestamp</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {stats.recent_activity.map((item) => (
                      <tr key={item.request_id} className="hover:bg-slate-50">
                        <td className="py-2.5 px-3 max-w-xs truncate text-slate-900">
                          {item.original_input}
                        </td>
                        <td className="py-2.5 px-3">
                          <IntentBadge intent={item.intent} />
                        </td>
                        <td className="py-2.5 px-3 font-mono text-slate-700">
                          {item.confidence.toFixed(2)}
                        </td>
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
            )}
          </div>
        </>
      ) : null}
    </div>
  );
};
