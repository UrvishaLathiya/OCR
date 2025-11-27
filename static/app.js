const form = document.getElementById('compare-form');
const progressEl = document.getElementById('progress');
const errorEl = document.getElementById('error');
const resultsEl = document.getElementById('results');

const simEl = document.getElementById('similarity');
const changesCountEl = document.getElementById('changes-count');
const recommendedEl = document.getElementById('recommended');

const aComplete = document.getElementById('a-complete');
const aClarity = document.getElementById('a-clarity');
const aConsistency = document.getElementById('a-consistency');
const aTotal = document.getElementById('a-total');
const bComplete = document.getElementById('b-complete');
const bClarity = document.getElementById('b-clarity');
const bConsistency = document.getElementById('b-consistency');
const bTotal = document.getElementById('b-total');

const textAEl = document.getElementById('textA');
const textBEl = document.getElementById('textB');
const htmlDiffEl = document.getElementById('htmlDiff');
const downloadBtn = document.getElementById('downloadReport');
const genVisualBtn = document.getElementById('genVisual');
const genAIVisualBtn = document.getElementById('genAIVisual');
const aiResultsEl = document.getElementById('aiResults');

let lastSessionId = null;

function show(el) { el.classList.remove('hidden'); }
function hide(el) { el.classList.add('hidden'); }
function setText(el, v) { el.textContent = v; }

function renderDiff(changes) {
  const aParts = [];
  const bParts = [];
  const toSpan = (cls, text) => `<span class="${cls}">${escapeHtml(text)}</span>`;

  for (const c of changes) {
    if (c.tag === 'equal') {
      aParts.push(escapeHtml(c.aText));
      bParts.push(escapeHtml(c.bText));
    } else if (c.tag === 'replace') {
      aParts.push(toSpan('diff-modified', c.aText));
      bParts.push(toSpan('diff-modified', c.bText));
    } else if (c.tag === 'delete') {
      aParts.push(toSpan('diff-removed', c.aText));
    } else if (c.tag === 'insert') {
      bParts.push(toSpan('diff-added', c.bText));
    }
  }

  textAEl.innerHTML = aParts.join('\n');
  textBEl.innerHTML = bParts.join('\n');
}

function escapeHtml(unsafe) {
  return (unsafe || '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;');
}

form.addEventListener('submit', async (e) => {
  e.preventDefault();
  hide(errorEl);
  hide(resultsEl);
  show(progressEl);

  const fd = new FormData();
  const pdfA = document.getElementById('pdfA').files[0];
  const pdfB = document.getElementById('pdfB').files[0];
  const language = document.getElementById('language').value;
  const wComp = document.getElementById('w-completeness').value;
  const wClar = document.getElementById('w-clarity').value;
  const wCons = document.getElementById('w-consistency').value;
  const fast = document.getElementById('fast').checked ? 'true' : 'false';

  if (!pdfA || !pdfB) {
    hide(progressEl);
    setText(errorEl, 'Please choose both PDF files.');
    show(errorEl);
    return;
  }

  fd.append('pdf_a', pdfA);
  fd.append('pdf_b', pdfB);
  fd.append('language', language);
  fd.append('weight_completeness', wComp);
  fd.append('weight_clarity', wClar);
  fd.append('weight_consistency', wCons);
  fd.append('fast', fast);
  fd.append('include_visual', 'false');

  try {
    const resp = await fetch('/api/compare', {
      method: 'POST',
      body: fd
    });
    if (!resp.ok) {
      const err = await resp.json().catch(() => ({}));
      throw new Error(err.detail || `Request failed (${resp.status})`);
    }
    const data = await resp.json();

    setText(simEl, `${data.similarityPercentage}%`);
    setText(changesCountEl, `${data.summary.added + data.summary.removed + data.summary.modified}`);
    setText(recommendedEl, `PDF ${data.evaluation.recommended}`);

    const scoresA = data.evaluation.scores.A;
    const scoresB = data.evaluation.scores.B;
    setText(aComplete, `${scoresA.completeness}`);
    setText(aClarity, `${scoresA.clarity}`);
    setText(aConsistency, `${scoresA.consistency}`);
    setText(aTotal, `${scoresA.total}`);
    setText(bComplete, `${scoresB.completeness}`);
    setText(bClarity, `${scoresB.clarity}`);
    setText(bConsistency, `${scoresB.consistency}`);
    setText(bTotal, `${scoresB.total}`);

    renderDiff(data.changes);
    htmlDiffEl.innerHTML = '';

    // Display AI comparison results
    if (data.aiComparisons) {
      renderAIResults(data.aiComparisons);
    }

    // Store session ID for later use (for visual diff generation)
    lastSessionId = data.sessionId;
    console.log('Session ID stored:', lastSessionId);

    hide(progressEl);
    show(resultsEl);
  } catch (err) {
    hide(progressEl);
    const errorMsg = err.message || String(err);
    console.error('Comparison error:', err);
    setText(errorEl, errorMsg);
    show(errorEl);
  }
});

if (downloadBtn) {
  downloadBtn.addEventListener('click', () => {
    if (!lastSessionId) return;
    const url = `/api/report?sessionId=${encodeURIComponent(lastSessionId)}`;
    const a = document.createElement('a');
    a.href = url;
    a.download = `report-${lastSessionId}.pdf`;
    document.body.appendChild(a);
    a.click();
    a.remove();
  });
}

