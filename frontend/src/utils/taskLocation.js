const key = "listing_command_workbench_v1";
export function lastTask() {
  try {
    const item = JSON.parse(localStorage.getItem(key));
    return item &&
      (typeof item.taskId === "string" || typeof item.sessionId === "string")
      ? item
      : null;
  } catch {
    return null;
  }
}
export function rememberTask(taskId, sessionId, runId) {
  try {
    localStorage.setItem(key, JSON.stringify({ taskId, sessionId, runId }));
  } catch {
    /* URL 仍可恢复任务。 */
  }
}
export function clearTask() {
  try {
    localStorage.removeItem(key);
  } catch {
    /* 存储不可用不影响导航。 */
  }
}
export function taskLocation(taskId, sessionId = "", runId = "") {
  return {
    path: taskId ? "/task/" + encodeURIComponent(taskId) : "/workbench",
    query: {
      ...(sessionId ? { session: sessionId } : {}),
      ...(runId ? { run: runId } : {}),
    },
  };
}
