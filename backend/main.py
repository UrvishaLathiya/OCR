import os
import tempfile
import shutil
import uuid
import asyncio
from typing import Optional

from fastapi import FastAPI, UploadFile, File, HTTPException, Form
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi import Request

from .ocr_client import extract_text_from_pdf
from .diff import compute_text_diff
from .recommendation import evaluate_pdfs
from .models import CompareResponse
from .ai_comparison import compare_with_all_models
from io import BytesIO


def get_api_key() -> str:
    api_key = os.getenv("OCR_SPACE_API_KEY")
    if not api_key:
        # Fallback to provided key for convenience in local development only.
        # In production, always set OCR_SPACE_API_KEY via environment.
        api_key = "K84807602288957"
    return api_key


app = FastAPI(title="PDF Comparison Tool")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC_DIR = os.path.join(BASE_DIR, "static")
TEMPLATES_DIR = os.path.join(BASE_DIR, "templates")

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
templates = Jinja2Templates(directory=TEMPLATES_DIR)

# In-memory store for latest results per session for report generation
_SESSION_RESULTS: dict[str, dict] = {}


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})


@app.post("/api/compare", response_model=CompareResponse)
async def compare_pdfs(
    pdf_a: UploadFile = File(...),
    pdf_b: UploadFile = File(...),
    language: Optional[str] = Form("eng"),
    weight_completeness: Optional[float] = Form(50),
    weight_clarity: Optional[float] = Form(30),
    weight_consistency: Optional[float] = Form(20),
    fast: Optional[bool] = Form(True),
    include_visual: Optional[bool] = Form(False),
):
    # Validate content types
    for uploaded in (pdf_a, pdf_b):
        if uploaded.content_type not in {"application/pdf", "application/octet-stream"}:
            raise HTTPException(status_code=400, detail=f"Unsupported file type: {uploaded.content_type}")

    session_id = str(uuid.uuid4())
    work_dir = tempfile.mkdtemp(prefix=f"pdf-compare-{session_id}-")

    file_paths = {}
    try:
        for label, uploaded in (("A", pdf_a), ("B", pdf_b)):
            dest = os.path.join(work_dir, f"{label}.pdf")
            with open(dest, "wb") as f:
                content = await uploaded.read()
                f.write(content)
            file_paths[label] = dest

        api_key = get_api_key()

        text_a, meta_a = await extract_text_from_pdf(file_paths["A"], api_key=api_key, language=language, fast=bool(fast))
        text_b, meta_b = await extract_text_from_pdf(file_paths["B"], api_key=api_key, language=language, fast=bool(fast))

        diff_result = compute_text_diff(text_a, text_b, include_html=bool(include_visual))

        evaluation = evaluate_pdfs(
            text_a=text_a,
            text_b=text_b,
            ocr_meta_a=meta_a,
            ocr_meta_b=meta_b,
            diff_summary=diff_result.summary,
            weights={
                "completeness": weight_completeness,
                "clarity": weight_clarity,
                "consistency": weight_consistency,
            },
        )

        # Get AI model comparisons (with shorter timeout and better error handling)
        ai_comparisons = None
        try:
            # Set a shorter timeout of 15 seconds for AI comparisons to prevent hanging
            ai_comparisons = await asyncio.wait_for(
                compare_with_all_models(text_a, text_b),
                timeout=15.0
            )
        except asyncio.TimeoutError:
            # If timeout, return error but don't block the response
            ai_comparisons = {
                "openrouter": {
                    "success": False,
                    "error": "Request timed out after 15 seconds. Please try again or check your internet connection.",
                    "model": "openrouter",
                },
            }
        except Exception as ai_error:
            # If AI comparison fails, continue without it - don't block the response
            error_msg = str(ai_error)
            if "getaddrinfo" in error_msg or "11001" in error_msg:
                error_msg = "Network error: Cannot connect to OpenRouter API. Check your internet connection."
            ai_comparisons = {
                "openrouter": {
                    "success": False,
                    "error": f"AI comparison failed: {error_msg}",
                    "model": "openrouter",
                },
            }

        response = CompareResponse(
            sessionId=session_id,
            similarityPercentage=diff_result.similarity_percentage,
            changes=diff_result.changes,
            summary=diff_result.summary,
            ocrA=meta_a,
            ocrB=meta_b,
            evaluation=evaluation,
            htmlDiff=diff_result.html_diff if include_visual else None,
            aiComparisons=ai_comparisons,
        )

        # Store minimal data for report generation (short-lived, in-memory)
        _SESSION_RESULTS[session_id] = {
            "response": response.model_dump(),
            "textA": text_a,
            "textB": text_b,
        }

        return response
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Comparison failed: {exc}")
    finally:
        # Privacy: remove temp files after request completes
        try:
            shutil.rmtree(work_dir, ignore_errors=True)
        except Exception:
            pass


