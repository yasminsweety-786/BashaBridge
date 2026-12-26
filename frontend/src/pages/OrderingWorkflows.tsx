import React, { useEffect, useState } from 'react';
import {
  AlertCircle,
  Bell,
  Car,
  CheckCircle2,
  Clock,
  ExternalLink,
  Film,
  Loader2,
  MapPin,
  Minus,
  Plus,
  Search,
  Send,
  Shirt,
  ShoppingBag,
  ShoppingCart,
  StickyNote,
  Train,
  Trash2,
  Utensils,
} from 'lucide-react';
import { api, ApiError, getApiBaseUrl } from '../api/client';

interface CartItem {
  id?: string;
  name: string;
  brand?: string;
  merchant?: string;
  quantity: number;
  price?: number | null;
  variant?: string | null;
}

interface HandoffLink {
  platform: string;
  url: string;
  note: string;
}

interface TurnEntry {
  id: string;
  role: 'user' | 'assistant';
  text: string;
  stage?: string;
  executionStatus?: string;
  integrationStatus?: string;
  handoffLinks?: HandoffLink[];
}

const STARTERS = [
  { label: 'Food', text: 'Naaku biryani order cheyyali.', icon: Utensils },
  { label: 'Groceries', text: 'I want to order groceries.', icon: ShoppingCart },
  { label: 'Dresses', text: 'Naaku oka red dress konali.', icon: Shirt },
  { label: 'Electronics', text: 'Naaku oka mobile konali.', icon: ShoppingBag },
  { label: 'Travel', text: 'Samalakota nunchi vizag ki train ticket kavali.', icon: Train },
  { label: 'Movies', text: 'I want to book movie tickets.', icon: Film },
  { label: 'Cab / Ride', text: 'Book a cab from Kakinada station to Apollo Hospital.', icon: Car },
  { label: 'Reminder', text: 'Remind me to pay electricity bill tomorrow at 10 AM.', icon: Bell },
  { label: 'Note', text: 'Take a note: Buy milk and vegetables in evening.', icon: StickyNote },
  { label: 'Timer', text: 'Set a timer for 2 minutes.', icon: Clock },
  { label: 'Search', text: 'Search Google for Telugu movies 2026.', icon: Search },
];

