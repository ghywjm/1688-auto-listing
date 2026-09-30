/* 将融合样本页的站内跳转交给父级 SPA，同时保留独立打开 HTML 的能力。 */
(function () {
  'use strict';

  function embedded() {
    try { return window.top !== window && window.top.location.origin === window.location.origin; }
    catch (_) { return false; }
  }

  function route(path) {
    if (embedded()) window.top.location.hash = path;
    else window.location.href = path === '/tasks' ? 'tasks-sample.html'
      : path === '/create' ? 'sample.html'
        : path === '/operations' ? 'operations-sample.html' : path;
  }

  function taskPath(taskId, sessionId, runId) {
    var path = '/task/' + encodeURIComponent(taskId);
    var query = new URLSearchParams();
    if (sessionId) query.set('session', sessionId);
    if (runId) query.set('run', runId);
    return path + (query.toString() ? '?' + query.toString() : '');
  }

  function goTask(taskId, sessionId, runId) {
    if (embedded()) route(taskPath(taskId, sessionId, runId));
    else {
      var query = new URLSearchParams({ task_id: taskId });
      if (sessionId) query.set('session', sessionId);
      if (runId) query.set('run', runId);
      window.location.href = 'workbench-sample.html?' + query.toString();
    }
  }

  document.addEventListener('click', function (event) {
    if (!embedded()) return;
    var anchor = event.target.closest('a[href]');
    if (!anchor) return;
    var href = anchor.getAttribute('href');
    var routes = {
      'tasks-sample.html': '/tasks',
      'sample.html': '/create',
      'operations-sample.html': '/operations',
    };
    if (routes[href]) {
      event.preventDefault();
      route(routes[href]);
    }
  });

  window.SampleNavigation = { route: route, goTask: goTask };
}());
