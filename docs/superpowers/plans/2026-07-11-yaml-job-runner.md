# YAML Job Runner Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add one interactive `run --input` command that reads a safe YAML job definition, lets the user select a live 1688 category, waits for the generated attribute file, completes enabled AI workflows without duplicate submissions, initializes the draft, and starts the existing review server.

**Architecture:** Keep YAML validation in a focused domain module and terminal orchestration in a separate runner module. Reuse `CategoryWorkflow`, `AiWorkflow`, `DraftWorkflow`, existing stores, and existing `run_server`; inject terminal input/output and timing functions so all interaction and polling remain deterministic in tests.

**Tech Stack:** Python 3.11+, Pydantic 2, PyYAML, existing FastAPI/httpx adapters, pytest.

---

### Task 1: YAML Input Contract

**Files:**
- Create: `src/auto_listing/domain/job_input.py`
- Create: `tests/unit/test_job_input.py`
- Create: `inputs/job.example.yaml`

- [ ] **Step 1: Write failing parsing tests**

Add tests proving that a valid YAML document produces `JobYamlInput`, disabled AI sections may omit operational fields, enabled Coze requires its four mandatory business fields, and unknown credential-like keys are rejected through `extra="forbid"`.

```python
def test_load_job_input_accepts_minimal_mock_coze_yaml(tmp_path: Path) -> None:
    path = tmp_path / "job.yaml"
    path.write_text("""
job_id: TEST-001
category:
  keyword: 保温杯
coze:
  enabled: true
  category: 保温杯
  Product_Name: 测试商品
  filename: mock-001
  moban: D:/images/template.jpg
bailian:
  enabled: false
""", encoding="utf-8")

    value = load_job_input(path)

    assert value.job_id == "TEST-001"
    assert value.coze.to_workflow_input().product_name == "测试商品"
```

- [ ] **Step 2: Run the tests and verify RED**

Run: `python -m pytest tests/unit/test_job_input.py -q`

Expected: collection fails because `auto_listing.domain.job_input` does not exist.

- [ ] **Step 3: Implement strict Pydantic models and loader**

Implement `CategoryYamlInput`, `CozeYamlInput`, `BailianYamlInput`, and `JobYamlInput`. Each model uses `ConfigDict(extra="forbid")`; enabled sections expose `to_workflow_input()` and raise a clear validation error when required values are absent. `load_job_input(path)` uses `yaml.safe_load`, requires an object root, and returns `JobYamlInput`.

- [ ] **Step 4: Add a credential-free example YAML**

Create `inputs/job.example.yaml` with the exact fields from the approved design. Use placeholder local paths and no secrets.

- [ ] **Step 5: Run tests and verify GREEN**

Run: `python -m pytest tests/unit/test_job_input.py -q`

Expected: all input-model tests pass.

### Task 2: Interactive Category and Attribute Preparation

**Files:**
- Create: `src/auto_listing/orchestration/yaml_job_runner.py`
- Create: `tests/unit/test_yaml_job_runner.py`
- Modify: `src/auto_listing/domain/errors.py`

- [ ] **Step 1: Write failing category interaction tests**

Create fakes for the three workflows and test that `YamlJobRunner.prepare()` creates or reuses a job, searches by YAML keyword, writes `category_candidates.yaml`, displays numbered candidates, accepts either a sequence number or exact ID, calls `select_for_job`, and waits for one Enter confirmation after `attributes.yaml` exists.

```python
runner = YamlJobRunner(
    job_store,
    artifacts,
    category_workflow=fake_category,
    ai_workflow=None,
    draft_workflow=fake_draft,
    read_input=iter(["1", ""]).__next__,
    write_output=messages.append,
    sleep=lambda _: None,
    monotonic=lambda: 0.0,
)
job_id = runner.prepare(job_input)
assert job_id == "TEST-001"
assert fake_category.selected_ids == [123456]
assert artifacts.exists("TEST-001", "category_candidates.yaml")
```

- [ ] **Step 2: Run the focused test and verify RED**

Run: `python -m pytest tests/unit/test_yaml_job_runner.py -q`

Expected: collection fails because `YamlJobRunner` does not exist.

- [ ] **Step 3: Implement task creation, candidate YAML, and selection**

