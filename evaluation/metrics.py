"""Pure-Python evaluation metrics for ASR, intent detection, and entity extraction."""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Dict, List, Sequence, Tuple


def _tokenize_words(text: str) -> List[str]:
    cleaned = re.sub(r"[^\w\s\u0C00-\u0C7F]", " ", (text or "").lower())
    return [tok for tok in cleaned.split() if tok]


def levenshtein_distance(ref: Sequence[str], hyp: Sequence[str]) -> int:
    n, m = len(ref), len(hyp)
    if n == 0:
        return m
    if m == 0:
        return n
    prev = list(range(m + 1))
    for i in range(1, n + 1):
        curr = [i] + [0] * m
        for j in range(1, m + 1):
            cost = 0 if ref[i - 1] == hyp[j - 1] else 1
            curr[j] = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
        prev = curr
    return prev[m]


def compute_wer(references: Sequence[str], hypotheses: Sequence[str]) -> float:
    """Corpus-level Word Error Rate (WER = total edit ops / total reference words)."""
    if len(references) != len(hypotheses):
        raise ValueError("references and hypotheses must have equal length.")
    total_edits = 0
    total_words = 0
    for ref, hyp in zip(references, hypotheses):
        r_toks = _tokenize_words(ref)
        h_toks = _tokenize_words(hyp)
        total_edits += levenshtein_distance(r_toks, h_toks)
        total_words += len(r_toks)
    if total_words == 0:
        return 0.0
    return round(total_edits / total_words, 4)


def compute_intent_metrics(
    y_true: Sequence[str],
    y_pred: Sequence[str],
    labels: Sequence[str] | None = None,
) -> Dict[str, object]:
    """Compute overall accuracy plus per-class and macro Precision, Recall, F1."""
    if len(y_true) != len(y_pred):
        raise ValueError("y_true and y_pred must have equal length.")
    if not y_true:
        return {"count": 0, "accuracy": 0.0, "macro_f1": 0.0, "per_class": {}}

    all_labels = list(labels) if labels is not None else sorted(set(y_true) | set(y_pred))
    correct = sum(1 for t, p in zip(y_true, y_pred) if t == p)
    per_class: Dict[str, Dict[str, float]] = {}

    f1_scores: List[float] = []
    prec_scores: List[float] = []
    rec_scores: List[float] = []

    for lbl in all_labels:
        tp = sum(1 for t, p in zip(y_true, y_pred) if t == lbl and p == lbl)
        fp = sum(1 for t, p in zip(y_true, y_pred) if t != lbl and p == lbl)
        fn = sum(1 for t, p in zip(y_true, y_pred) if t == lbl and p != lbl)
        precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
        support = tp + fn
        per_class[lbl] = {
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1": round(f1, 4),
            "support": support,
        }
        if support > 0:
            prec_scores.append(precision)
            rec_scores.append(recall)
            f1_scores.append(f1)

    return {
        "count": len(y_true),
        "accuracy": round(correct / len(y_true), 4),
        "macro_precision": round(sum(prec_scores) / len(prec_scores), 4) if prec_scores else 0.0,
        "macro_recall": round(sum(rec_scores) / len(rec_scores), 4) if rec_scores else 0.0,
        "macro_f1": round(sum(f1_scores) / len(f1_scores), 4) if f1_scores else 0.0,
        "per_class": per_class,
    }


def compute_entity_metrics(
    gold_entities_list: Sequence[Dict[str, str]],
    pred_entities_list: Sequence[Dict[str, str]],
) -> Dict[str, object]:
    """Compute micro & per-entity Precision, Recall, and F1 (case-insensitive exact match)."""
    if len(gold_entities_list) != len(pred_entities_list):
        raise ValueError("gold and pred entity lists must have equal length.")

    tp_total = fp_total = fn_total = 0
    per_type: Dict[str, List[int]] = defaultdict(lambda: [0, 0, 0])  # tp, fp, fn

    for gold, pred in zip(gold_entities_list, pred_entities_list):
        gold_norm = {k: str(v).strip().lower() for k, v in gold.items() if v is not None and str(v).strip()}
        pred_norm = {k: str(v).strip().lower() for k, v in pred.items() if v is not None and str(v).strip()}

        for k, gv in gold_norm.items():
            if k in pred_norm and pred_norm[k] == gv:
                tp_total += 1
                per_type[k][0] += 1
            else:
                fn_total += 1
                per_type[k][2] += 1
                if k in pred_norm:
                    fp_total += 1
                    per_type[k][1] += 1

        for k in pred_norm:
            if k not in gold_norm:
                fp_total += 1
                per_type[k][1] += 1

    def _prf(tp: int, fp: int, fn: int) -> Tuple[float, float, float]:
        p = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        r = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = (2 * p * r / (p + r)) if (p + r) > 0 else 0.0
        return round(p, 4), round(r, 4), round(f1, 4)

    mp, mr, mf1 = _prf(tp_total, fp_total, fn_total)
    by_type = {}
    for k, (tp, fp, fn) in sorted(per_type.items()):
        p, r, f1 = _prf(tp, fp, fn)
        by_type[k] = {"precision": p, "recall": r, "f1": f1, "tp": tp, "fp": fp, "fn": fn}

    return {
        "micro_precision": mp,
        "micro_recall": mr,
        "micro_f1": mf1,
        "per_entity_type": by_type,
    }