export const OrderingWorkflows: React.FC<{ sessionId: string; onSessionIdChange: (id: string) => void }> = ({
  sessionId,
  onSessionIdChange,
}) => {
  const [turns, setTurns] = useState<TurnEntry[]>([]);
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [location, setLocation] = useState<{ latitude?: number; longitude?: number; address?: string } | null>(null);
  const [manualAddress, setManualAddress] = useState('');
  const [locStatus, setLocStatus] = useState('');
  const [cart, setCart] = useState<CartItem[]>([]);
  const [stage, setStage] = useState('READY');
  const [workflowType, setWorkflowType] = useState<string | null>(null);
  const [executionStatus, setExecutionStatus] = useState('');
  const [searchResults, setSearchResults] = useState<Record<string, unknown>[]>([]);
  const [quote, setQuote] = useState<{
    status: string;
    subtotal: number | null;
    delivery_fee: number | null;
    taxes: number | null;
    total_amount: number | null;
    currency: string;
    message: string;
  } | null>(null);

  // Real local utilities state
  const [reminders, setReminders] = useState<{ id: string; title: string; remind_date: string | null; remind_time: string | null }[]>([]);
  const [notes, setNotes] = useState<{ id: string; title: string; content: string }[]>([]);
  const [timerRemaining, setTimerRemaining] = useState<number | null>(null);
  const [timerLabel, setTimerLabel] = useState<string>('');

  const refreshUtilities = async () => {
    try {
      const [r, n] = await Promise.all([api.getReminders(), api.getNotes()]);
      setReminders(r.items);
      setNotes(n.items);
    } catch {
      // ignore if offline
    }
  };

  useEffect(() => {
    void refreshUtilities();
  }, []);

  // Real live browser countdown timer
  useEffect(() => {
    if (timerRemaining === null || timerRemaining <= 0) return;
    const id = window.setInterval(() => {
      setTimerRemaining((prev) => {
        if (prev === null || prev <= 1) {
          try {
            const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
            const ctx = new AudioCtx();
            const osc = ctx.createOscillator();
            osc.type = 'sine';
            osc.frequency.value = 660;
            osc.connect(ctx.destination);
            osc.start();
            osc.stop(ctx.currentTime + 0.4);
          } catch {
            // audio notification optional
          }
          return 0;
        }
        return prev - 1;
      });
    }, 1000);
    return () => window.clearInterval(id);
  }, [timerRemaining]);

  const requestBrowserLocation = () => {
    setError(null);
    if (!navigator.geolocation) {
      setLocStatus('Geolocation is not supported. Enter your address manually.');
      return;
    }
    setLocStatus('Requesting location permission...');
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setLocation({
          latitude: Number(pos.coords.latitude.toFixed(5)),
          longitude: Number(pos.coords.longitude.toFixed(5)),
          address: manualAddress.trim() || undefined,
        });
        setLocStatus(`GPS ready (${pos.coords.latitude.toFixed(4)}, ${pos.coords.longitude.toFixed(4)})`);
      },
      (err) => {
        setLocStatus(
          err.code === err.PERMISSION_DENIED
            ? 'Location permission denied. Enter your area/address below.'
            : `Location error: ${err.message}`
        );
      },
      { timeout: 10000 }
    );
  };

  const applyManualAddress = () => {
    if (!manualAddress.trim()) return;
    setLocation((prev) => ({ ...(prev || {}), address: manualAddress.trim() }));
    setLocStatus(`Address set: ${manualAddress.trim()}`);
  };

  const resolveLinkUrl = (rawUrl: string): string => {
    if (rawUrl.startsWith('/api/')) {
      return `${getApiBaseUrl()}${rawUrl}`;
    }
    return rawUrl;
  };

  const sendTurn = async (text: string) => {
    const cleaned = text.trim();
    if (!cleaned) return;
    setError(null);
    setBusy(true);
    setTurns((prev) => [...prev, { id: `u-${Date.now()}`, role: 'user', text: cleaned }]);
    setInput('');
    try {
      const resp = await api.workflowTurn({
        text: cleaned,
        sessionId,
        location: location || (manualAddress.trim() ? { address: manualAddress.trim() } : undefined),
      });
      setStage(resp.stage);
      setWorkflowType(resp.workflow_type);
      setExecutionStatus(resp.execution_status || resp.integration_status);
      setCart(resp.cart_items || []);
      setSearchResults(resp.search_results || []);
      setQuote(resp.quote || null);
      setTurns((prev) => [
        ...prev,
        {
          id: `a-${Date.now()}`,
          role: 'assistant',
          text: resp.assistant_message,
          stage: resp.stage,
          executionStatus: resp.execution_status || resp.integration_status,
          integrationStatus: resp.integration_status,
          handoffLinks: resp.handoff_links || [],
        },
      ]);

      if (resp.workflow_type === 'TIMER' && resp.execution_result?.duration_seconds) {
        setTimerRemaining(Number(resp.execution_result.duration_seconds));
        setTimerLabel(String(resp.execution_result.label || 'Timer'));
      }
      if (resp.workflow_type === 'REMINDER' || resp.workflow_type === 'NOTE') {
        void refreshUtilities();
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to advance workflow.');
    } finally {
      setBusy(false);
    }
  };

  const handleCartAction = async (action: 'update_qty' | 'remove' | 'clear', index?: number, quantity?: number) => {
    try {
      const resp = await api.workflowCart({ sessionId, action, itemIndex: index, quantity });
      setCart(resp.cart_items || []);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to update cart.');
    }
  };

  const handleReset = async () => {
    setTurns([]);
    setCart([]);
    setSearchResults([]);
    setQuote(null);
    setStage('READY');
    setWorkflowType(null);
    setExecutionStatus('');
    setError(null);
    try {
      await api.clearContext(sessionId);
    } catch {
      // ignore
    }
    onSessionIdChange(`act-${Math.random().toString(36).slice(2, 9)}`);
  };

  const statusBadgeClass = (st?: string) => {
    if (st === 'CONNECTED_API' || st === 'ORDER_PLACED') return 'bg-emerald-50 text-emerald-800 border-emerald-200';
    if (st === 'LOCAL_ACTION') return 'bg-sky-50 text-sky-800 border-sky-200';
    if (st === 'OFFICIAL_HANDOFF') return 'bg-indigo-50 text-indigo-800 border-indigo-200';
    return 'bg-amber-50 text-amber-800 border-amber-200';
  };

  const formatTimer = (sec: number) => {
    const m = Math.floor(sec / 60);
    const s = sec % 60;
    return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">Universal Actions Hub</h2>
          <p className="text-sm text-slate-600 mt-0.5">
            Food, groceries, dresses, electronics, travel &amp; movie tickets, rides, reminders, calendar (.ics), notes, timers, and search — all in Tenglish or English.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void handleReset()}
          className="px-3 py-1.5 text-xs font-medium rounded-md border border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
        >
          New Action Chat
        </button>
      </div>

      {/* Live Timer Banner */}
      {timerRemaining !== null && (
        <div
          className={`p-3 rounded-md border flex items-center justify-between text-sm ${
            timerRemaining === 0
              ? 'bg-emerald-50 border-emerald-300 text-emerald-900'
              : 'bg-sky-50 border-sky-200 text-sky-900'
          }`}
        >
          <span className="inline-flex items-center gap-2 font-semibold">
            <Clock className="w-4 h-4" />
            {timerRemaining === 0 ? `Timer done (${timerLabel})!` : `Timer (${timerLabel}): ${formatTimer(timerRemaining)}`}
          </span>
          <button
            type="button"
            onClick={() => setTimerRemaining(null)}
            className="text-xs px-2 py-1 rounded border border-current/20 hover:bg-white/60"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Location bar */}
      <div className="card p-3 flex flex-wrap items-center gap-2 text-xs">
        <MapPin className="w-4 h-4 text-indigo-600 shrink-0" />
        <button
          type="button"
          onClick={requestBrowserLocation}
          className="px-2.5 py-1.5 font-medium rounded border border-indigo-200 bg-indigo-50 text-indigo-800 hover:bg-indigo-100"
        >
          Use My Location
        </button>
        <input
          type="text"
          value={manualAddress}
          onChange={(e) => setManualAddress(e.target.value)}
          placeholder="Or enter area/address (e.g., Kakinada Main Road)"
          className="flex-1 min-w-[200px] px-2.5 py-1.5 rounded border border-slate-300 bg-white"
        />
        <button
          type="button"
          onClick={applyManualAddress}
          className="px-2.5 py-1.5 font-medium rounded border border-slate-300 bg-white hover:bg-slate-50"
        >
          Set Address
        </button>
        {locStatus && <span className="text-slate-600">{locStatus}</span>}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
        {/* Conversation */}
        <div className="card lg:col-span-2 flex flex-col min-h-[420px] max-h-[68vh]">
          <div className="px-4 py-2.5 border-b border-slate-200 flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="font-semibold text-slate-900">
              {workflowType ? workflowType.replace(/_/g, ' ') : 'Choose a quick action or type naturally'}
            </span>
            <div className="flex items-center gap-2">
              {executionStatus && (
                <span className={`px-2 py-0.5 rounded border font-bold text-[10px] uppercase ${statusBadgeClass(executionStatus)}`}>
                  {executionStatus.replace(/_/g, ' ')}
                </span>
              )}
              <span className="font-mono text-[11px] text-slate-500">{stage}</span>
            </div>
          </div>

          <div className="flex-1 overflow-y-auto p-4 space-y-3">
            {turns.length === 0 ? (
              <div className="py-6 space-y-3 text-center">
                <p className="text-xs text-slate-600">Launch any everyday mobile/laptop action:</p>
                <div className="flex flex-wrap justify-center gap-2">
                  {STARTERS.map((s) => {
                    const Icon = s.icon;
                    return (
                      <button
                        key={s.label}
                        type="button"
                        onClick={() => void sendTurn(s.text)}
                        className="inline-flex items-center gap-1.5 px-2.5 py-1.5 text-xs font-medium rounded-md border border-slate-200 bg-slate-50 hover:bg-indigo-50 hover:border-indigo-200"
                      >
                        <Icon className="w-3.5 h-3.5 text-indigo-700" />
                        {s.label}
                      </button>
                    );
                  })}
                </div>
              </div>
            ) : (
              turns.map((t) => (
                <div key={t.id} className={`flex ${t.role === 'user' ? 'justify-end' : 'justify-start'}`}>
                  <div
                    className={`max-w-[90%] rounded-lg px-3.5 py-2.5 text-sm whitespace-pre-line space-y-2 ${
                      t.role === 'user'
                        ? 'bg-indigo-700 text-white'
                        : t.stage === 'ORDER_PLACED'
                          ? 'bg-emerald-50 border border-emerald-200 text-emerald-950'
                          : 'bg-slate-100 border border-slate-200 text-slate-900'
                    }`}
                  >
                    {t.stage === 'ORDER_PLACED' && (
                      <div className="inline-flex items-center gap-1 text-xs font-bold text-emerald-800">
                        <CheckCircle2 className="w-4 h-4" /> ORDER PLACED (Verified by Provider)
                      </div>
                    )}
                    <div>{t.text}</div>

                    {/* Real Pre-filled Official Handoff / .ics Links */}
                    {t.handoffLinks && t.handoffLinks.length > 0 && (
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 pt-1">
                        {t.handoffLinks.map((lnk, idx) => (
                          <a
                            key={idx}
                            href={resolveLinkUrl(lnk.url)}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="block p-2.5 rounded-md bg-white border border-indigo-200 hover:bg-indigo-50 transition-colors text-xs"
                          >
                            <div className="font-semibold text-indigo-800 inline-flex items-center gap-1">
                              {lnk.platform} <ExternalLink className="w-3 h-3" />
                            </div>
                            <div className="text-[11px] text-slate-600 mt-0.5">{lnk.note}</div>
                          </a>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              ))
            )}

            {/* Real provider search results */}
            {searchResults.length > 0 && (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 pt-2">
                {searchResults.map((opt, idx) => (
                  <div key={idx} className="p-3 rounded-md border border-slate-200 bg-white text-xs space-y-1">
                    {Boolean(opt.image_url) && (
                      <img
                        src={String(opt.image_url)}
                        alt={String(opt.name || opt.restaurant_name || 'Option')}
                        className="w-full h-24 object-cover rounded mb-1"
                      />
                    )}
                    <div className="font-semibold text-slate-900">
                      {idx + 1}. {String(opt.restaurant_name || opt.name || opt.title || 'Option')}
                    </div>
                    {opt.price != null && <div className="font-mono font-bold">₹{String(opt.price)}</div>}
                    <button
                      type="button"
                      onClick={() => void sendTurn(String(idx + 1))}
                      className="mt-1 w-full px-2 py-1 rounded bg-indigo-700 text-white font-medium hover:bg-indigo-800"
                    >
                      Select #{idx + 1}
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              void sendTurn(input);
            }}
            className="border-t border-slate-200 p-3 space-y-2"
          >
            {error && (
              <div className="flex items-center gap-1.5 text-xs text-rose-800 bg-rose-50 border border-rose-200 p-2 rounded">
                <AlertCircle className="w-3.5 h-3.5 shrink-0" />
                {error}
              </div>
            )}
            <div className="flex gap-2">
              <input
                type="text"
                value={input}
                onChange={(e) => setInput(e.target.value)}
                placeholder='Ask anything (e.g., "Naaku red dress konali", "Book a cab", "Remind me tomorrow 9 AM")...'
                className="flex-1 px-3 py-2 text-sm rounded-md border border-slate-300 bg-white"
              />
              <button
                type="submit"
                disabled={busy || !input.trim()}
                className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-semibold rounded-md bg-indigo-700 text-white hover:bg-indigo-800 disabled:opacity-50"
              >
                {busy ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-4 h-4" />}
                Send
              </button>
            </div>
          </form>
        </div>

        {/* Right rail: Cart + Real Local Reminders & Notes */}
        <div className="space-y-4">
          <div className="card p-4 space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold text-slate-900 inline-flex items-center gap-1.5">
                <ShoppingCart className="w-4 h-4 text-slate-600" />
                Cart ({cart.length})
              </h3>
              {cart.length > 0 && (
                <button
                  type="button"
                  onClick={() => void handleCartAction('clear')}
                  className="text-[11px] text-rose-700 hover:text-rose-900 inline-flex items-center gap-1"
                >
                  <Trash2 className="w-3 h-3" /> Clear
                </button>
              )}
            </div>
            {cart.length === 0 ? (
              <p className="text-xs text-slate-500">Empty cart.</p>
            ) : (
              <ul className="divide-y divide-slate-100 text-xs">
                {cart.map((item, idx) => (
                  <li key={idx} className="py-2 space-y-1">
                    <div className="flex justify-between gap-2">
                      <span className="font-medium text-slate-900">{item.name}</span>
                      {item.price != null && <span className="font-mono">₹{item.price}</span>}
                    </div>
                    <div className="flex items-center justify-between">
                      <div className="inline-flex items-center gap-1.5">
                        <button type="button" onClick={() => void handleCartAction('update_qty', idx, item.quantity - 1)} className="p-0.5 rounded border border-slate-300"><Minus className="w-3 h-3" /></button>
                        <span className="font-mono w-5 text-center">{item.quantity}</span>
                        <button type="button" onClick={() => void handleCartAction('update_qty', idx, item.quantity + 1)} className="p-0.5 rounded border border-slate-300"><Plus className="w-3 h-3" /></button>
                      </div>
                      <button type="button" onClick={() => void handleCartAction('remove', idx)} className="text-[11px] text-rose-600">Remove</button>
                    </div>
                  </li>
                ))}
              </ul>
            )}
            {quote && quote.status === 'CONNECTED' && quote.total_amount != null && (
              <div className="flex justify-between font-bold text-xs pt-2 border-t border-slate-200">
                <span>Total</span><span className="font-mono">₹{quote.total_amount.toFixed(2)}</span>
              </div>
            )}
          </div>

          <div className="card p-4 space-y-2.5 text-xs">
            <h3 className="text-sm font-semibold text-slate-900 inline-flex items-center gap-1.5">
              <Bell className="w-4 h-4 text-slate-600" />
              Reminders ({reminders.length})
            </h3>
            {reminders.length === 0 ? (
              <p className="text-slate-500">No saved reminders yet.</p>
            ) : (
              <ul className="divide-y divide-slate-100">
                {reminders.map((r) => (
                  <li key={r.id} className="py-1.5 flex items-start justify-between gap-2">
                    <div>
                      <div className="font-medium text-slate-900">{r.title}</div>
                      <div className="text-[11px] text-slate-500">{r.remind_date || ''} {r.remind_time || ''}</div>
                    </div>
                    <button
                      type="button"
                      onClick={async () => { await api.deleteReminder(r.id); void refreshUtilities(); }}
                      className="text-rose-600 hover:text-rose-800"
                      aria-label="Delete reminder"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className="card p-4 space-y-2.5 text-xs">
            <h3 className="text-sm font-semibold text-slate-900 inline-flex items-center gap-1.5">
              <StickyNote className="w-4 h-4 text-slate-600" />
              Notes ({notes.length})
            </h3>
            {notes.length === 0 ? (
              <p className="text-slate-500">No saved notes yet.</p>
            ) : (
              <ul className="divide-y divide-slate-100">
                {notes.map((n) => (
                  <li key={n.id} className="py-1.5 flex items-start justify-between gap-2">
                    <div className="text-slate-800 break-words">{n.content}</div>
                    <button
                      type="button"
                      onClick={async () => { await api.deleteNote(n.id); void refreshUtilities(); }}
                      className="text-rose-600 hover:text-rose-800 shrink-0"
                      aria-label="Delete note"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
