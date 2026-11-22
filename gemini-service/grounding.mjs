/* Response parsing and grounding checks. A model output is never trusted
 * verbatim: cited paths must exist in the supplied repository context. */

export function parseJsonObject(raw) {
  if (typeof raw !== 'string' || !raw.trim()) throw new Error('The AI response was empty.');
  let text = raw.trim().replace(/^```(?:json)?\s*/i, '').replace(/\s*```$/, '');
  try {
    const value = JSON.parse(text);
    if (value && typeof value === 'object' && !Array.isArray(value)) return value;
  } catch (_) {
    /* fall through */
  }
  const start = text.indexOf('{');
  if (start === -1) throw new Error('The AI response did not contain a JSON object.');
  try {
    const value = JSON.parse(text.slice(start, text.lastIndexOf('}') + 1));
    if (value && typeof value === 'object' && !Array.isArray(value)) return value;
  } catch (_) {
    /* fall through */
  }
  throw new Error('The AI response contained malformed JSON.');
}

function stringList(value, limit = 20) {
  if (!Array.isArray(value)) return [];
  return value
    .filter((item) => typeof item === 'string' && item.trim())
    .slice(0, limit)
    .map((item) => item.trim().slice(0, 500));
}

function cleanText(value, limit = 12000) {
  if (typeof value !== 'string') return '';
  return value.trim().slice(0, limit);
}

export function allowedPathsFrom(context) {
  if (!context || typeof context !== 'object') return new Set();
  const paths = new Set();
  for (const item of context.allowedPaths || []) if (typeof item === 'string') paths.add(item);
  for (const item of context.fileTree || []) if (typeof item === 'string') paths.add(item);
  return paths;
}

/** Replace backticked paths that are not in the loaded context with UNKNOWN. */
export function sanitizeAnswer(answer, allowedPaths) {
  const ungrounded = new Set();
  const cleaned = String(answer || '').replace(/`([^`\n]+)`/g, (match, token) => {
    const value = String(token).trim();
    const looksLikePath = value.includes('/') || /^[\w.-]+\.(py|js|jsx|ts|tsx|json|md|yml|yaml|toml|txt|go|rs|java|rb|php|css|html|sql|sh)$/i.test(value);
    if (!looksLikePath) return match;
    const normalised = value.replace(/^\.\//, '').replace(/:\d+(:\d+)?$/, '');
    if (allowedPaths.has(normalised)) return `\`${normalised}\``;
    ungrounded.add(value);
    return 'UNKNOWN (path not loaded)';
  });
  return { answer: cleaned, ungroundedPaths: [...ungrounded] };
}

export function normalizeAskResponse(payload, context) {
  const allowed = allowedPathsFrom(context);
  const rawAnswer = cleanText(payload.answer);
  const sanitized = sanitizeAnswer(rawAnswer, allowed);
  const references = stringList(payload.references, 20).filter((path) => allowed.has(path.replace(/^\.\//, '')));
  const warnings = [...sanitized.ungroundedPaths.map((path) => `Removed an ungrounded path citation: ${path}`)];
  if (references.length === 0 && sanitized.answer) {
    warnings.push('The model did not cite a loaded repository path; treat this answer as general guidance.');
  }
  return {
    answer: sanitized.answer,
    references: [...new Set(references)],
    assumptions: stringList(payload.assumptions),
    unknown: stringList(payload.unknown),
    warnings,
  };
}

function firstText(payload, keys) {
  for (const key of keys) {
    const value = payload && payload[key];
    if (typeof value === 'string' && value.trim()) return value;
    if (value && typeof value === 'object') {
      const nested = firstText(value, ['text', 'content', 'markdown', 'body', 'value']);
      if (nested) return nested;
    }
  }
  return '';
}

export function normalizePrResponse(payload) {
  const content = firstText(payload, [
    'content', 'text', 'markdown', 'body', 'post', 'document',
    'pressRelease', 'linkedInPost', 'pitch', 'mediaKit', 'introduction',
  ]);
  return {
    content: cleanText(content),
    verifiedFacts: stringList(payload.verifiedFacts),
    unknowns: stringList(payload.unknowns || payload.unknown),
    userClaimsUsed: stringList(payload.userClaimsUsed),
  };
}
