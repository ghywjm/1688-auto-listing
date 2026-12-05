import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';

const panel = fs.readFileSync('frontend/src/components/AssistantPanel.vue', 'utf8');
const page = fs.readFileSync('frontend/src/composables/useCreateDraft.js', 'utf8');
const api = fs.readFileSync('frontend/src/api/client.js', 'utf8');

test('创建页助手复用现有面板并调用 Session API', () => {
  assert.match(panel, /class="side-panel assistant-panel"/);
  assert.match(panel, /id="assistant-messages"/);
  assert.match(page, /api\.sendAssistantTurn/);
  assert.match(page, /api\.confirmAssistantAction/);
  assert.doesNotMatch(page, /这是界面样本/);
});

test('草稿 Session 可恢复且素材选中后立即上传', () => {
  assert.match(page, /async function ensureSession/);
  assert.match(page, /async function restore/);
  assert.match(page, /await upload\(slot\)/);
  assert.match(api, /patchSessionDraft: function/);
  assert.match(api, /getMessages: function/);
});