def get_app():
    return app


@app.get("/api/report")
async def generate_report(sessionId: str):
    data = _SESSION_RESULTS.get(sessionId)
    if not data:
        raise HTTPException(status_code=404, detail="Session not found or expired")

    # Lazy import to keep startup fast
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    resp = data["response"]
    changes = resp.get("changes", [])
    evaluation = resp.get("evaluation", {})
    summary = resp.get("summary", {})

    buffer = BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4

    def write_title(text, y):
        c.setFont("Helvetica-Bold", 16)
        c.drawString(40, y, text)
        return y - 24

    def write_kv(label, value, y):
        c.setFont("Helvetica", 11)
        c.drawString(40, y, f"{label}: {value}")
        return y - 16

    y = height - 40
    y = write_title("PDF Comparison Report", y)
    y = write_kv("Session", sessionId, y)
    y = write_kv("Similarity %", resp.get("similarityPercentage", 0), y)
    y = write_kv("Changes (added/removed/modified)", f"{summary.get('added',0)}/{summary.get('removed',0)}/{summary.get('modified',0)}", y)

    scores = evaluation.get("scores", {})
    scoreA = scores.get("A", {})
    scoreB = scores.get("B", {})
    y -= 8
    y = write_title("Scores", y)
    y = write_kv("PDF A (total)", scoreA.get("total", 0), y)
    y = write_kv(" - completeness/clarity/consistency", f"{scoreA.get('completeness',0)}/{scoreA.get('clarity',0)}/{scoreA.get('consistency',0)}", y)
    y = write_kv("PDF B (total)", scoreB.get("total", 0), y)
    y = write_kv(" - completeness/clarity/consistency", f"{scoreB.get('completeness',0)}/{scoreB.get('clarity',0)}/{scoreB.get('consistency',0)}", y)
    y = write_kv("Recommended", evaluation.get("recommended", "-"), y)

    # Legend
    y -= 8
    y = write_title("Differences", y)
    c.setFont("Helvetica", 11)
    c.setFillColor(colors.green)
    c.drawString(40, y, "🟩 Added")
    c.setFillColor(colors.red)
    c.drawString(120, y, "🟥 Removed")
    c.setFillColor(colors.orange)
    c.drawString(220, y, "🟨 Modified")
    c.setFillColor(colors.black)
    y -= 20

    # List changes with colored labels and truncated text
    for ch in changes[:100]:
        tag = ch.get("tag")
        a_text = (ch.get("aText") or "").replace("\n", " ")
        b_text = (ch.get("bText") or "").replace("\n", " ")
        snippet = a_text if tag in ("delete", "replace") else b_text
        snippet = (snippet[:90] + "...") if len(snippet) > 90 else snippet

        color = colors.black
        label = ""
        if tag == "insert":
            color = colors.green
            label = "➕"
        elif tag == "delete":
            color = colors.red
            label = "➖"
        elif tag == "replace":
            color = colors.orange
            label = "✎"

        c.setFillColor(color)
        c.drawString(40, y, label)
        c.setFillColor(colors.black)
        c.drawString(60, y, snippet)
        y -= 16
        if y < 80:
            c.showPage()
            y = height - 40

    # Appendices headers (not the full text to keep file light)
    c.showPage()
    y = height - 40
    y = write_title("Appendix: Text A (first 2000 chars)", y)
    textobj = c.beginText(40, y)
    textobj.setFont("Helvetica", 10)
    textobj.textLines((data.get("textA") or "")[:2000])
    c.drawText(textobj)

    c.showPage()
    y = height - 40
    y = write_title("Appendix: Text B (first 2000 chars)", y)
    textobj = c.beginText(40, y)
    textobj.setFont("Helvetica", 10)
    textobj.textLines((data.get("textB") or "")[:2000])
    c.drawText(textobj)

    c.save()
    buffer.seek(0)
    return StreamingResponse(buffer, media_type="application/pdf", headers={
        "Content-Disposition": f"attachment; filename=report-{sessionId}.pdf"
    })


