# New Task Auto Publish Toggle Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将新建任务的自动发布开关放到底部固定操作栏，并确保 Element Plus 开关组件真正注册。

**Architecture:** 保留现有 `form.autoPublish` 和 `auto_publish` 提交链路，只调整控件渲染位置与组件注册。通过源码契约测试防止开关再次被放到非固定区域或遗漏注册。

**Tech Stack:** Vue 3，Element Plus，Vite，Pytest。

---

### Task 1: 锁定底部开关契约

**Files:**
- Modify: `tests/unit/test_frontend_create_task_contract.py`

- [x] **Step 1: Write the failing test**

```python
def test_create_page_keeps_publish_toggle_in_fixed_action_bar() -> None:
    source = (PROJECT_ROOT / "frontend/src/pages/NewTask.js").read_text(encoding="utf-8")
    main_source = (PROJECT_ROOT / "frontend/src/main.js").read_text(encoding="utf-8")

    action_bar_start = source.index("<!-- 底部操作栏 -->")
    assert source.index('<el-switch', action_bar_start) > action_bar_start
    assert "创建后自动执行并正式发布" in source
    assert "发布前等待人工确认" in source
    assert "ElSwitch" in main_source
```

- [x] **Step 2: Run test to verify it fails**

Run: `pytest tests/unit/test_frontend_create_task_contract.py::test_create_page_keeps_publish_toggle_in_fixed_action_bar -v`

Expected: FAIL，因为开关仍位于产品信息卡片且 `ElSwitch` 未注册。

### Task 2: 移动并注册开关

**Files:**
- Modify: `frontend/src/main.js`
- Modify: `frontend/src/pages/NewTask.js`
- Modify: `frontend/src/assets/styles/shared.css`

- [x] **Step 1: Register the component**

```javascript
import { ElSwitch } from 'element-plus';

const components = [
  ElSwitch,
];
```

- [x] **Step 2: Move the bound switch into the action bar**

```html
<div class="new-task-submit-actions">
  <div class="new-task-publish-mode">
    <el-switch v-model="form.autoPublish" active-text="自动发布" inactive-text="人工确认" />
    <span>{{ form.autoPublish ? '创建后自动执行并正式发布' : '发布前等待人工确认' }}</span>
  </div>
</div>
```

- [x] **Step 3: Keep the fixed bar responsive**

```css
.new-task-submit-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 16px; }
.new-task-publish-mode { display: flex; align-items: center; gap: 8px; }
```

- [x] **Step 4: Run focused tests**

Run: `pytest tests/unit/test_frontend_create_task_contract.py -v`

Expected: all tests PASS.

- [x] **Step 5: Build frontend**

Run: `npm --prefix frontend run build`

Expected: Vite build completes successfully.

- [x] **Step 6: Commit**

```bash
git add docs/superpowers/specs/2026-08-22-new-task-auto-publish-toggle-design.md docs/superpowers/plans/2026-08-22-new-task-auto-publish-toggle.md frontend/src/main.js frontend/src/pages/NewTask.js frontend/src/assets/styles/shared.css tests/unit/test_frontend_create_task_contract.py
git commit -m "fix: keep auto publish toggle visible"
```
