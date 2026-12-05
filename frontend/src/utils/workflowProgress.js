import { executionState } from "./format.js";

const parentBranch = {
  execute_title: "title",
  execute_attributes: "attributes",
  execute_images: "images",
};

export function branchNodes(rows, branch, runId) {
  const candidates = rows.filter(
    (row) => (parentBranch[row.node] || row.capability) === branch,
  );
  const own = candidates.filter((row) => row.run_id === runId);
  const selected = own.length ? own : candidates;
  const latest = new Map();
  for (const row of selected) latest.set(row.node, row);
  const nodes = [...latest.values()].filter(
    (row) => !["finalize", ...Object.keys(parentBranch)].includes(row.node),
  );
  return nodes.length
    ? nodes
    : [...latest.values()].filter((row) => parentBranch[row.node] === branch);
}

export function branchState(branch, review, original, settled) {
  if (!settled) return original;
  if (branch === "images")
    return review?.product?.images?.main_images?.length
      ? "COMPLETED"
      : "NEEDS_INPUT";
  const result = review?.candidates?.[branch];
  if (result) return result.publishable ? "COMPLETED" : "NEEDS_INPUT";
  return executionState(original) === "COMPLETED" ? "COMPLETED" : "NEEDS_INPUT";
}

export function compactHistory(rows, runId) {
  const latest = new Map();
  for (const row of rows.filter((row) => !runId || row.run_id === runId)) {
    const key = row.capability + ":" + row.node;
    latest.set(key, { ...row, repeats: (latest.get(key)?.repeats || 0) + 1 });
  }
  return [...latest.values()];
}
