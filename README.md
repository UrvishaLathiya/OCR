# PDF Comparison Tool

A web app to compare two PDFs using OCR.space for text extraction, show differences, and recommend the better PDF based on completeness, clarity, and consistency.

## Features
- Upload two PDFs (including scanned).
- OCR via OCR.space (free tier).
- Side-by-side diff with color highlighting.
- Similarity percentage and change counts.
- Heuristic recommendation (A or B).
- **AI Model Comparisons**: Compare extracted texts using Gemini and OpenRouter AI models for additional insights.

## Tech
- Backend: FastAPI, httpx
- Frontend: HTML/CSS/JS (no framework)

## Setup
1. Create a virtual environment (Windows cmd):
   ```cmd
   cd C:\Users\Admin\Downloads\OCR
   py -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```

2. Set your API keys (optional but recommended for AI features):
   ```cmd
   set OCR_SPACE_API_KEY=YOUR_KEY_HERE
   set GEMINI_API_KEY=YOUR_GEMINI_KEY_HERE
   set OPENROUTER_API_KEY=YOUR_OPENROUTER_KEY_HERE
   ```
   - **OCR_SPACE_API_KEY**: If not set, the app will use a built-in key for local demo.
   - **GEMINI_API_KEY**: Required for Gemini AI comparison. Get it from [Google AI Studio](https://makersuite.google.com/app/apikey).
   - **OPENROUTER_API_KEY**: Required for OpenRouter AI comparison. Get it from [OpenRouter](https://openrouter.ai/keys).

3. Run the server:
   ```cmd
   uvicorn backend.main:get_app --host 0.0.0.0 --port 8000 --reload
   ```

4. Open in browser:
   ```
   http://localhost:8000/
   ```

## Usage Notes
- Files are processed in a temporary directory and deleted after each request.
- The free OCR.space tier may throttle or rate-limit; errors are shown in the UI.
- Language selection influences OCR accuracy.

## Privacy
- No files are stored after processing completes. All uploads are transient.

## Development
- Backend modules:
  - `backend/ocr_client.py`: OCR.space integration
  - `backend/diff.py`: difflib-based changes and similarity
  - `backend/recommendation.py`: scoring and recommendation
  - `backend/ai_comparison.py`: AI model integrations (Gemini, OpenRouter)
  - `backend/main.py`: FastAPI app and endpoint
- Frontend assets: `templates/index.html`, `static/*`

## AI Comparison
After OCR extraction, the app automatically sends both extracted texts to:
- **Google Gemini**: Uses Gemini Pro model for document comparison analysis
- **OpenRouter**: Uses configurable models (default: GPT-4o-mini) via OpenRouter API

Both models provide:
- Similarity percentage
- Completeness and clarity scores for each PDF
- Recommendation (which PDF is better)
- Key differences list
- Detailed reasoning

Results are displayed side-by-side in the UI for easy comparison of model accuracy.