@app.get("/api/visual-diff")
async def visual_diff(sessionId: str):
    data = _SESSION_RESULTS.get(sessionId)
    if not data:
        raise HTTPException(status_code=404, detail="Session not found or expired")
    from difflib import HtmlDiff
    a_lines = (data.get("textA") or "").splitlines()
    b_lines = (data.get("textB") or "").splitlines()
    hd = HtmlDiff(wrapcolumn=80)
    html_table = hd.make_table(a_lines, b_lines, context=True, numlines=2)
    return JSONResponse({"html": html_table})


@app.get("/api/ai-visual-diff")
async def ai_visual_diff(sessionId: str):
    """
    Generate Visual Diff based on OpenRouter AI analysis.
    Uses AI's understanding to create a side-by-side diff showing how OpenRouter compared the texts.
    """
    # Debug: log available session IDs
    if not _SESSION_RESULTS:
        raise HTTPException(status_code=404, detail="No sessions available. Please run comparison first.")
    
    data = _SESSION_RESULTS.get(sessionId)
    if not data:
        # Provide helpful error with available sessions for debugging
        available_sessions = list(_SESSION_RESULTS.keys())[:5]  # Show first 5
        raise HTTPException(
            status_code=404, 
            detail=f"Session '{sessionId}' not found. Available sessions: {available_sessions[:3] if available_sessions else 'none'}. Please run comparison first."
        )
    
    response_data = data.get("response", {})
    ai_comparisons = response_data.get("aiComparisons", {})
    openrouter_result = ai_comparisons.get("openrouter", {})
    
    if not openrouter_result or not openrouter_result.get("success"):
        raise HTTPException(
            status_code=400, 
            detail="OpenRouter analysis not available. Please run comparison first."
        )
    
    analysis = openrouter_result.get("analysis", {})
    text_a = data.get("textA", "")
    text_b = data.get("textB", "")
    
    # Get AI-identified differences and semantic changes
    key_differences = analysis.get("key_differences", [])
    semantic_changes = analysis.get("semantic_changes", [])
    recommendation = analysis.get("recommendation", "")
    reasoning = analysis.get("reasoning", "")
    
    # Create semantic-aware diff based on OpenRouter's analysis
    from difflib import HtmlDiff
    
    # If we have semantic_changes, create a custom semantic diff
    # Otherwise, fall back to standard diff with highlighting
    using_semantic_diff = False
    if semantic_changes and len(semantic_changes) > 0:
        # Check if semantic_changes has valid structure
        valid_changes = [c for c in semantic_changes if isinstance(c, dict) and c.get("text_a") or c.get("text_b")]
        if valid_changes:
            # Create a semantic diff table based on OpenRouter's identified changes
            html_table = _create_semantic_diff_table(text_a, text_b, semantic_changes, key_differences)
            using_semantic_diff = True
        else:
            # semantic_changes exists but not in expected format - use standard diff
            a_lines = text_a.splitlines()
            b_lines = text_b.splitlines()
            hd = HtmlDiff(wrapcolumn=80)
            html_table = hd.make_table(a_lines, b_lines, context=True, numlines=3)
    else:
        # Fallback to standard diff if semantic_changes not available
        a_lines = text_a.splitlines()
        b_lines = text_b.splitlines()
        hd = HtmlDiff(wrapcolumn=80)
        html_table = hd.make_table(a_lines, b_lines, context=True, numlines=3)
    
    # Extract semantic changes for intelligent highlighting (only if not using semantic diff table)
    import re
    ai_highlight_phrases = []
    ocr_error_phrases = set()
    
    if not using_semantic_diff:
        # Use semantic_changes if available (more structured)
        if semantic_changes:
            for change in semantic_changes:
                change_type = change.get("type", "")
                text_a_snippet = change.get("text_a", "")
                text_b_snippet = change.get("text_b", "")
                importance = change.get("importance", "medium")
                
                if change_type == "ocr_error":
                    # Mark OCR errors to be de-emphasized
                    if text_a_snippet:
                        ocr_error_phrases.add(text_a_snippet.lower())
                    if text_b_snippet:
                        ocr_error_phrases.add(text_b_snippet.lower())
                else:
                    # Add meaningful changes to highlights (prioritize high importance)
                    if text_a_snippet and len(text_a_snippet.strip()) > 5:
                        ai_highlight_phrases.append((text_a_snippet, importance))
                    if text_b_snippet and len(text_b_snippet.strip()) > 5:
                        ai_highlight_phrases.append((text_b_snippet, importance))
        
        # Fallback to key_differences if semantic_changes not available
        if not semantic_changes and key_differences:
            for diff_desc in key_differences:
                # Extract quoted phrases
                quoted_single = re.findall(r"'([^']+)'", diff_desc)
                quoted_double = re.findall(r'"([^"]+)"', diff_desc)
                for phrase in quoted_single + quoted_double:
                    if len(phrase) > 5:
                        ai_highlight_phrases.append((phrase, "medium"))
        
        # Sort by importance (high first)
        ai_highlight_phrases.sort(key=lambda x: {"high": 0, "medium": 1, "low": 2}.get(x[1], 1))
        ai_highlight_phrases = [p[0] for p in ai_highlight_phrases[:25]]  # Top 25 phrases
    
    # Add CSS for semantic diff highlighting - make it very visible
    ai_css = """
    <style>
        /* Highlight semantic differences identified by AI - very visible */
        .ai-semantic-highlight {
            background-color: #fde047 !important;
            background: linear-gradient(135deg, #fde047 0%, #facc15 100%) !important;
            border: 2px solid #eab308 !important;
            border-left: 4px solid #ca8a04 !important;
            padding: 3px 6px !important;
            border-radius: 4px !important;
            font-weight: 700 !important;
            color: #78350f !important;
            box-shadow: 0 2px 4px rgba(234, 179, 8, 0.4) !important;
            display: inline-block !important;
            margin: 1px 2px !important;
        }
        /* Make sure it stands out in diff table cells */
        table.diff td .ai-semantic-highlight {
            background-color: #fde047 !important;
            background: linear-gradient(135deg, #fde047 0%, #facc15 100%) !important;
            border: 2px solid #eab308 !important;
            border-left: 4px solid #ca8a04 !important;
            padding: 4px 6px !important;
            font-weight: 700 !important;
            color: #78350f !important;
            box-shadow: 0 2px 4px rgba(234, 179, 8, 0.5) !important;
        }
        /* De-emphasize OCR errors */
        .ocr-error {
            opacity: 0.4 !important;
            background-color: #f3f4f6 !important;
            text-decoration: line-through;
            color: #9ca3af !important;
        }
        /* Emphasize high-importance changes */
        .ai-high-importance {
            background-color: #fde047 !important;
            background: linear-gradient(135deg, #fde047 0%, #facc15 100%) !important;
            border: 3px solid #ca8a04 !important;
            box-shadow: 0 3px 6px rgba(234, 179, 8, 0.6) !important;
            font-weight: 800 !important;
        }
        /* Semantic diff table styling */
        .semantic-change-row {
            background-color: #fff !important;
        }
        .semantic-change-row.importance-high {
            background-color: #fef3c7 !important;
            border-left: 4px solid #f59e0b !important;
        }
        .semantic-change-row.importance-medium {
            background-color: #fffbeb !important;
            border-left: 3px solid #fbbf24 !important;
        }
        .semantic-text-a, .semantic-text-b {
            padding: 8px !important;
            font-weight: 500 !important;
        }
        .semantic-description {
            background-color: #f0f9ff !important;
        }
    </style>
    """
    
    # Post-process HTML to add semantic highlighting (only if not using semantic diff table)
    if not using_semantic_diff:
        import re as regex_module
        
        # First, de-emphasize OCR errors
        for ocr_text in ocr_error_phrases:
            if len(ocr_text) > 5:
                escaped = regex_module.escape(ocr_text)
                pattern = f'({escaped})'
                html_table = regex_module.sub(
                    pattern,
                    r'<span class="ocr-error" title="OCR Error (filtered by AI)">\1</span>',
                    html_table,
                    flags=regex_module.IGNORECASE,
                    count=3
                )
        
        # Then, highlight semantic differences
        for phrase in ai_highlight_phrases:
            if len(phrase) > 5:
                escaped = regex_module.escape(phrase)
                pattern = f'({escaped})'
                # Use stronger highlighting for important phrases
                html_table = regex_module.sub(
                    pattern,
                    r'<span class="ai-semantic-highlight" title="Semantic difference identified by AI">\1</span>',
                    html_table,
                    flags=regex_module.IGNORECASE,
                    count=5
                )
    
    # Add AI context header with semantic diff info
    semantic_info = ""
    if using_semantic_diff:
        meaningful_count = len([c for c in semantic_changes if c.get("type") != "ocr_error"])
        ocr_error_count = len([c for c in semantic_changes if c.get("type") == "ocr_error"])
        semantic_info = f"<br><small>📊 <strong>Semantic Diff Mode:</strong> Showing only {meaningful_count} meaningful changes identified by OpenRouter"
        if ocr_error_count > 0:
            semantic_info += f" ({ocr_error_count} OCR errors filtered out)"
        semantic_info += "</small>"
    elif semantic_changes:
        meaningful_count = len([c for c in semantic_changes if c.get("type") != "ocr_error"])
        semantic_info = f"<br><small>📊 Semantic Analysis: {meaningful_count} meaningful changes identified</small>"
    
    diff_mode_text = "Semantic Diff (showing only AI-identified meaningful changes)" if using_semantic_diff else "Standard Diff (all text differences with AI highlights)"
    
    ai_header = f"""
    <div style="background: #f0f9ff; border-left: 4px solid #3b82f6; padding: 12px; margin-bottom: 16px; border-radius: 4px;">
        <strong>🤖 {diff_mode_text}:</strong> Recommends <strong>PDF {recommendation}</strong><br>
        <small style="color: #6b7280;">{reasoning[:120]}{'...' if len(reasoning) > 120 else ''}</small>
        {semantic_info}
    </div>
    """
    
    enhanced_html = ai_css + ai_header + html_table
    
    return JSONResponse({"html": enhanced_html})


