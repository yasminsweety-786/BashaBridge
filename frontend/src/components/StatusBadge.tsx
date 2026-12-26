import React from 'react';
import type { IntentType, RequestStatus } from '../types/api';

const STATUS_STYLES: Record<RequestStatus, string> = {
  PROCESSING: 'bg-slate-100 text-slate-700 border-slate-300',
  NEEDS_CLARIFICATION: 'bg-amber-50 text-amber-800 border-amber-200',
  AWAITING_CONFIRMATION: 'bg-indigo-50 text-indigo-800 border-indigo-200',
  CONFIRMED: 'bg-sky-50 text-sky-800 border-sky-200',
  EXECUTED: 'bg-emerald-50 text-emerald-800 border-emerald-200',
  FAILED: 'bg-rose-50 text-rose-800 border-rose-200',
  CANCELLED: 'bg-slate-100 text-slate-600 border-slate-200',
  UNKNOWN: 'bg-rose-50 text-rose-700 border-rose-200',
};

const INTENT_STYLES: Record<IntentType, string> = {
  BOOK_APPOINTMENT: 'bg-indigo-50 text-indigo-700 border-indigo-200',
  CHECK_ORDER_STATUS: 'bg-sky-50 text-sky-700 border-sky-200',
  REGISTER_COMPLAINT: 'bg-amber-50 text-amber-800 border-amber-200',
  UNKNOWN: 'bg-slate-100 text-slate-600 border-slate-200',
};

export const StatusBadge: React.FC<{ status: RequestStatus }> = ({ status }) => (
  <span
    className={`inline-flex items-center px-2 py-0.5 text-xs font-medium rounded border whitespace-nowrap ${
      STATUS_STYLES[status] || STATUS_STYLES.PROCESSING
    }`}
  >
    {status.replace(/_/g, ' ')}
  </span>
);

export const IntentBadge: React.FC<{ intent: IntentType }> = ({ intent }) => (
  <span
    className={`inline-flex items-center px-2 py-0.5 text-xs font-mono font-medium rounded border whitespace-nowrap ${
      INTENT_STYLES[intent] || INTENT_STYLES.UNKNOWN
    }`}
  >
    {intent}
  </span>
);
