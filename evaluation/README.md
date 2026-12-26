# Evaluation Guide

Run the evaluation harness once real annotated recordings have been added to a CSV manifest:

```bash
# NLP-only evaluation on reference transcripts (fast check)
python evaluation/evaluate.py --manifest dataset/splits/test.csv --output evaluation/report_nlp.json

# End-to-end audio evaluation (WER + intent + entity + noise breakdown)
python evaluation/evaluate.py --manifest dataset/splits/test.csv --run-stt --output evaluation/report_e2e.json
```

Notes:
- Rows with `notes` starting with `EXAMPLE_ONLY` are automatically ignored.
- If no real annotated rows are found, the script reports `PENDING_DATASET_COLLECTION` instead of fabricating numbers.
- If the same `speaker_id` appears in both `dev` and `test`, the report emits a `speaker_leakage_warning`.
