import React from 'react';
import { AlertTriangle, CheckCircle2, Volume2 } from 'lucide-react';
import type { AudioQualityReport } from '../types/api';

export const AudioQualityPanel: React.FC<{ quality: AudioQualityReport }> = ({ quality }) => {
  return (
    <div
      className={`rounded-md border p-3 text-xs space-y-2 ${
        quality.is_acceptable
          ? quality.issues.length > 0
            ? 'bg-amber-50 border-amber-200 text-amber-900'
            : 'bg-emerald-50 border-emerald-200 text-emerald-900'
          : 'bg-rose-50 border-rose-200 text-rose-900'
      }`}
    >
      <div className="flex items-center justify-between gap-2 font-semibold">
        <span className="inline-flex items-center gap-1.5">
          {quality.is_acceptable ? (
            quality.issues.length > 0 ? (
              <AlertTriangle className="w-4 h-4 text-amber-600" />
            ) : (
              <CheckCircle2 className="w-4 h-4 text-emerald-600" />
            )
          ) : (
            <AlertTriangle className="w-4 h-4 text-rose-600" />
          )}
          Audio Quality Check:{' '}
          {quality.is_acceptable
            ? quality.is_likely_noise_only
              ? 'Low clarity — attempting transcription anyway'
              : quality.is_low_volume
                ? 'Soft/slow voice boosted automatically'
                : quality.issues.length > 0
                  ? 'Acceptable with warnings'
                  : 'Good'
            : 'Silent or too short — please re-record or use text'}
        </span>
        <span className="inline-flex items-center gap-1 font-mono font-normal opacity-80">
          <Volume2 className="w-3.5 h-3.5" />
          {quality.original_format?.toUpperCase() || 'AUDIO'}
        </span>
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-6 gap-2 pt-1 font-mono text-[11px]">
        <div>
          <span className="font-sans opacity-75 block">Duration</span>
          {quality.duration_seconds.toFixed(2)}s
        </div>
        <div>
          <span className="font-sans opacity-75 block">RMS / Peak</span>
          {quality.rms_energy.toFixed(4)} / {quality.peak_amplitude.toFixed(3)}
        </div>
        <div>
          <span className="font-sans opacity-75 block">Est. SNR</span>
          {quality.estimated_snr_db !== null ? `${quality.estimated_snr_db.toFixed(1)} dB` : 'N/A'}
        </div>
        <div>
          <span className="font-sans opacity-75 block">Silence</span>
          {(quality.silence_ratio * 100).toFixed(0)}%
        </div>
        <div>
          <span className="font-sans opacity-75 block">Gain Lift</span>
          {quality.gain_applied_db ? `+${quality.gain_applied_db.toFixed(1)} dB` : '0 dB'}
        </div>
        <div>
          <span className="font-sans opacity-75 block">Denoised</span>
          {quality.denoise_applied ? 'STFT+HPF' : 'Off'}
        </div>
      </div>

      {quality.issues.length > 0 && (
        <ul className="list-disc pl-4 space-y-0.5 pt-1">
          {quality.issues.map((issue, idx) => (
            <li key={idx}>{issue}</li>
          ))}
        </ul>
      )}
      {quality.recommendations.length > 0 && (
        <div className="text-[11px] opacity-90 pt-0.5">
          <strong>Suggestion:</strong> {quality.recommendations.join(' ')}
        </div>
      )}
    </div>
  );
};
