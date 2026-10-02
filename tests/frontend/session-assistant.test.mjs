import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';

const page = fs.readFileSync('frontend/public/sample.html', 'utf8');
const api = fs.readFileSync('frontend/public/sample-api.js', 'utf8');

test('创建页助手复用现有面板并调用 Session API', () => {
  assert.match(page, /class="side-panel assistant-panel"/);
  assert.match(page, /id="assistant-messages"/);
  assert.match(page, /SampleAPI\.sendAssistantTurn/);
  assert.match(page, /SampleAPI\.confirmAssistantAction/);
  assert.doesNotMatch(page, /这是界面样本/);
});

test('草稿 Session 可恢复且素材选中后立即上传', () => {
  assert.match(page, /async function ensureDraftSession/);
  assert.match(page, /async function restoreAssistantSession/);
  assert.match(page, /await uploadSelectedAssets\(slot\)/);
  assert.match(api, /patchSessionDraft: function/);
  assert.match(api, /getMessages: function/);
});
