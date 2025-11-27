from dataclasses import dataclass
from typing import List, Dict, Any
import difflib


@dataclass
class DiffChange:
    tag: str  # 'equal', 'replace', 'delete', 'insert'
    a_text: str
    b_text: str


@dataclass
class DiffResult:
    similarity_percentage: float
    changes: List[Dict[str, Any]]
    summary: Dict[str, int]
    html_diff: str | None = None


def _split_lines_keepends(text: str) -> List[str]:
    return text.splitlines(keepends=False)


def compute_text_diff(text_a: str, text_b: str, *, include_html: bool = False, max_blocks: int = 400) -> DiffResult:
    a_lines = _split_lines_keepends(text_a)
    b_lines = _split_lines_keepends(text_b)

    sm = difflib.SequenceMatcher(None, a_lines, b_lines)
    opcodes = sm.get_opcodes()

    changes: List[Dict[str, Any]] = []

    added = 0
    removed = 0
    modified = 0
    unchanged = 0

    for idx, (tag, i1, i2, j1, j2) in enumerate(opcodes):
        a_chunk = "\n".join(a_lines[i1:i2])
        b_chunk = "\n".join(b_lines[j1:j2])
        if tag == "equal":
            unchanged += (i2 - i1)
        elif tag == "replace":
            modified += max(i2 - i1, j2 - j1)
        elif tag == "delete":
            removed += (i2 - i1)
        elif tag == "insert":
            added += (j2 - j1)

        if idx < max_blocks:
            changes.append({
            "tag": tag,
            "aText": a_chunk,
            "bText": b_chunk,
            })

    similarity = sm.ratio() * 100.0

    summary = {
        "added": added,
        "removed": removed,
        "modified": modified,
        "unchanged": unchanged,
        "totalBlocks": len(opcodes),
    }

    html_diff = _build_html_diff(a_lines, b_lines) if include_html else None

    return DiffResult(
        similarity_percentage=round(similarity, 2),
        changes=changes,
        summary=summary,
        html_diff=html_diff,
    )


def _build_html_diff(a_lines: List[str], b_lines: List[str]) -> str:
    # Use difflib.HtmlDiff to generate a side-by-side visual diff table
    hd = difflib.HtmlDiff(wrapcolumn=80)
    html_table = hd.make_table(a_lines, b_lines, context=True, numlines=2)
    return html_table


