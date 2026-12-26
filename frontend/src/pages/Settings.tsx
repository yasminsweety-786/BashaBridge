import React, { useEffect, useState } from 'react';
import { Database, RefreshCw, Save, ShieldCheck } from 'lucide-react';
import { api, ApiError, getApiBaseUrl, setApiBaseUrl } from '../api/client';
import type { DemoOrderRecord, HealthResponse } from '../types/api';

interface SettingsProps {
  health: HealthResponse | null;
  onRefreshHealth: () => Promise<void>;
}

export const Settings: React.FC<SettingsProps> = ({ health, onRefreshHealth }) => {
  const [apiUrl, setApiUrl] = useState(getApiBaseUrl());
  const [savedMsg, setSavedMsg] = useState<string | null>(null);
  const [orders, setOrders] = useState<DemoOrderRecord[]>([]);
  const [ordersDisclaimer, setOrdersDisclaimer] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [loadingStt, setLoadingStt] = useState(false);
  const [sttActionMsg, setSttActionMsg] = useState<string | null>(null);
  const [integrations, setIntegrations] = useState<
    {
      service_key: string;
      display_name: string;
      provider_name: string;
      status: 'CONNECTED' | 'NOT_CONNECTED' | 'ERROR';
      configured_env_vars: string[];
      missing_env_vars: string[];
      detail: string;
    }[]
  >([]);
  const [integrationsNote, setIntegrationsNote] = useState('');

  const loadIntegrations = async () => {
    try {
      const resp = await api.getIntegrationsStatus();
      setIntegrations(resp.integrations);
      setIntegrationsNote(resp.note);
    } catch {
      // ignore if offline
    }
  };

  const handleLoadStt = async () => {
    setLoadingStt(true);
    setSttActionMsg(null);
    setError(null);
    try {
      const res = await api.loadSttModel();
      setSttActionMsg(`${res.model_name}: ${res.detail}`);
      await onRefreshHealth();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to load speech model.');
      await onRefreshHealth();
    } finally {
      setLoadingStt(false);
    }
  };

  const loadOrders = async () => {
    setError(null);
    try {
      const resp = await api.getDemoOrders();
      setOrders(resp.orders);
      setOrdersDisclaimer(resp.disclaimer);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not fetch sample demo orders.');
    }
  };

  useEffect(() => {
    void loadOrders();
    void loadIntegrations();
  }, []);

  const handleSaveApiUrl = (e: React.FormEvent) => {
    e.preventDefault();
    setApiBaseUrl(apiUrl);
    setSavedMsg('API base URL saved in localStorage.');
    void onRefreshHealth();
    void loadOrders();
    window.setTimeout(() => setSavedMsg(null), 3000);
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">Settings &amp; Diagnostics</h2>
          <p className="text-sm text-slate-600 mt-0.5">
            Inspect active backend configuration, speech model readiness, thresholds, and demo order records.
          </p>
        </div>
        <button
          type="button"
          onClick={() => {
            void onRefreshHealth();
            void loadOrders();
          }}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-md border border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          Recheck Status
        </button>
      </div>

      {/* API endpoint config */}
      <form onSubmit={handleSaveApiUrl} className="card p-5 space-y-3">
        <h3 className="text-sm font-semibold text-slate-900">Backend API Connection</h3>
        <p className="text-xs text-slate-500">
          Leave blank to use the Vite dev proxy (<code className="font-mono">/api</code> → <code className="font-mono">http://127.0.0.1:8000</code>), or enter an explicit backend URL.
        </p>
        <div className="flex flex-col sm:flex-row gap-2">
          <input
            type="text"
            value={apiUrl}
            onChange={(e) => setApiUrl(e.target.value)}
            placeholder="http://127.0.0.1:8000"
            className="flex-1 px-3 py-2 text-xs font-mono rounded-md border border-slate-300 bg-white"
          />
          <button
            type="submit"
            className="inline-flex items-center justify-center gap-1.5 px-3.5 py-2 text-xs font-semibold rounded-md bg-indigo-700 text-white hover:bg-indigo-800"
          >
            <Save className="w-3.5 h-3.5" />
            Save URL
          </button>
        </div>
        {savedMsg && <p className="text-xs text-emerald-700 font-medium">{savedMsg}</p>}
      </form>

      {/* Server diagnostics */}
      {health ? (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <div className="card p-5 space-y-3 text-xs">
            <h3 className="text-sm font-semibold text-slate-900">System &amp; Speech Model Status</h3>
            <dl className="divide-y divide-slate-100">
              <div className="py-2 flex justify-between gap-4">
                <dt className="text-slate-500">Language Pair</dt>
                <dd className="text-slate-900 font-medium text-right">{health.supported_language_pair}</dd>
              </div>
              <div className="py-2 flex justify-between gap-4">
                <dt className="text-slate-500">Database (SQLite)</dt>
                <dd className={`font-semibold ${health.database_connected ? 'text-emerald-700' : 'text-rose-700'}`}>
                  {health.database_connected ? 'Connected' : 'Disconnected'}
                </dd>
              </div>
              <div className="py-2 flex justify-between gap-4">
                <dt className="text-slate-500">Intent Classifier</dt>
                <dd className="font-mono text-slate-800">{health.intent_classifier_type}</dd>
              </div>
              <div className="py-2 flex justify-between gap-4">
                <dt className="text-slate-500">STT Provider</dt>
                <dd className="font-mono text-slate-800">{health.stt_provider}</dd>
              </div>
              <div className="py-2 flex justify-between gap-4">
                <dt className="text-slate-500">STT Model</dt>
                <dd className="font-mono text-slate-800">{health.stt_model_name}</dd>
              </div>
              <div className="py-2 flex justify-between gap-4">
                <dt className="text-slate-500">STT Ready</dt>
                <dd className={`font-semibold ${health.stt_available ? 'text-emerald-700' : 'text-amber-700'}`}>
                  {health.stt_available ? 'Yes' : 'No'}
                </dd>
              </div>
              <div className="py-2">
                <dt className="text-slate-500 mb-0.5">STT Status Detail</dt>
                <dd className="text-slate-700">{health.stt_status_detail}</dd>
              </div>
              <div className="py-2 space-y-1.5">
                <button
                  type="button"
                  onClick={() => void handleLoadStt()}
                  disabled={loadingStt}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-md bg-indigo-700 text-white hover:bg-indigo-800 disabled:opacity-50"
                >
                  <RefreshCw className={`w-3.5 h-3.5 ${loadingStt ? 'animate-spin' : ''}`} />
                  {loadingStt ? 'Loading Speech Model...' : 'Load Speech Model'}
                </button>
                {sttActionMsg && <p className="text-[11px] text-emerald-700 font-medium">{sttActionMsg}</p>}
              </div>
              <div className="py-2 flex justify-between gap-4">
                <dt className="text-slate-500">ffmpeg / soundfile</dt>
                <dd className="font-mono text-slate-800">
                  {health.ffmpeg_available ? 'ffmpeg: yes' : 'ffmpeg: no'} ·{' '}
                  {health.soundfile_available ? 'soundfile: yes' : 'soundfile: no'}
                </dd>
              </div>
            </dl>
          </div>

          <div className="card p-5 space-y-3 text-xs">
            <h3 className="text-sm font-semibold text-slate-900">Active Thresholds &amp; Limits (from .env)</h3>
            <dl className="divide-y divide-slate-100">
              {Object.entries(health.thresholds).map(([k, v]) => (
                <div key={k} className="py-2 flex justify-between gap-4">
                  <dt className="font-mono text-slate-600">{k}</dt>
                  <dd className="font-mono font-semibold text-slate-900">{v}</dd>
                </div>
              ))}
              {Object.entries(health.audio_limits).map(([k, v]) => (
                <div key={k} className="py-2 flex justify-between gap-4">
                  <dt className="font-mono text-slate-600">{k}</dt>
                  <dd className="font-mono font-semibold text-slate-900">{v}</dd>
                </div>
              ))}
            </dl>
            <div className="flex items-start gap-2 pt-2 border-t border-slate-200 text-slate-600">
              <ShieldCheck className="w-4 h-4 text-emerald-600 shrink-0 mt-0.5" />
              <span>{health.privacy_note}</span>
            </div>
          </div>
        </div>
      ) : (
        <div className="p-4 rounded-md bg-rose-50 border border-rose-200 text-xs text-rose-800">
          Could not fetch server health diagnostics. Confirm the FastAPI backend is running.
        </div>
      )}

      {/* External Service Integrations */}
      <div className="card p-5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-slate-900">External Service Integrations</h3>
          <span className="text-[11px] text-slate-500">Real external API status</span>
        </div>
        {integrationsNote && <p className="text-xs text-slate-600">{integrationsNote}</p>}
        <div className="divide-y divide-slate-100 text-xs">
          {integrations.map((item) => (
            <div key={item.service_key} className="py-2.5 flex flex-wrap items-start justify-between gap-3">
              <div className="space-y-0.5 max-w-2xl">
                <div className="font-semibold text-slate-900">{item.display_name}</div>
                <div className="text-slate-600">{item.detail}</div>
              </div>
              <span
                className={`px-2 py-0.5 rounded border text-[10px] font-bold uppercase tracking-wider whitespace-nowrap ${
                  item.status === 'CONNECTED'
                    ? 'bg-emerald-50 text-emerald-800 border-emerald-200'
                    : item.status === 'ERROR'
                      ? 'bg-rose-50 text-rose-800 border-rose-200'
                      : 'bg-amber-50 text-amber-800 border-amber-200'
                }`}
              >
                {item.status.replace(/_/g, ' ')}
              </span>
            </div>
          ))}
        </div>
      </div>

      {/* Demo Orders Reference */}
      <div className="card p-5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Database className="w-4 h-4 text-slate-500" />
            <h3 className="text-sm font-semibold text-slate-900">Sample Order Records</h3>
          </div>
          <span className="px-2 py-0.5 rounded bg-amber-100 text-amber-900 border border-amber-300 text-[10px] font-bold uppercase tracking-wider">
            Demonstration Data Only
          </span>
        </div>
        {ordersDisclaimer && <p className="text-xs text-slate-600">{ordersDisclaimer}</p>}
        {error && <p className="text-xs text-rose-700">{error}</p>}
        {orders.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="bg-slate-50 border-y border-slate-200 text-slate-600">
                <tr>
                  <th className="py-2 px-3 font-semibold">Order ID</th>
                  <th className="py-2 px-3 font-semibold">Item</th>
                  <th className="py-2 px-3 font-semibold">Status</th>
                  <th className="py-2 px-3 font-semibold">Est. Delivery</th>
                  <th className="py-2 px-3 font-semibold">Location</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {orders.map((o) => (
                  <tr key={o.order_id}>
                    <td className="py-2 px-3 font-mono font-semibold text-slate-900">{o.order_id}</td>
                    <td className="py-2 px-3">{o.item_name}</td>
                    <td className="py-2 px-3 font-mono text-[11px]">{o.status}</td>
                    <td className="py-2 px-3">{o.estimated_delivery || '—'}</td>
                    <td className="py-2 px-3">{o.location || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
};