Add `YamlRunnerError(AutoListingError)`. Implement a runner that:

```python
def prepare(self, value: JobYamlInput) -> str:
    self._create_or_load_job(value.job_id)
    self._prepare_category(value)
    self._wait_for_attributes(value.job_id)
    self._run_ai_workflows(value)
    self.draft_workflow.initialize(value.job_id)
    return value.job_id
```

If `selected_category.json` already exists, skip category search and selection. Otherwise search, serialize candidates with `yaml.safe_dump`, prompt until a valid sequence number or candidate ID is entered, and call the existing category workflow.

- [ ] **Step 4: Run focused tests and verify GREEN**

Run: `python -m pytest tests/unit/test_yaml_job_runner.py -q`

Expected: category interaction tests pass.

### Task 3: Idempotent AI Polling and Resume

**Files:**
- Modify: `src/auto_listing/orchestration/yaml_job_runner.py`
- Modify: `tests/unit/test_yaml_job_runner.py`

- [ ] **Step 1: Write failing AI polling tests**

Add separate tests proving:

- Coze disabled means no image submission.
- Enabled Coze submits once, then refreshes `RUNNING` to `COMPLETED`.
- Existing `coze_execute_id` skips submission and refreshes the saved run.
- Completed `images/groups.json` skips both submit and refresh.
- `FAILED` and `CANCELLED` raise `YamlRunnerError`.
- elapsed time greater than `timeout_seconds` raises an error while retaining the remote ID.
- Bailian uses the same rules independently.

- [ ] **Step 2: Run new polling tests and verify RED**

Run: `python -m pytest tests/unit/test_yaml_job_runner.py -q`

Expected: failures show missing polling and timeout behavior.

- [ ] **Step 3: Implement one-submit polling loops**

Implement `_run_title`, `_run_images`, and `_poll` using `RemoteRunStatus`. Submit only when the corresponding remote ID is absent. Query the same remote ID until terminal status, sleeping `poll_interval_seconds` between checks. Treat local normalized artifacts as completed evidence and never resubmit them.

- [ ] **Step 4: Run polling tests and verify GREEN**

Run: `python -m pytest tests/unit/test_yaml_job_runner.py -q`

Expected: all runner tests pass without real sleeping or network calls.

### Task 4: CLI Wiring, Documentation, and Verification

**Files:**
- Modify: `src/auto_listing/app.py`
- Modify: `tests/unit/test_app.py`
- Modify: `README.md`

- [ ] **Step 1: Write failing CLI tests**

Extend parser tests to expect:

```python
args = build_parser().parse_args(["run", "--input", "inputs/job.yaml"])
assert args.command == "run"
assert args.input == Path("inputs/job.yaml")
```

Add a `main()` test that replaces `run_yaml_job` and `run_server`, verifies the YAML path is passed through, and verifies the server starts only after the runner returns a job ID.

- [ ] **Step 2: Run CLI tests and verify RED**

Run: `python -m pytest tests/unit/test_app.py -q`

Expected: parser rejects the unknown `run` command.

- [ ] **Step 3: Wire the runtime**

Add `run --input PATH`, optional `--poll-interval` and `--timeout`, and a `run_yaml_job()` assembly function. It creates one temporary `httpx.Client`, builds the existing workflows and stores, executes `YamlJobRunner.prepare()`, closes the client, then `main()` starts `run_server()` with the normal host and port.

- [ ] **Step 4: Document the one-command workflow**

Update `README.md` with `.env` prerequisites, copying `inputs/job.example.yaml`, the single command, terminal category selection, attribute confirmation, automatic polling, resume semantics, and the warning that `.pytest-tmp` is test-only data.

- [ ] **Step 5: Run focused and full verification**

Run:

```powershell
python -m pytest tests/unit/test_job_input.py tests/unit/test_yaml_job_runner.py tests/unit/test_app.py -q
python -m pytest
```

Expected: all focused tests and the complete suite pass with zero failures.

- [ ] **Step 6: Perform a no-network CLI smoke check**

Run: `python -m auto_listing.app run --help`

Expected: help displays `--input`, `--poll-interval`, and `--timeout` without reading `.env` secrets or making network calls.
