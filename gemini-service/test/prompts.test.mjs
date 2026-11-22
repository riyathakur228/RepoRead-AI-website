import test from 'node:test';
import assert from 'node:assert/strict';
import { systemInstructionFor, buildAskPrompt, buildPrPrompt, serializeContext, ROLES, PR_MODULES } from '../prompts.mjs';
import { parseJsonObject, normalizeAskResponse, sanitizeAnswer } from '../grounding.mjs';

const context = {
  allowedPaths: ['src/index.ts', 'package.json'],
  fileTree: ['src/index.ts', 'package.json'],
  repository: { full_name: 'owner/repo' },
  tree: { name: 'repo', children: [{ path: 'src', type: 'folder' }] },
};

test('student and mentor instructions are different and role-specific', () => {
  const student = systemInstructionFor(ROLES.student);
  const mentor = systemInstructionFor(ROLES.mentor);
  assert.notEqual(student, mentor);
  assert.match(student, /beginner|Student/i);
  assert.match(mentor, /Mentor|module boundaries/i);
  assert.match(mentor, /Do not explain basic programming concepts/i);
});

test('prompts embed the grounded context and role requirements', () => {
  const ask = buildAskPrompt({ question: 'Where does it start?', context, chatHistory: [{ role: 'user', message: 'hi' }] });
  assert.match(ask, /Where does it start\?/);
  assert.match(ask, /owner\/repo/);
  assert.match(ask, /USER: hi/);
  const pr = buildPrPrompt({ moduleKey: 'press_release', tone: 'professional', length: 'short', context, userDetails: 'Founded in 2026' });
  assert.match(pr, /Press Release/);
  assert.match(pr, /Founded in 2026/);
  assert.equal(PR_MODULES.pitch, 'AI Project Pitch');
});

test('serializeContext caps large trees', () => {
  const large = { ...context, fileTree: Array.from({ length: 4000 }, (_, i) => `src/f${i}.ts`) };
  const text = serializeContext(large);
  const parsed = JSON.parse(text);
  assert.equal(parsed.fileTree.length, 1500);
  assert.equal(parsed.fileTreeTruncated, true);
  assert.ok(parsed.tree.childrenSample);
});

test('parseJsonObject handles fenced and prose-wrapped JSON', () => {
  assert.deepEqual(parseJsonObject('```json\n{"answer":"ok"}\n```'), { answer: 'ok' });
  assert.deepEqual(parseJsonObject('Here: {"answer":"ok"} done'), { answer: 'ok' });
  assert.throws(() => parseJsonObject('not json'));
});

test('ungrounded backticked paths are replaced with UNKNOWN', () => {
  const result = sanitizeAnswer('Start in `src/index.ts` which imports `src/missing.ts`.', new Set(context.allowedPaths));
  assert.match(result.answer, /src\/index\.ts/);
  assert.match(result.answer, /UNKNOWN \(path not loaded\)/);
  assert.deepEqual(result.ungroundedPaths, ['src/missing.ts']);
});

test('normalizeAskResponse filters invented references', () => {
  const result = normalizeAskResponse({
    answer: 'See `src/index.ts`.',
    references: ['src/index.ts', 'src/missing.ts'],
    assumptions: ['static inference'],
    unknown: ['runtime behaviour'],
  }, context);
  assert.deepEqual(result.references, ['src/index.ts']);
  assert.equal(result.assumptions.length, 1);
  assert.equal(result.unknown.length, 1);
});
