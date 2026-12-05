import { statuses } from "./execution.js";
export function friendly(value) {
  if (value === "WORKFLOW_STOPPED") return "已停止";
  return statuses[value] || value || "未知";
}
export function executionState(value) {
  return ["DONE", "SUCCEEDED", "SUCCESS", "PUBLISHED"].includes(value)
    ? "COMPLETED"
    : [
          "ERROR",
          "INVALID",
          "WORKFLOW_FAILED",
          "PUBLISH_REJECTED",
          "PUBLISH_UNKNOWN",
        ].includes(value)
      ? "FAILED"
      : [
            "EXECUTING",
            "WORKFLOWS_RUNNING",
            "PUBLISHING",
            "ASSET_PREPARING",
          ].includes(value)
        ? "RUNNING"
        : value || "NOT_STARTED";
}
export function formatTime(value) {
  const date = value ? new Date(value) : null;
  return !date || Number.isNaN(date.getTime())
    ? ""
    : date.toLocaleString("zh-CN", { hour12: false });
}
export function statusClass(value) {
  const s = executionState(value);
  return ["COMPLETED", "READY_FOR_PUBLISH"].includes(s)
    ? "success"
    : ["RUNNING", "PENDING", "QUEUED"].includes(s)
      ? "running"
      : s.startsWith("WAITING") || s === "DRAFT_READY"
        ? "waiting"
        : s === "FAILED"
          ? "failed"
          : "";
}
export function safeUrl(value) {
  return /^https?:\/\//i.test(value || "") ? value : null;
}
