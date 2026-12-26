"""CLI evaluation harness for BhashaBridge AI.

Computes:
- Word Error Rate (WER) when running with --run-stt on real audio recordings
- Intent Accuracy, Precision, Recall, F1 (macro & per-class)
- Entity Extraction micro & per-type Precision, Recall, F1
- Noise-condition breakdown

Will refuse to silently fabricate numbers when EXAMPLE_ONLY placeholder rows
or missing audio files are encountered.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.config import get_settings
from app.services.audio_processor import validate_and_process_audio
from app.services.nlp.entity_extractor import extract_entities
from app.services.nlp.intent_detector import detect_intent
from app.services.nlp.normalizer import normalize_text
from app.services.stt.factory import get_speech_recognizer
from evaluation.metrics import compute_entity_metrics, compute_intent_metrics, compute_wer


def load_manifest(manifest_path: Path, split: str | None = None) -> List[Dict[str, str]]:
    rows: List[Dict[str, str]] = []
    with manifest_path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            if (row.get("notes") or "").startswith("EXAMPLE_ONLY"):
                continue
            if split and (row.get("split") or "").strip().lower() != split.lower():
                continue
            rows.append(row)
    return rows


def check_speaker_leakage(rows: List[Dict[str, str]]) -> List[str]:
    speaker_splits: Dict[str, set[str]] = defaultdict(set)
    for r in rows:
        spk = (r.get("speaker_id") or "").strip()
        sp = (r.get("split") or "").strip()
        if spk and sp:
            speaker_splits[spk].add(sp)
    return sorted(spk for spk, sps in speaker_splits.items() if len(sps) > 1)


def run_evaluation(
    manifest_path: Path,
    split: str | None = None,
    run_stt: bool = False,
    output_json: Path | None = None,
) -> Dict[str, Any]:
    rows = load_manifest(manifest_path, split=split)
    if not rows:
        return {
            "status": "PENDING_DATASET_COLLECTION",
            "message": (
                f"No real annotated rows found in '{manifest_path}' "
                "(EXAMPLE_ONLY template rows are excluded). Collect and annotate real "
                "recordings before reporting evaluation metrics."
            ),
            "manifest": str(manifest_path),
            "split": split,
        }

    # Check speaker-disjoint split hygiene across the full manifest
    all_rows = load_manifest(manifest_path, split=None)
    leaking_speakers = check_speaker_leakage(all_rows)

    cfg = get_settings()
    recognizer = get_speech_recognizer(cfg) if run_stt else None
    dataset_root = manifest_path.parent

    refs: List[str] = []
    hyps: List[str] = []
    gold_intents: List[str] = []
    pred_intents: List[str] = []
    gold_entities: List[Dict[str, str]] = []
    pred_entities: List[Dict[str, str]] = []
    by_noise: Dict[str, Dict[str, List[Any]]] = defaultdict(lambda: defaultdict(list))

    skipped_missing_audio = 0

    for row in rows:
        ref_text = (row.get("reference_transcript") or "").strip()
        noise = (row.get("noise_condition") or "unspecified").strip()
        gold_intent = (row.get("intent_label") or "UNKNOWN").strip()
        raw_entities = row.get("entities_json") or "{}"
        try:
            gold_ent = json.loads(raw_entities)
        except json.JSONDecodeError:
            gold_ent = {}

        hyp_text = ref_text
        if run_stt and recognizer is not None:
            audio_path = dataset_root / (row.get("audio_path") or "")
            if not audio_path.exists():
                skipped_missing_audio += 1
                continue
            processed = validate_and_process_audio(
                audio_path.read_bytes(),
                filename=audio_path.name,
                content_type=None,
                settings=cfg,
            )
            stt_res = recognizer.transcribe(processed.waveform, sample_rate=processed.sample_rate)
            hyp_text = stt_res.text
            refs.append(ref_text)
            hyps.append(hyp_text)
            by_noise[noise]["refs"].append(ref_text)
            by_noise[noise]["hyps"].append(hyp_text)

        norm = normalize_text(hyp_text)
        pred = detect_intent(norm.normalized_text)
        ent_res = extract_entities(pred.intent, hyp_text, norm.normalized_text)

        gold_intents.append(gold_intent)
        pred_intents.append(pred.intent.value)
        gold_entities.append({k: str(v) for k, v in gold_ent.items()})
        pred_entities.append({k: str(v) for k, v in ent_res.entities.items()})

        by_noise[noise]["gold_intents"].append(gold_intent)
        by_noise[noise]["pred_intents"].append(pred.intent.value)

    noise_breakdown: Dict[str, Any] = {}
    for cond, buckets in sorted(by_noise.items()):
        entry: Dict[str, Any] = {
            "intent_metrics": compute_intent_metrics(buckets["gold_intents"], buckets["pred_intents"])
        }
        if buckets.get("refs"):
            entry["wer"] = compute_wer(buckets["refs"], buckets["hyps"])
        noise_breakdown[cond] = entry

    report: Dict[str, Any] = {
        "status": "COMPLETED",
        "manifest": str(manifest_path),
        "split": split or "all",
        "mode": "end_to_end_audio_stt_nlp" if run_stt else "nlp_on_reference_transcripts",
        "evaluated_samples": len(gold_intents),
        "skipped_missing_audio": skipped_missing_audio,
        "speaker_leakage_warning": leaking_speakers if leaking_speakers else None,
        "wer": compute_wer(refs, hyps) if run_stt and refs else None,
        "intent_metrics": compute_intent_metrics(gold_intents, pred_intents),
        "entity_metrics": compute_entity_metrics(gold_entities, pred_entities),
        "noise_condition_breakdown": noise_breakdown,
    }

    if output_json:
        output_json.parent.mkdir(parents=True, exist_ok=True)
        output_json.write_text(json.dumps(report, indent=2), encoding="utf-8")

    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate BhashaBridge AI on an annotated manifest CSV.")
    parser.add_argument(
        "--manifest",
        type=Path,
        default=PROJECT_ROOT / "dataset" / "annotation_template.csv",
        help="Path to annotated CSV manifest.",
    )
    parser.add_argument("--split", type=str, default=None, help="Filter by split (dev or test).")
    parser.add_argument(
        "--run-stt",
        action="store_true",
        help="Run configured STT model on real audio files (computes WER + end-to-end metrics).",
    )
    parser.add_argument("--output", type=Path, default=None, help="Optional JSON report output path.")
    args = parser.parse_args()

    result = run_evaluation(
        manifest_path=args.manifest,
        split=args.split,
        run_stt=args.run_stt,
        output_json=args.output,
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