def _create_semantic_diff_table(text_a: str, text_b: str, semantic_changes: list, key_differences: list) -> str:
    """
    Create a semantic diff table based on OpenRouter's semantic_changes.
    Shows only the meaningful differences OpenRouter identified, not all text differences.
    """
    import re
    
    # Filter out OCR errors and get only meaningful changes
    meaningful_changes = [c for c in semantic_changes if isinstance(c, dict) and c.get("type") != "ocr_error"]
    
    if not meaningful_changes:
        # If no meaningful changes, fall back to standard diff but show a message
        from difflib import HtmlDiff
        a_lines = text_a.splitlines()
        b_lines = text_b.splitlines()
        hd = HtmlDiff(wrapcolumn=80)
        standard_table = hd.make_table(a_lines, b_lines, context=True, numlines=3)
        # Add a note that semantic_changes weren't available
        note = '<div style="background: #fef3c7; border: 2px solid #f59e0b; padding: 12px; margin-bottom: 16px; border-radius: 4px;"><strong>⚠️ Note:</strong> OpenRouter did not return structured semantic_changes. Showing standard text diff with AI highlights from key_differences.</div>'
        return note + standard_table
    
    # Build HTML table showing semantic changes
    html_parts = []
    html_parts.append('<table class="diff" id="difflib_chg_to0__top" cellspacing="0" cellpadding="0" rules="groups">')
    html_parts.append('<colgroup></colgroup>')
    html_parts.append('<colgroup></colgroup>')
    html_parts.append('<colgroup></colgroup>')
    html_parts.append('<colgroup></colgroup>')
    html_parts.append('<thead>')
    html_parts.append('<tr><th class="diff_next"><br /></th><th colspan="2" class="diff_header">PDF A (OpenRouter Semantic Analysis)</th><th class="diff_next"><br /></th><th colspan="2" class="diff_header">PDF B (OpenRouter Semantic Analysis)</th></tr>')
    html_parts.append('</thead>')
    html_parts.append('<tbody>')
    
    # Group changes by type and importance
    high_importance = [c for c in meaningful_changes if c.get("importance") == "high"]
    medium_importance = [c for c in meaningful_changes if c.get("importance") == "medium"]
    low_importance = [c for c in meaningful_changes if c.get("importance") == "low"]
    
    # Sort by importance
    sorted_changes = high_importance + medium_importance + low_importance
    
    row_num = 0
    for idx, change in enumerate(sorted_changes[:20]):  # Limit to top 20 semantic changes
        change_type = change.get("type", "content_change")
        text_a_snippet = change.get("text_a", "")
        text_b_snippet = change.get("text_b", "")
        description = change.get("description", "")
        importance = change.get("importance", "medium")
        
        # Find line numbers where these snippets appear
        a_lines = text_a.splitlines()
        b_lines = text_b.splitlines()
        
        a_line_num = None
        b_line_num = None
        
        # Find approximate line numbers
        for i, line in enumerate(a_lines, 1):
            if text_a_snippet.lower() in line.lower():
                a_line_num = i
                break
        
        for i, line in enumerate(b_lines, 1):
            if text_b_snippet and text_b_snippet.lower() in line.lower():
                b_line_num = i
                break
        
        # Create table row for this semantic change
        row_num += 1
        importance_class = f"importance-{importance}"
        type_class = f"type-{change_type}"
        
        # Truncate long snippets
        a_display = text_a_snippet[:100] + "..." if len(text_a_snippet) > 100 else text_a_snippet
        b_display = (text_b_snippet[:100] + "..." if text_b_snippet and len(text_b_snippet) > 100 else text_b_snippet) or "(deleted)"
        
        html_parts.append(f'<tr class="semantic-change-row {importance_class} {type_class}">')
        html_parts.append(f'<td class="diff_next" id="from{row_num}_top">{row_num}</td>')
        html_parts.append(f'<td class="diff_header" id="from{row_num}">{a_line_num or "?"}</td>')
        html_parts.append(f'<td class="diff_chg semantic-text-a"><span class="ai-semantic-highlight">{_escape_html(a_display)}</span></td>')
        html_parts.append(f'<td class="diff_next" id="to{row_num}_top">{row_num}</td>')
        html_parts.append(f'<td class="diff_header" id="to{row_num}">{b_line_num or "?"}</td>')
        html_parts.append(f'<td class="diff_chg semantic-text-b"><span class="ai-semantic-highlight">{_escape_html(b_display)}</span></td>')
        html_parts.append('</tr>')
        
        # Add description row if available
        if description:
            html_parts.append(f'<tr class="semantic-description">')
            html_parts.append('<td></td><td></td>')
            html_parts.append(f'<td colspan="4" style="padding: 4px 8px; background: #f0f9ff; font-style: italic; font-size: 11px; color: #1e40af;">📝 {_escape_html(description[:150])}</td>')
            html_parts.append('</tr>')
    
    html_parts.append('</tbody>')
    html_parts.append('</table>')
    
    return ''.join(html_parts)


def _escape_html(text: str) -> str:
    """Escape HTML special characters"""
    if not text:
        return ""
    return (text
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace('"', "&quot;")
            .replace("'", "&#x27;"))


