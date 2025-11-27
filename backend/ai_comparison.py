import os
import httpx
from typing import Dict, Any, Optional, List
import asyncio


async def _get_available_gemini_models(api_key: str) -> List[str]:
    """
    Get list of available Gemini models for this API key.
    Returns list of model names that support generateContent.
    """
    try:
        url = f"https://generativelanguage.googleapis.com/v1/models?key={api_key}"
        timeout = httpx.Timeout(10.0, connect=5.0)  # Reduced timeout for faster failure
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.get(url)
            if response.status_code == 200:
                data = response.json()
                models = []
                for model in data.get("models", []):
                    name = model.get("name", "")
                    # Extract model name (e.g., "models/gemini-pro" -> "gemini-pro")
                    if "/" in name:
                        model_name = name.split("/")[-1]
                        # Check if model supports generateContent
                        supported_methods = model.get("supportedGenerationMethods", [])
                        if "generateContent" in supported_methods:
                            models.append(model_name)
                return models
            else:
                # If ListModels fails, return empty list (will fallback to gemini-pro)
                return []
    except Exception as e:
        # If any error occurs, return empty list (will fallback to gemini-pro)
        return []


async def compare_with_gemini(text_a: str, text_b: str, api_key: Optional[str] = None) -> Dict[str, Any]:
    """
    Compare two texts using Google Gemini API.
    Returns comparison analysis including similarity, differences, and recommendation.
    """
    if not api_key:
        api_key = os.getenv("GEMINI_API_KEY")
    
    if not api_key:
        return {
            "success": False,
            "error": "GEMINI_API_KEY not set",
            "model": "gemini",
        }
    
    try:
        # Using Gemini API - try multiple endpoints and models for compatibility
        model_name = "gemini-1.5-flash"
        api_version = "v1"
        
        prompt = f"""You are an expert document comparison analyst. Compare the following two texts extracted from PDFs and provide a detailed analysis.

Text A:
{text_a[:8000]}

Text B:
{text_b[:8000]}

Please provide a JSON response with the following structure:
{{
    "similarity_percentage": <0-100>,
    "key_differences": ["difference1", "difference2", ...],
    "recommendation": "A" or "B",
    "reasoning": "brief explanation",
    "completeness_a": <0-100>,
    "completeness_b": <0-100>,
    "clarity_a": <0-100>,
    "clarity_b": <0-100>
}}

Focus on accuracy and provide specific, actionable insights. Return ONLY valid JSON."""

        payload = {
            "contents": [{
                "parts": [{
                    "text": prompt
                }]
            }]
        }
        
        timeout = httpx.Timeout(60.0, connect=20.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            # First, get available models - this is critical for free tier API keys
            available_models = await _get_available_gemini_models(api_key)
            
            # For free tier, only use models that are actually available
            # If ListModels worked, use only those models
            if available_models:
                # Filter to only known good models and prioritize gemini-pro
                known_models = ["gemini-pro", "gemini-1.5-flash", "gemini-1.5-pro"]
                models_to_try = [m for m in available_models if m in known_models]
                # Always try gemini-pro first if available
                if "gemini-pro" in models_to_try:
                    models_to_try.remove("gemini-pro")
                    models_to_try.insert(0, "gemini-pro")
            else:
                # If ListModels failed, only try gemini-pro (safest for free tier)
                models_to_try = ["gemini-pro"]
            
            # For Google AI Studio free tier API keys, use v1 API only (v1beta not supported)
            endpoints_to_try = [
                (f"https://generativelanguage.googleapis.com/v1/models/{model}:generateContent?key={api_key}", model)
                for model in models_to_try
            ]
            
            response = None
            used_model = None
            last_error = None
            
            for url, model in endpoints_to_try:
                try:
                    response = await client.post(url, json=payload)
                    if response.status_code == 200:
                        model_name = model
                        used_model = model
                        break
                    elif response.status_code == 404:
                        # Model not available, try next one
                        last_error = f"Model {model} not available (404)"
                        continue
                    else:
                        # Other error, save it but continue trying
                        try:
                            error_data = response.json()
                            last_error = error_data.get("error", {}).get("message", f"HTTP {response.status_code}")
                        except:
                            last_error = f"HTTP {response.status_code}"
                        continue
                except Exception as e:
                    last_error = str(e)
                    continue
            
            # If all attempts failed, return error
            if not response or response.status_code != 200:
                if not response:
                    return {
                        "success": False,
                        "error": "Failed to connect to Gemini API. Please check your API key and internet connection.",
                        "model": "gemini",
                    }
                
                # Extract error details from the last failed response
                error_detail = ""
                try:
                    error_data = response.json()
                    error_detail = error_data.get("error", {}).get("message", "")
                except:
                    try:
                        error_detail = response.text[:200] if hasattr(response, 'text') else ""
                    except:
                        pass
                
                error_msg = f"API error: HTTP {response.status_code}"
                if error_detail:
                    error_msg += f" - {error_detail}"
                else:
                    error_msg += ". Please verify your GEMINI_API_KEY is correct and has proper permissions."
                
                # Add info about which models were tried
                if models_to_try:
                    error_msg += f" Tried models: {', '.join(models_to_try)}"
                
                return {
                    "success": False,
                    "error": error_msg,
                    "model": f"gemini ({used_model or 'unknown'})",
                }
        
        data = response.json()
        candidates = data.get("candidates", [])
        if not candidates:
            return {
                "success": False,
                "error": "No response from Gemini",
                "model": "gemini",
            }
        
        content = candidates[0].get("content", {})
        parts = content.get("parts", [])
        if not parts:
            return {
                "success": False,
                "error": "Empty response from Gemini",
                "model": "gemini",
            }
        
        text_response = parts[0].get("text", "")
        
        # Try to extract JSON from response
        import json
        import re
        
        # Look for JSON in the response
        json_match = re.search(r'\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}', text_response, re.DOTALL)
        if json_match:
            try:
                parsed = json.loads(json_match.group())
                return {
                    "success": True,
                    "model": f"gemini ({used_model or model_name})",
                    "raw_response": text_response,
                    "analysis": parsed,
                }
            except json.JSONDecodeError:
                pass
        
        # Fallback: return raw response
        return {
            "success": True,
            "model": f"gemini ({used_model or model_name})",
            "raw_response": text_response,
            "analysis": {
                "similarity_percentage": None,
                "key_differences": [],
                "recommendation": None,
                "reasoning": text_response[:500],
            },
        }
        
    except Exception as e:
        return {
            "success": False,
            "error": f"Exception: {str(e)}",
            "model": "gemini",
        }


async def compare_with_openrouter(text_a: str, text_b: str, api_key: Optional[str] = None, model: str = "openai/gpt-4o-mini") -> Dict[str, Any]:
    """
    Compare two texts using OpenRouter API.
    Returns comparison analysis including similarity, differences, and recommendation.
    """
    if not api_key:
        api_key = os.getenv("OPENROUTER_API_KEY")
    
    if not api_key:
        return {
            "success": False,
            "error": "OPENROUTER_API_KEY not set",
            "model": model,
        }
    
    try:
        url = "https://openrouter.ai/api/v1/chat/completions"
        
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        
        prompt = f"""You are an expert document comparison analyst. Compare the following two texts extracted from PDFs and provide a detailed analysis.

Text A:
{text_a[:8000]}

Text B:
{text_b[:8000]}

Please provide a JSON response with the following structure:
{{
    "similarity_percentage": <0-100>,
    "key_differences": ["difference1", "difference2", ...],
    "recommendation": "A" or "B",
    "reasoning": "brief explanation",
    "completeness_a": <0-100>,
    "completeness_b": <0-100>,
    "clarity_a": <0-100>,
    "clarity_b": <0-100>,
    "semantic_changes": [
        {{
            "type": "content_change" | "wording_change" | "addition" | "deletion" | "ocr_error",
            "text_a": "exact text snippet from Text A",
            "text_b": "exact text snippet from Text B or null if deletion",
            "importance": "high" | "medium" | "low",
            "description": "semantic description of what changed"
        }}
    ]
}}

For semantic_changes:
- Include only MEANINGFUL differences (ignore obvious OCR errors like "testin$" vs "testing")
- Group related changes together
- Focus on content changes, not formatting or minor typos
- Provide exact text snippets that differ
- Mark OCR errors with type "ocr_error" so they can be filtered
- Mark importance: "high" for major content changes, "medium" for wording changes, "low" for minor variations

Focus on accuracy and provide specific, actionable insights. Return ONLY valid JSON."""

        payload = {
            "model": model,
            "messages": [
                {
                    "role": "system",
                    "content": "You are a helpful assistant that provides document comparison analysis in JSON format."
                },
                {
                    "role": "user",
                    "content": prompt
                }
            ],
            "temperature": 0.3,
            "response_format": {"type": "json_object"},
        }
        
        timeout = httpx.Timeout(30.0, connect=10.0)  # Reduced timeout to prevent hanging
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(url, json=payload, headers=headers)
        
        if response.status_code != 200:
            error_text = response.text
            return {
                "success": False,
                "error": f"API error: HTTP {response.status_code} - {error_text[:200]}",
                "model": model,
            }
        
        data = response.json()
        choices = data.get("choices", [])
        if not choices:
            return {
                "success": False,
                "error": "No response from OpenRouter",
                "model": model,
            }
        
        message = choices[0].get("message", {})
        content = message.get("content", "")
        
        # Parse JSON response
        import json
        try:
            parsed = json.loads(content)
            return {
                "success": True,
                "model": model,
                "raw_response": content,
                "analysis": parsed,
            }
        except json.JSONDecodeError:
            return {
                "success": True,
                "model": model,
                "raw_response": content,
                "analysis": {
                    "similarity_percentage": None,
                    "key_differences": [],
                    "recommendation": None,
                    "reasoning": content[:500],
                },
            }
        
    except Exception as e:
        return {
            "success": False,
            "error": str(e),
            "model": model,
        }


async def compare_with_all_models(text_a: str, text_b: str) -> Dict[str, Any]:
    """
    Compare texts using OpenRouter only.
    Returns results from OpenRouter model.
    """
    # Only use OpenRouter
    try:
        openrouter_result = await compare_with_openrouter(text_a, text_b)
    except Exception as e:
        openrouter_result = {
            "success": False,
            "error": str(e),
            "model": "openrouter",
        }
    
    return {
        "openrouter": openrouter_result,
    }

