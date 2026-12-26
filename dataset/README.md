# BhashaBridge AI — Custom 1-Hour Telugu-English Speech Dataset Guide

> **Status: PENDING DATASET COLLECTION**
> No synthetic audio or fabricated evaluation metrics are included in this repository.
> Use this workflow and `annotation_template.csv` to collect and evaluate a real
> 1-hour Telugu-English code-mixed speech corpus.

## 1. Target Corpus Specification (1 Hour)

| Dimension | Recommended Target |
|---|---|
| Total Duration | ~60 minutes (~600–900 short utterances, 3–7 s each) |
| Language Pair | Telugu-English code-mixed (Romanized + optional Telugu-script reference) |
| Speakers | 10–15 speakers (balanced gender, urban/semi-urban Telugu accents) |
| Audio Format | 16 kHz, 16-bit PCM, mono `.wav` |
| Noise Conditions | `clean` (40%), `indoor_fan_tv` (30%), `outdoor_traffic` (30%) |
| Intents | `BOOK_APPOINTMENT`, `CHECK_ORDER_STATUS`, `REGISTER_COMPLAINT`, `UNKNOWN` |

## 2. Speaker-Disjoint Splits (Anti-Leakage)

Assign **speakers**, never individual clips, to splits so the same voice does not appear in both dev and test:

- `dev` (~30% of speakers): tuning normalization rules, thresholds, and models.
- `test` (~70% of speakers): untouched final evaluation set.

Save split CSV manifests inside `dataset/splits/` (e.g., `dev.csv`, `test.csv`).

## 3. Open Speech Dataset Exploration (AI4Bharat IndicVoices)

Before or alongside custom recording, you may explore open Indic datasets subject to their language coverage, access terms, and licenses:

- **AI4Bharat IndicVoices (Telugu subset)**: Natural conversational & read Telugu speech collected across India (check HuggingFace `ai4bharat/IndicVoices` for current license, gated access terms, and code-switching coverage).
- **IndicWhisper / Whisper Fine-tuning**: AI4Bharat IndicWhisper models are trained for native-script Indic transcription. For Telugu-English code-mixed speech, compare native-script vs. Romanized output carefully against your `test.csv` manifest using `evaluation/evaluate.py`.

## 4. Files in This Folder

- `annotation_template.csv`: Blank header + **illustrative schema example rows marked `EXAMPLE_ONLY`** (replace with real recordings before running evaluation!).
- `schema.json`: JSON schema describing required annotation fields.
- `collection_checklist.md`: Recording session protocol and consent checklist.
- `splits/`: Target directory for speaker-disjoint `dev.csv` and `test.csv` manifests.
