# Recording & Annotation Checklist

1. **Consent & Privacy**: Obtain written consent from each speaker. Do not include personal phone numbers, addresses, or real customer IDs in recordings.
2. **Hardware**: Record at 16 kHz mono WAV (or resample deterministically before annotation).
3. **Noise Diversity**:
   - `clean`: quiet room, mic ~15–25 cm away.
   - `indoor_fan_tv`: ceiling fan or low TV audio in background.
   - `outdoor_traffic`: street/balcony background noise (keep speech audible).
4. **Prompt Diversity**:
   - Include complete intents, missing-slot intents, informal Telugu spelling variations, multi-intent clauses, and out-of-scope (`UNKNOWN`) queries.
5. **Dual-Pass Annotation**:
   - Annotate exact spoken words (avoid "correcting" code-mixed grammar).
   - Double-check speaker IDs do not overlap between `dev` and `test` splits.
6. **Before Running Evaluation**:
   - Remove all `EXAMPLE_ONLY` placeholder rows.
   - Confirm every `audio_path` exists on disk.
