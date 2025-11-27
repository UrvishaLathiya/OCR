from typing import Dict, Any


def _compute_completeness_score(text_length: int, overlay_stats: Dict[str, int]) -> float:
    # Heuristic: combine text length and words per page
    pages = max(overlay_stats.get("pageCount", 0), 1)
    words = overlay_stats.get("wordCount", 0)
    base = text_length / pages
    word_factor = words / pages
    score = 0.5 * _normalize(base) + 0.5 * _normalize(word_factor)
    return min(max(score * 100.0, 0.0), 100.0)


def _normalize(value: float) -> float:
    # Map value to 0..1 using a soft cap to avoid extreme lengths dominating
    soft_cap = 4000.0
    return min(value / soft_cap, 1.0)


def _compute_consistency_score(is_errored: bool, error_message: str) -> float:
    if is_errored:
        return 10.0
    if error_message:
        return 60.0
    return 95.0


def _compute_clarity_score(text: str) -> float:
    # Penalize sequences of non-alnum characters and excessive whitespace
    if not text:
        return 0.0
    total = len(text)
    bad = sum(1 for ch in text if ord(ch) < 9 or (31 < ord(ch) < 48 and ch not in (" ", "\n", "\t")))
    whitespace_ratio = text.count(" ") / max(total, 1)
    penalty = min(bad / max(total, 1) + max(0.0, whitespace_ratio - 0.35), 0.9)
    return round((1.0 - penalty) * 100.0, 2)


def evaluate_pdfs(
    *,
    text_a: str,
    text_b: str,
    ocr_meta_a: dict,
    ocr_meta_b: dict,
    diff_summary: dict,
    weights: dict | None = None,
) -> Dict[str, Any]:
    scores_a = {
        "completeness": _compute_completeness_score(ocr_meta_a.get("textLength", 0), ocr_meta_a.get("overlayStats", {})),
        "consistency": _compute_consistency_score(ocr_meta_a.get("isErrored", False), ocr_meta_a.get("errorMessage", "")),
        "clarity": _compute_clarity_score(text_a),
    }
    scores_b = {
        "completeness": _compute_completeness_score(ocr_meta_b.get("textLength", 0), ocr_meta_b.get("overlayStats", {})),
        "consistency": _compute_consistency_score(ocr_meta_b.get("isErrored", False), ocr_meta_b.get("errorMessage", "")),
        "clarity": _compute_clarity_score(text_b),
    }

    # Normalize weights (defaults)
    w = weights or {}
    w_comp = float(w.get("completeness", 50))
    w_clar = float(w.get("clarity", 30))
    w_cons = float(w.get("consistency", 20))
    total_w = max(w_comp + w_clar + w_cons, 1.0)
    w_comp /= total_w
    w_clar /= total_w
    w_cons /= total_w

    def total_score(scores: dict) -> float:
        return round(w_comp * scores["completeness"] + w_clar * scores["clarity"] + w_cons * scores["consistency"], 2)

    total_a = total_score(scores_a)
    total_b = total_score(scores_b)

    recommendation = "A" if total_a >= total_b else "B"

    return {
        "scores": {
            "A": {**scores_a, "total": total_a},
            "B": {**scores_b, "total": total_b},
        },
        "recommended": recommendation,
        "diffSummary": diff_summary,
        "weights": {
            "completeness": round(w_comp * 100, 2),
            "clarity": round(w_clar * 100, 2),
            "consistency": round(w_cons * 100, 2),
        },
    }


