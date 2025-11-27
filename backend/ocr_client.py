import os
from typing import Tuple, Dict, Any
import httpx


OCR_SPACE_ENDPOINT = "https://api.ocr.space/parse/image"


async def extract_text_from_pdf(file_path: str, api_key: str, language: str = "eng", *, fast: bool = True) -> Tuple[str, Dict[str, Any]]:
    headers = {"apikey": api_key}
    # OCR.space expects multipart/form-data with the file
    data = {
        "language": language,
        # Fast mode: reduce payload and choose lighter engine
        "isOverlayRequired": "false" if fast else "true",
        "OCREngine": "1" if fast else "2",
        "scale": "false" if fast else "true",
        "detectOrientation": "true",
        "isTable": "false",
        "filetype": "PDF",
    }

    file_name = os.path.basename(file_path)

    timeout = httpx.Timeout(60.0, connect=20.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        with open(file_path, "rb") as f:
            files = {"file": (file_name, f, "application/pdf")}
            resp = await client.post(OCR_SPACE_ENDPOINT, headers=headers, data=data, files=files)

    if resp.status_code != 200:
        raise Exception(f"OCR API error: HTTP {resp.status_code}")

    payload = resp.json()
    if not payload.get("IsErroredOnProcessing") and payload.get("ParsedResults"):
        parsed_text_parts = []
        overlay_stats = {
            "pageCount": 0,
            "lineCount": 0,
            "wordCount": 0,
        }
        for result in payload.get("ParsedResults", []):
            parsed_text_parts.append(result.get("ParsedText", ""))
            overlay = result.get("TextOverlay") or {}
            if overlay:
                lines = overlay.get("Lines") or []
                words = sum(len(line.get("Words") or []) for line in lines)
                overlay_stats["pageCount"] += 1
                overlay_stats["lineCount"] += len(lines)
                overlay_stats["wordCount"] += words
            else:
                overlay_stats["pageCount"] += 1

        full_text = "\n".join(parsed_text_parts)
        meta = {
            "ocrExitCode": payload.get("OCRExitCode"),
            "isErrored": payload.get("IsErroredOnProcessing", False),
            "errorMessage": payload.get("ErrorMessage") or "",
            "processingTimeMs": payload.get("ProcessingTimeInMilliseconds"),
            "overlayStats": overlay_stats,
            "textLength": len(full_text),
        }
        return full_text, meta

    # Error case
    error_message = payload.get("ErrorMessage") or payload.get("ErrorDetails") or "Unknown OCR error"
    meta = {
        "ocrExitCode": payload.get("OCRExitCode"),
        "isErrored": True,
        "errorMessage": error_message,
        "processingTimeMs": payload.get("ProcessingTimeInMilliseconds"),
        "overlayStats": {"pageCount": 0, "lineCount": 0, "wordCount": 0},
        "textLength": 0,
    }
    return "", meta


