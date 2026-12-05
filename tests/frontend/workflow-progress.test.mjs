import assert from "node:assert/strict";
import test from "node:test";
import {
  branchNodes,
  branchState,
  compactHistory,
} from "../../frontend/src/utils/workflowProgress.js";

test("当前轮次的重复轮询合并，历史失败不覆盖本次结果", () => {
  const rows = [
    {
      capability: "attributes",
      node: "query_schema",
      run_id: "old",
      status: "FAILED",
    },
    {
      capability: "attributes",
      node: "query_schema",
      run_id: "current",
      status: "COMPLETED",
    },
    ...Array.from({ length: 50 }, (_, i) => ({
      capability: "attributes",
      node: "poll_peer_data",
      run_id: "current",
      status: "WAITING_EXTERNAL",
      id: i,
    })),
  ];
  const nodes = branchNodes(rows, "attributes", "current");
  assert.equal(nodes.length, 2);
  assert.equal(nodes[0].status, "COMPLETED");
  assert.equal(nodes[1].id, 49);
  const history = compactHistory(rows, "current");
  assert.equal(history.length, 2);
  assert.equal(history[1].repeats, 50);
});

test("汇流后以真实产物判定完成或待补全，不继续显示旧排队状态", () => {
  const review = {
    candidates: {
      title: { publishable: true },
      attributes: { publishable: false },
    },
    product: { images: { main_images: [] } },
  };
  assert.equal(branchState("title", review, "FAILED", true), "COMPLETED");
  assert.equal(
    branchState("attributes", review, "QUEUED", true),
    "NEEDS_INPUT",
  );
});
