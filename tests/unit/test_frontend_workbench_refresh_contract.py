"""工作台轮询生命周期及最新 Run。"""
from pathlib import Path
SOURCE = (Path(__file__).resolve().parents[2] / 'frontend/src/composables/useWorkbench.js').read_text()


def test_workbench_polls_until_task_reaches_stable_state():
    for token in ['RESULTS_READY', 'ASSET_PREPARING', 'PUBLISHING', 't.auto_publish']:
        assert token in SOURCE
    assert 'setInterval' not in SOURCE


def test_workbench_tracks_latest_run_without_overlapping_refreshes():
    for token in ['runId.value = t.run_id', 'if (inFlight) return inFlight', '15000 : 2000', 'onBeforeUnmount', 'disposed = true', 'clearTimeout(pollTimer)']:
        assert token in SOURCE


def test_event_history_is_cursor_paginated_and_session_cache_is_reset():
    for token in ['page.length < 1000', 'next <= cursor', 'eventCache.clear()', 'sessionId.value !==']:
        assert token in SOURCE
