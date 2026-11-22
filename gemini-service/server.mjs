/* RepoRead AI Gemini service.
 *
 * This is a loopback-only Node.js service that uses the official
 * @google/genai JavaScript SDK. The Flask application is the only intended
 * caller; API keys never reach the browser.
 */

import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { GoogleGenAI } from '@google/genai';
import {
  ROLES,
  PR_MODULES,
  TONES,
  LENGTHS,
  systemInstructionFor,
  systemInstructionForPr,
  buildAskPrompt,
  buildPrPrompt,
} from './prompts.mjs';
import { parseJsonObject, normalizeAskResponse, normalizePrResponse } from './grounding.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const MAX_BODY_BYTES = 2 * 1024 * 1024;

class ServiceError extends Error {
  constructor(status, code, message) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

function loadLocalEnv() {
  const root = path.resolve(HERE, '..');
  for (const file of ['.env.local', '.env']) {
    const full = path.join(root, file);
    if (!fs.existsSync(full)) continue;
    const text = fs.readFileSync(full, 'utf8');
    for (const line of text.split(/\r?\n/)) {
      const trimmed = line.trim();
      if (!trimmed || trimmed.startsWith('#')) continue;
      const index = trimmed.indexOf('=');
      if (index < 1) continue;
      const key = trimmed.slice(0, index).trim();
      const value = trimmed.slice(index + 1).trim().replace(/^["']|["']$/g, '');
      if (key && process.env[key] === undefined) process.env[key] = value;
    }
  }
}

loadLocalEnv();

const API_KEY = (process.env.GEMINI_API_KEY || '').trim();
const MODEL = (process.env.GEMINI_MODEL || 'gemini-2.5-flash').trim();
const FALLBACK_MODELS = ['gemini-3.6-flash', 'gemini-3.5-flash-lite', 'gemini-2.5-flash', 'gemini-2.0-flash'];
const PORT = Number(process.env.GEMINI_SERVICE_PORT || 5051);
let client = null;

function modelCandidates() {
  const out = [];
  for (const m of [MODEL, ...FALLBACK_MODELS]) {
    const name = String(m || '').trim();
    if (name && !out.includes(name)) out.push(name);
  }
  return out;
}

function getClient() {
  if (!API_KEY) {
    throw new ServiceError(
      503,
      'gemini_key_missing',
      'GEMINI_API_KEY is not configured. Add it to .env.local in the project root and restart the app.'
    );
  }
  if (!client) client = new GoogleGenAI({ apiKey: API_KEY });
  return client;
}

function safeErrorDetail(message) {
  let detail = String(message || '').slice(0, 300);
  if (API_KEY) detail = detail.split(API_KEY).join('[redacted]');
  return detail.replace(/(key|token)=[^\s&]+/gi, '$1=[redacted]');
}

function translateSdkError(error, modelName = MODEL) {
  const message = String(error && error.message ? error.message : 'Gemini request failed.');
  const status = Number(error && error.status ? error.status : 0);
  const lower = message.toLowerCase();
  if (status === 429 || lower.includes('rate limit') || lower.includes('quota')) {
    return new ServiceError(429, 'gemini_rate_limit', `Gemini rate limit or quota was reached for ${modelName}. Wait and retry, or check your API plan.`);
  }
  if (status === 401 || status === 403 || lower.includes('api key') || lower.includes('api_key') || lower.includes('unauthenticated')) {
    return new ServiceError(401, 'gemini_auth_failed', 'Gemini rejected the configured API key. Check GEMINI_API_KEY on the server.');
  }
  if (status === 404 || lower.includes('not found')) {
    return new ServiceError(502, 'gemini_model_unavailable', `Gemini could not find model ${modelName}. Check GEMINI_MODEL.`);
  }
  if (lower.includes('timeout') || lower.includes('timed out')) {
    return new ServiceError(504, 'gemini_timeout', `Gemini did not respond in time for ${modelName}. Try again shortly.`);
  }
  return new ServiceError(502, 'gemini_unavailable', `Gemini could not generate a response from ${modelName}. Details: ${safeErrorDetail(message)}`);
}

function isTransientGeminiError(error) {
  const status = Number(error && error.status ? error.status : 0);
  const message = String(error && error.message ? error.message : '');
  return status === 503 || status === 429 ||
    /high demand|unavailable|rate limit|quota|timeout|timed out/i.test(message);
}

function delay(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function generateJson(system, prompt, maxOutputTokens = 16384) {
  const ai = getClient();
  const models = modelCandidates();
  let lastError;

  for (let i = 0; i < models.length; i += 1) {
    const modelName = models[i];
    const attempts = 2;
    for (let attempt = 1; attempt <= attempts; attempt += 1) {
      let response;
      try {
        response = await ai.models.generateContent({
          model: modelName,
          contents: prompt,
          config: {
            systemInstruction: system,
            temperature: 0.2,
            maxOutputTokens,
            thinkingConfig: { thinkingLevel: 'minimal' },
            responseMimeType: 'application/json',
          },
        });
      } catch (error) {
        lastError = error;
        const translated = translateSdkError(error, modelName);
        console.error(`Gemini request failed (${modelName}, attempt ${attempt}/${attempts}): ${translated.code}`);
        const canFallbackModel = i < models.length - 1 && (isTransientGeminiError(error) || translated.code === 'gemini_model_unavailable');
        if (isTransientGeminiError(error) && attempt < attempts) {
          await delay(attempt * 1500);
          continue;
        }
        if (canFallbackModel) {
          console.warn(`Falling back from ${modelName} to ${models[i + 1]}`);
          break;
        }
        throw translated;
      }

      const text = typeof response?.text === 'function' ? response.text() : response?.text;
      if (!text || !String(text).trim()) {
        lastError = new ServiceError(502, 'gemini_empty_response', `Gemini returned an empty response from ${modelName}.`);
        if (attempt < attempts) {
          await delay(attempt * 1500);
          continue;
        }
        if (i < models.length - 1) {
          console.warn(`Empty response from ${modelName}, falling back to ${models[i + 1]}`);
          break;
        }
        throw lastError;
      }
      try {
        return { payload: parseJsonObject(String(text)), model: modelName };
      } catch (error) {
        throw new ServiceError(502, 'gemini_bad_response', error.message || `Gemini returned an unexpected response from ${modelName}.`);
      }
    }
  }
  throw translateSdkError(lastError, models[models.length - 1] || MODEL);
}

function readBody(request) {
  return new Promise((resolve, reject) => {
    let size = 0;
    const chunks = [];
    request.on('data', (chunk) => {
      size += chunk.length;
      if (size > MAX_BODY_BYTES) {
        reject(new ServiceError(413, 'payload_too_large', 'The request body is too large.'));
        request.destroy();
        return;
      }
      chunks.push(chunk);
    });
    request.on('end', () => {
      try {
        resolve(chunks.length ? JSON.parse(Buffer.concat(chunks).toString('utf8')) : {});
      } catch (_) {
        reject(new ServiceError(400, 'invalid_request', 'Send a valid JSON request body.'));
      }
    });
    request.on('error', reject);
  });
}

function send(response, status, payload) {
  const body = JSON.stringify(payload);
  response.writeHead(status, {
    'Content-Type': 'application/json; charset=utf-8',
    'Content-Length': Buffer.byteLength(body),
    'Cache-Control': 'no-store',
    'X-Content-Type-Options': 'nosniff',
  });
  response.end(body);
}

function validateAsk(body) {
  if (!body || typeof body !== 'object') throw new ServiceError(400, 'invalid_request', 'Send a JSON body.');
  const question = typeof body.question === 'string' ? body.question.trim() : '';
  if (!question || question.length > 500) throw new ServiceError(400, 'invalid_question', 'The question must be 1-500 characters.');
  const role = Object.values(ROLES).includes(body.role) ? body.role : ROLES.student;
  if (!body.repoContext || typeof body.repoContext !== 'object') {
    throw new ServiceError(400, 'missing_context', 'A repository context is required for grounded answers.');
  }
  return { question, role, repoContext: body.repoContext, chatHistory: Array.isArray(body.chatHistory) ? body.chatHistory : [] };
}

function validatePr(body) {
  if (!body || typeof body !== 'object') throw new ServiceError(400, 'invalid_request', 'Send a JSON body.');
  const moduleKey = String(body.module || '');
  if (!Object.prototype.hasOwnProperty.call(PR_MODULES, moduleKey)) {
    throw new ServiceError(400, 'invalid_module', 'Choose a supported PR content module.');
  }
  if (!body.repoContext || typeof body.repoContext !== 'object') {
    throw new ServiceError(400, 'missing_context', 'A repository context is required for grounded PR content.');
  }
  return {
    moduleKey,
    tone: TONES.includes(body.tone) ? body.tone : 'professional',
    length: LENGTHS.includes(body.length) ? body.length : 'standard',
    repoContext: body.repoContext,
    userDetails: typeof body.userDetails === 'string' ? body.userDetails.slice(0, 4000) : '',
  };
}

async function handle(request, response) {
  const url = new URL(request.url || '/', `http://${request.headers.host || '127.0.0.1'}`);
  if (url.pathname === '/health' && request.method === 'GET') {
    send(response, 200, { status: 'ok', service: 'reporead-gemini', configured: Boolean(API_KEY), model: MODEL });
    return;
  }
  if (url.pathname === '/ask' && request.method === 'POST') {
    const input = validateAsk(await readBody(request));
    const { payload, model } = await generateJson(
      systemInstructionFor(input.role),
      buildAskPrompt({ question: input.question, context: input.repoContext, chatHistory: input.chatHistory })
    );
    const result = normalizeAskResponse(payload, input.repoContext);
    if (!result.answer) throw new ServiceError(502, 'gemini_bad_response', 'Gemini returned no answer text.');
    send(response, 200, { ...result, model, role: input.role, grounded: true });
    return;
  }
  if (url.pathname === '/pr/generate' && request.method === 'POST') {
    const input = validatePr(await readBody(request));
    const { payload, model } = await generateJson(
      systemInstructionForPr(),
      buildPrPrompt({ moduleKey: input.moduleKey, tone: input.tone, length: input.length, context: input.repoContext, userDetails: input.userDetails }),
      16384
    );
    const result = normalizePrResponse(payload);
    if (!result.content) {
      const keys = Object.keys(payload || {}).join(', ') || 'none';
      const sample = safeErrorDetail(JSON.stringify(payload || {}));
      throw new ServiceError(502, 'gemini_bad_response', `Gemini returned no content. JSON keys: ${keys}. Sample: ${sample}`);
    }
    send(response, 200, { ...result, model, module: input.moduleKey, tone: input.tone, length: input.length, grounded: true });
    return;
  }
  send(response, 404, { error: { code: 'not_found', message: 'That Gemini service endpoint does not exist.' } });
}

const server = http.createServer((request, response) => {
  handle(request, response).catch((error) => {
    const serviceError = error instanceof ServiceError
      ? error
      : new ServiceError(500, 'internal_error', 'The Gemini service encountered an internal error.');
    send(response, serviceError.status, { error: { code: serviceError.code, message: serviceError.message } });
  });
});

server.listen(PORT, '127.0.0.1', () => {
  console.log(`RepoRead Gemini service listening on http://127.0.0.1:${PORT} (model ${MODEL}, key ${API_KEY ? 'configured' : 'missing'})`);
});

for (const signal of ['SIGINT', 'SIGTERM']) {
  process.on(signal, () => server.close(() => process.exit(0)));
}

export { server };