if (genVisualBtn) {
  genVisualBtn.addEventListener('click', async () => {
    if (!lastSessionId) return;
    htmlDiffEl.innerHTML = 'Generating visual diff...';
    try {
      const resp = await fetch(`/api/visual-diff?sessionId=${encodeURIComponent(lastSessionId)}`);
      const data = await resp.json();
      htmlDiffEl.innerHTML = data.html || '';
    } catch (e) {
      htmlDiffEl.innerHTML = 'Failed to generate visual diff.';
    }
  });
}

if (genAIVisualBtn) {
  genAIVisualBtn.addEventListener('click', async () => {
    if (!lastSessionId) {
      htmlDiffEl.innerHTML = 'Error: No session ID available. Please run comparison first.';
      return;
    }
    console.log('Generating AI visual diff for session:', lastSessionId);
    htmlDiffEl.innerHTML = 'Generating AI-powered visual diff...';
    try {
      const resp = await fetch(`/api/ai-visual-diff?sessionId=${encodeURIComponent(lastSessionId)}`);
      if (!resp.ok) {
        const error = await resp.json().catch(() => ({}));
        console.error('AI visual diff error:', error);
        throw new Error(error.detail || `Request failed (${resp.status})`);
      }
      const data = await resp.json();
      htmlDiffEl.innerHTML = data.html || '';
    } catch (e) {
      console.error('AI visual diff exception:', e);
      htmlDiffEl.innerHTML = `Failed to generate AI visual diff: ${e.message || String(e)}`;
    }
  });
}

function renderAIResults(aiComparisons) {
  if (!aiResultsEl) return;
  
  aiResultsEl.innerHTML = '';
  
  // Render OpenRouter results (only model now)
  if (aiComparisons.openrouter) {
    const openrouterCard = createAIModelCard(aiComparisons.openrouter, 'OpenRouter');
    aiResultsEl.appendChild(openrouterCard);
  }
  
  // Show the AI comparisons section if we have results
  const aiSection = document.querySelector('.ai-comparisons');
  if (aiSection && aiComparisons.openrouter) {
    aiSection.classList.remove('hidden');
  }
}

function createAIModelCard(result, modelName) {
  const card = document.createElement('div');
  card.className = `ai-model-card ${result.success ? 'success' : 'error'}`;
  
  const statusClass = result.success ? 'success' : 'error';
  const statusText = result.success ? '✓ Success' : '✗ Error';
  
  let content = `
    <h3>${modelName}</h3>
    <div class="model-status ${statusClass}">${statusText}</div>
  `;
  
  if (result.success && result.analysis) {
    const analysis = result.analysis;
    
    // Similarity percentage
    if (analysis.similarity_percentage !== null && analysis.similarity_percentage !== undefined) {
      content += `
        <div class="ai-metric">
          <strong>Similarity:</strong> ${analysis.similarity_percentage}%
        </div>
      `;
    }
    
    // Completeness scores
    if (analysis.completeness_a !== null && analysis.completeness_b !== null) {
      content += `
        <div class="ai-metric">
          <strong>Completeness:</strong> PDF A: ${analysis.completeness_a}% | PDF B: ${analysis.completeness_b}%
        </div>
      `;
    }
    
    // Clarity scores
    if (analysis.clarity_a !== null && analysis.clarity_b !== null) {
      content += `
        <div class="ai-metric">
          <strong>Clarity:</strong> PDF A: ${analysis.clarity_a}% | PDF B: ${analysis.clarity_b}%
        </div>
      `;
    }
    
    // Recommendation
    if (analysis.recommendation) {
      content += `
        <div class="ai-recommendation">
          <strong>Recommended:</strong> PDF ${analysis.recommendation}
          ${analysis.reasoning ? `<br><small>${escapeHtml(analysis.reasoning)}</small>` : ''}
        </div>
      `;
    }
    
    // Key differences
    if (analysis.key_differences && Array.isArray(analysis.key_differences) && analysis.key_differences.length > 0) {
      content += `
        <div class="ai-differences">
          <strong>Key Differences:</strong>
          <ul>
            ${analysis.key_differences.map(diff => `<li>${escapeHtml(diff)}</li>`).join('')}
          </ul>
        </div>
      `;
    }
    
    // Raw response (collapsible)
    if (result.raw_response) {
      content += `
        <details style="margin-top: 12px;">
          <summary style="cursor: pointer; color: #3b82f6; font-weight: 600;">View Full Response</summary>
          <pre style="margin-top: 8px; padding: 8px; background: #fff; border-radius: 4px; white-space: pre-wrap; font-size: 11px; max-height: 200px; overflow-y: auto;">${escapeHtml(result.raw_response)}</pre>
        </details>
      `;
    }
  } else if (result.error) {
    content += `
      <div class="ai-error">
        <strong>Error:</strong> ${escapeHtml(result.error)}
      </div>
    `;
  } else {
    content += `
      <div class="ai-error">
        <strong>No analysis available</strong>
      </div>
    `;
  }
  
  card.innerHTML = content;
  return card;
}


