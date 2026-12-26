import React, { useState } from 'react';
import { ChevronDown, ChevronUp, Info } from 'lucide-react';
import type { ConfidenceBreakdown } from '../types/api';

interface ConfidenceMeterProps {
  score: number;
  breakdown?: ConfidenceBreakdown | null;
}

export const ConfidenceMeter: React.FC<ConfidenceMeterProps> = ({ score, breakdown }) => {
  const [expanded, setExpanded] = useState(false);
  const pct = Math.round(Math.max(0, Math.min(1, score)) * 100);
  const barColor =
    pct >= 65 ? 'bg-emerald-600' : pct >= 45 ? 'bg-amber-500' : 'bg-rose-500';
  const label =
    pct >= 65 ? 'Above threshold' : pct >= 45 ? 'Moderate / review' : 'Low / clarify';

  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between gap-2 text-xs">
        <span className="font-medium text-slate-700">
          Heuristic Confidence: <span className="font-mono text-slate-900">{score.toFixed(2)}</span>{' '}
          <span className="text-slate-500">({label})</span>
        </span>
        {breakdown && (
          <button
            type="button"
            onClick={() => setExpanded((v) => !v)}
            className="inline-flex items-center gap-1 text-indigo-700 hover:text-indigo-900 font-medium"
          >
            {expanded ? 'Hide details' : 'Breakdown'}
            {expanded ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
          </button>
        )}
      </div>
      <div className="h-2 w-full bg-slate-100 rounded-full overflow-hidden border border-slate-200">
        <div
          className={`h-full transition-all duration-200 ${barColor}`}
          style={{ width: `${pct}%` }}
        />
      </div>
      {expanded && breakdown && (
        <div className="mt-2 p-3 rounded-md bg-slate-50 border border-slate-200 text-xs space-y-2">
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 font-mono">
            <div>
              <div className="text-slate-500 font-sans">Intent Score</div>
              <div className="text-slate-900 font-semibold">{breakdown.intent_score.toFixed(2)}</div>
            </div>
            <div>
              <div className="text-slate-500 font-sans">Entity Completeness</div>
              <div className="text-slate-900 font-semibold">{breakdown.entity_completeness.toFixed(2)}</div>
            </div>
            <div>
              <div className="text-slate-500 font-sans">STT Signal</div>
              <div className="text-slate-900 font-semibold">
                {breakdown.stt_score !== null ? breakdown.stt_score.toFixed(2) : 'N/A (text)'}
              </div>
            </div>
            <div>
              <div className="text-slate-500 font-sans">Calibrated?</div>
              <div className="text-amber-700 font-semibold">{breakdown.is_calibrated ? 'Yes' : 'No'}</div>
            </div>
          </div>
          <div className="text-slate-600">
            <span className="font-semibold">Method:</span> <code className="font-mono">{breakdown.method}</code>
          </div>
          {breakdown.factors.length > 0 && (
            <ul className="list-disc pl-4 space-y-0.5 text-slate-600">
              {breakdown.factors.map((f, idx) => (
                <li key={idx}>{f}</li>
              ))}
            </ul>
          )}
          <div className="flex items-start gap-1.5 text-slate-500 pt-1 border-t border-slate-200">
            <Info className="w-3.5 h-3.5 mt-0.5 shrink-0" />
            <span>{breakdown.disclaimer}</span>
          </div>
        </div>
      )}
    </div>
  );
};
