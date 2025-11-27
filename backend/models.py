from typing import List, Dict, Any, Optional
from pydantic import BaseModel


class AIComparisonResult(BaseModel):
    success: bool
    model: str
    error: Optional[str] = None
    raw_response: Optional[str] = None
    analysis: Optional[Dict[str, Any]] = None


class CompareResponse(BaseModel):
    sessionId: str
    similarityPercentage: float
    changes: List[Dict[str, Any]]
    summary: Dict[str, int]
    ocrA: Dict[str, Any]
    ocrB: Dict[str, Any]
    evaluation: Dict[str, Any]
    htmlDiff: str | None = None
    aiComparisons: Optional[Dict[str, Any]] = None


