"""Documented, heuristic confidence scoring for BhashaBridge AI.

IMPORTANT:
These scores are deterministic, uncalibrated heuristic indicators combining
available NLP and speech-recognition signals. They are NOT guaranteed
probabilities and must NOT be presented as calibrated accuracy metrics.
"""

from __future__ import annotations

import math
from typing import List, Optional

from app.config import Settings
from app.schemas import AudioQualityReport, ConfidenceBreakdown, IntentType, STTMetadata
from app.services.nlp.entity_extractor import MANDATORY_ENTITIES


def _compute_stt_signal_score(
    stt_metadata: Optional[STTMetadata],
    audio_quality: Optional[AudioQualityReport],
    settings: Settings,
) -> tuple[Optional[float], List[str]]:
    if stt_metadata is None:
        return None, []

    factors: List[str] = []
    score = 0.80  # Baseline when STT returned non-empty text

    if stt_metadata.avg_logprob is not None:
        # Typical Whisper avg_logprob: ~ -0.1 (good) to -1.5+ (poor)
        lp = stt_metadata.avg_logprob
        mapped = max(0.05, min(1.0, math.exp(lp * 0.65)))
        score = 0.60 * score + 0.40 * mapped
        factors.append(f"STT avg_logprob={lp:.2f} -> mapped={mapped:.2f}")
        if lp < settings.min_stt_avg_logprob:
            score -= 0.18
            factors.append(
                f"Low STT logprob (< {settings.min_stt_avg_logprob:.2f}) applied -0.18 penalty"
            )

    if stt_metadata.no_speech_prob is not None:
        nsp = stt_metadata.no_speech_prob
        if nsp > settings.max_no_speech_prob:
            score -= 0.25
            factors.append(
                f"High no_speech_prob={nsp:.2f} (> {settings.max_no_speech_prob:.2f}) applied -0.25 penalty"
            )
        elif nsp > 0.35:
            score -= 0.08
            factors.append(f"Moderate no_speech_prob={nsp:.2f} applied -0.08 penalty")

    if stt_metadata.language_probability is not None:
        factors.append(
            f"STT detected language={stt_metadata.language_detected or 'unknown'} "
            f"(p={stt_metadata.language_probability:.2f})"
        )

    if audio_quality is not None:
        if not audio_quality.is_acceptable:
            score -= 0.30
            factors.append("Audio quality check flagged unsuitable recording (-0.30)")
        elif audio_quality.is_likely_noise_only or audio_quality.clipping_ratio > 0.02:
            score -= 0.10
            factors.append("Noisy or clipped audio applied -0.10 penalty")
        elif audio_quality.estimated_snr_db is not None and audio_quality.estimated_snr_db < settings.min_snr_db_warn:
            score -= 0.08
            factors.append(
                f"Low SNR ({audio_quality.estimated_snr_db:.1f} dB) applied -0.08 penalty"
            )
        elif audio_quality.is_low_volume and audio_quality.gain_applied_db > 0:
            factors.append(
                f"Soft/slow voice boosted automatically (+{audio_quality.gain_applied_db:.1f} dB); no extra penalty"
            )

    return round(max(0.05, min(0.98, score)), 4), factors


def compute_confidence(
    intent: IntentType,
    intent_score: float,
    missing_entities: List[str],
    is_ambiguous: bool,
    validation_errors: List[str],
    settings: Settings,
    stt_metadata: Optional[STTMetadata] = None,
    audio_quality: Optional[AudioQualityReport] = None,
) -> ConfidenceBreakdown:
    """Compute a transparent, multi-signal heuristic confidence breakdown."""
    required = MANDATORY_ENTITIES.get(intent, [])
    if intent == IntentType.UNKNOWN:
        completeness = 0.0
    elif not required:
        completeness = 1.0
    else:
        valid_present = max(0, len(required) - len(set(missing_entities)))
        completeness = round(valid_present / len(required), 4)

    stt_score, stt_factors = _compute_stt_signal_score(stt_metadata, audio_quality, settings)
    factors: List[str] = [
        f"Intent rule-baseline score={intent_score:.2f}",
        f"Mandatory entity completeness={completeness:.2f} ({len(required) - len(set(missing_entities))}/{len(required)})"
        if required
        else "No mandatory entities required for this intent",
    ]
    factors.extend(stt_factors)

    if stt_score is not None:
        final = 0.45 * intent_score + 0.30 * completeness + 0.25 * stt_score
        method = "weighted_heuristic(0.45*intent + 0.30*entities + 0.25*stt)"
    else:
        final = 0.60 * intent_score + 0.40 * completeness
        method = "weighted_heuristic(0.60*intent + 0.40*entities)"

    if is_ambiguous:
        final = min(final, 0.49)
        factors.append("Ambiguous overlapping intents capped score at <= 0.49")

    if validation_errors:
        final -= 0.12
        factors.append(f"Entity validation errors ({len(validation_errors)}) applied -0.12 penalty")

    if intent == IntentType.UNKNOWN:
        final = min(final, 0.35)
        factors.append("UNKNOWN intent capped score at <= 0.35")

    final = round(max(0.05, min(0.95, final)), 4)

    return ConfidenceBreakdown(
        final_score=final,
        intent_score=round(max(0.0, min(1.0, intent_score)), 4),
        entity_completeness=completeness,
        stt_score=stt_score,
        method=method,
        is_calibrated=False,
        factors=factors,
    )
