# Coze Image Directory Inputs Implementation Plan

> **For Codex:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Allow one job YAML to discover Coze image inputs from a fixed directory layout, submit native Coze image objects, and retain existing resumable execution behavior.

**Architecture:** A small filesystem discovery service converts the fixed directory layout into the existing `ImageWorkflowInput` shape. `CozeYamlInput` owns source-mode validation and YAML-relative path resolution, while `YamlJobRunner` performs discovery only immediately before a first remote image submission. The Coze adapter uploads local paths and passes native list/dict values to the SDK.

**Tech Stack:** Python 3.12, Pydantic 2, PyYAML, pytest, Coze SDK

---

### Task 1: Add deterministic Coze image discovery

**Files:**
- Create: `src/auto_listing/services/input_image_service.py`
- Create: `tests/unit/test_input_image_service.py`

**Step 1: Write failing discovery tests**

Cover recursive scanning, case-insensitive supported extensions, ignored non-image files, stable relative-path ordering, optional empty `sku`, required non-empty `main`/`detail_image`/`comimage`, exactly one `moban`, unreadable or empty files, and a missing root directory.

**Step 2: Run the focused test and confirm RED**

Run: `python -m pytest tests/unit/test_input_image_service.py -q --basetemp=.pytest-tmp-image-discovery -p no:cacheprovider`

Expected: failure because the discovery service does not exist.

**Step 3: Implement the minimal discovery service**

Implement `discover_coze_input_images(root: Path)`. Return local path strings under `main_image`, `detail_image`, `comimage`, `sku_info`, and `moban`. Raise `YamlRunnerError` with a field-specific message for invalid input.

**Step 4: Re-run the focused tests and confirm GREEN**

Run the command from Step 2 and expect all tests to pass.

### Task 2: Add YAML directory mode and relative path resolution

**Files:**
- Modify: `src/auto_listing/domain/job_input.py`
- Modify: `tests/unit/test_job_input.py`

**Step 1: Write failing model tests**

Cover accepted directory mode, rejection when `input_directory` is mixed with any manual image field, unchanged manual mode, and resolving a relative directory against the task YAML's parent directory.

**Step 2: Run the focused test and confirm RED**

Run: `python -m pytest tests/unit/test_job_input.py -q --basetemp=.pytest-tmp-job-input -p no:cacheprovider`

Expected: new tests fail because `input_directory` is not modeled.

**Step 3: Implement directory-mode modeling**

Add `input_directory: Path | None`, enforce source exclusivity, resolve it during `load_job_input`, and let `to_workflow_input` accept discovered image fields while preserving the existing manual API.

**Step 4: Re-run focused tests and confirm GREEN**

Run the command from Step 2 and expect all tests to pass.

### Task 3: Preserve native Coze image parameter types

**Files:**
- Modify: `tests/unit/test_coze_client.py`
- Modify: `src/auto_listing/adapters/coze_client.py`

**Step 1: Change the adapter expectation first**

Assert that array image inputs become native `[{'file_id': '...'}]` values and `moban` becomes a native `{'file_id': '...'}` value, not JSON strings.

**Step 2: Run the focused test and confirm RED**

Run: `python -m pytest tests/unit/test_coze_client.py -q --basetemp=.pytest-tmp-coze-client -p no:cacheprovider`

Expected: assertions fail against the current `json.dumps` output.

**Step 3: Implement the minimal adapter change**

Assign upload results directly to the parameter dictionary and remove the now-unused JSON import.

**Step 4: Re-run focused tests and confirm GREEN**

Run the command from Step 2 and expect all tests to pass.

### Task 4: Integrate discovery without breaking recovery

**Files:**
- Modify: `tests/unit/test_yaml_job_runner.py`
- Modify: `src/auto_listing/orchestration/yaml_job_runner.py`

**Step 1: Write failing runner tests**

Cover directory discovery before a first Coze submission, the resolved `ImageWorkflowInput` passed to the client, no directory rescan when a remote ID/submission intent/submission artifact/completion artifact already exists, and unchanged manual input behavior.

**Step 2: Run the focused test and confirm RED**

Run: `python -m pytest tests/unit/test_yaml_job_runner.py -q --basetemp=.pytest-tmp-yaml-runner -p no:cacheprovider`

Expected: new directory-mode tests fail while existing recovery tests remain green.

**Step 3: Integrate discovery at the submission boundary**

Resolve directory inputs only when `_run_images` is about to create the first remote execution. Reuse existing submission-intent and remote-ID reconciliation paths unchanged. Persist the resolved input through the current image workflow artifacts.

**Step 4: Re-run focused tests and confirm GREEN**

Run the command from Step 2 and expect all tests to pass.

### Task 5: Update examples and operator documentation

**Files:**
- Modify: `inputs/job.example.yaml`
- Modify: `inputs/TEST-001.yaml`
- Modify: `README.md`

**Step 1: Update the generic example**

Show `coze.input_directory` with the fixed five-folder layout. Keep all eight Bailian fields and make clear that `image_url` requires public HTTP(S) URLs.

**Step 2: Update the local TEST-001 input**

Switch Coze to directory mode while retaining user-editable product values. Do not add secrets or silently invent a working public image URL.

**Step 3: Document manual fallback and resume behavior**

Explain source-mode exclusivity, image counts/extensions/order, YAML-relative directories, native Coze parameter types, and why resumed work does not require original local files.

### Task 6: Verify and commit

**Files:** all feature files above

**Step 1: Run focused tests together**

Run: `python -m pytest tests/unit/test_input_image_service.py tests/unit/test_job_input.py tests/unit/test_coze_client.py tests/unit/test_yaml_job_runner.py -q --basetemp=.pytest-tmp-coze-focused -p no:cacheprovider`

Expected: all pass.

**Step 2: Run the complete suite**

Run: `python -m pytest -q --basetemp=.pytest-tmp-coze-full -p no:cacheprovider`

Expected: all pass.

**Step 3: Perform a local YAML parse smoke test**

Load `inputs/job.example.yaml` without calling external APIs and confirm the configured source mode and resolved path.

**Step 4: Review the final diff**

Confirm no `.env`, IDE metadata, real credentials, or unrelated user files are staged. Preserve the already-present submission-intent/recovery changes.

**Step 5: Commit the verified feature**

Commit only intentional project changes with a message describing Coze directory image inputs.
