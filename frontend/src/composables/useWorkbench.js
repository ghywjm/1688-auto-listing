import { computed, onBeforeUnmount, onMounted, reactive, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api } from "../api/client.js";
import { notify } from "./useToast.js";
import {
  clearTask,
  lastTask,
  rememberTask,
  taskLocation,
} from "../utils/taskLocation.js";
import { executionState, friendly } from "../utils/format.js";
import { eventLabels, nodeLabels } from "../utils/execution.js";

const pollable = new Set([
  "CREATED",
  "CONTEXT_READY",
  "WORKFLOWS_RUNNING",
  "RESULTS_READY",
  "DRAFT_READY",
  "ASSET_PREPARING",
  "PUBLISHING",
]);
export function useWorkbench() {
  const route = useRoute(),
    router = useRouter();
  const explicit =
    route.params.taskId ||
    route.query.task_id ||
    route.query.task ||
    route.query.session;
  const saved = !explicit && lastTask();
  const taskId = ref(
    route.params.taskId ||
      route.query.task_id ||
      route.query.task ||
      saved?.taskId ||
      "",
  );
  const sessionId = ref(route.query.session || saved?.sessionId || ""),
    runId = ref(route.query.run || saved?.runId || "");
  const task = ref(null),
    session = ref(null),
    run = ref(null),
    capabilities = ref(null),
    interactions = ref([]),
    taskEvents = ref([]),
    assets = ref([]);
  const eventCache = reactive(new Map());
  const disconnected = ref(false),
    missing = ref(false),
    actionBusy = ref(false),
    loading = ref(false),
    loadError = ref(""),
    syncStatus = ref("读取中");
  let pollTimer,
    inFlight,
    disposed = false;
  const interaction = computed(() => interactions.value[0]);
  const isConfirmation = computed(
    () =>
      interaction.value?.reason_code === "PUBLISH_CONFIRMATION" ||
      interaction.value?.type === "CONFIRMATION",
  );
  const hasContent = computed(() => Boolean(task.value || session.value));
  const empty = computed(() => !taskId.value && !sessionId.value);
  const mainImage = computed(() => {
    const image = assets.value.find((a) => a.slot === "main");
    return image
      ? "/api/v2/agent/sessions/" +
          encodeURIComponent(sessionId.value) +
          "/assets/" +
          encodeURIComponent(image.asset_id) +
          "/content"
      : "";
  });
  const branches = computed(() => {
    const map = Object.fromEntries(
      Object.entries(task.value?.workflows || {}).map(([name, item]) => [
        name,
        { ...item, technical_status: item.status, available_actions: [] },
      ]),
    );
    Object.assign(
      map,
      Object.fromEntries(
        (capabilities.value?.capabilities || []).map((item) => [
          item.name,
          item,
        ]),
      ),
    );
    const events = [...eventCache.values()];
    return ["title", "attributes", "images"].map((name) => {
      const item = map[name] || { technical_status: "NOT_STARTED" };
      const branch = events.filter(
        (e) =>
          e.payload?.capability === name &&
          e.event_type.startsWith("NODE_") &&
          e.payload.node !== "finalize",
      );
      const recent = branch.at(-1),
        failed = branch.filter((e) => e.payload.status === "FAILED").at(-1);
      const current = branch
        .filter((e) => e.payload.run_id === runId.value)
        .at(-1);
      const parent = events
        .filter(
          (e) =>
            e.payload?.run_id === runId.value &&
            e.payload.node ===
              {
                title: "execute_title",
                attributes: "execute_attributes",
                images: "execute_images",
              }[name],
        )
        .at(-1);
      let value = item.technical_status;
      if (current && current.payload.status !== "COMPLETED")
        value = current.payload.status;
      if (parent && parent.payload.status !== "RUNNING")
        value = parent.payload.status;
      if (item.business_status === "INVALID") value = "INVALID";
      const problem = executionState(value) === "FAILED" ? failed : recent;
      return {
        ...item,
        name,
        value,
        step: problem
          ? nodeLabels[problem.payload.node] || problem.payload.node
          : "",
        message:
          problem?.payload.message ||
          (executionState(value) === "FAILED" ||
          String(value).startsWith("WAITING")
            ? item.last_error || item.detail
            : item.detail) ||
          "",
        actions: (item.available_actions || []).filter((action) =>
          ["resume", "retry", "refresh"].includes(action),
        ),
      };
    });
  });
  const rows = computed(() => {
    const executions = new Map(),
      result = [];
    for (const event of eventCache.values()) {
      if (
        !/^(NODE_|AGENT_RUN_|HUMAN_ACTION_|PUBLISH_CONFIRMATION_|TASK_COMMITTED$)/.test(
          event.event_type,
        )
      )
        continue;
      const payload = event.payload || {};
      if (event.event_type.startsWith("NODE_") && payload.execution_id) {
        let row = executions.get(payload.execution_id);
        if (!row) {
          row = {
            id: event.event_id,
            created_at: event.created_at,
            ...payload,
          };
          executions.set(payload.execution_id, row);
          result.push(row);
        }
        Object.assign(row, payload, { updated_at: event.created_at });
      } else
        result.push({
          id: event.event_id,
          created_at: event.created_at,
          node: eventLabels[event.event_type] || event.event_type,
          capability: "main",
          status: event.event_type.includes("FAILED")
            ? "FAILED"
            : /WAITING|REQUIRED/.test(event.event_type)
              ? "WAITING_USER"
              : "COMPLETED",
          message: payload.error || payload.message || "",
          run_id: payload.run_id,
        });
    }
    for (const event of taskEvents.value)
      result.push({
        id: "task-" + event.event_id,
        created_at: event.occurred_at,
        node: "任务进入" + friendly(event.to_state),
        capability: "main",
        status:
          executionState(event.to_state) === "FAILED" ? "FAILED" : "COMPLETED",
      });
    return result.sort(
      (a, b) =>
        new Date(a.created_at) - new Date(b.created_at) ||
        Number(a.id) - Number(b.id),
    );
  });
  function persist() {
    if (disposed || (!taskId.value && !sessionId.value)) return;
    rememberTask(taskId.value, sessionId.value, runId.value);
    const location = taskLocation(taskId.value, sessionId.value, runId.value);
    if (router.resolve(location).fullPath !== route.fullPath)
      router.replace(location);
  }
  async function readEvents() {
    let cursor = Math.max(0, ...eventCache.keys());
    while (!disposed) {
      const page = await api.getEvents(sessionId.value, cursor);
      if (disposed) return;
      for (const event of page) eventCache.set(event.event_id, event);
      if (page.length < 1000) break;
      const next = Math.max(...page.map((e) => e.event_id));
      if (next <= cursor) break;
      cursor = next;
    }
  }
  function schedule() {
    clearTimeout(pollTimer);
    if (
      disposed ||
      missing.value ||
      empty.value ||
      task.value?.state === "PUBLISH_UNKNOWN"
    )
      return;
    const t = task.value;
    const shouldPoll =
      disconnected.value ||
      !t ||
      (!t.automation_halted &&
        (t.state === "READY_FOR_PUBLISH"
          ? t.auto_publish
          : pollable.has(t.state) ||
            ["PENDING", "RUNNING", "WAITING_EXTERNAL"].includes(
              run.value?.status,
            )));
    if (shouldPoll)
      pollTimer = setTimeout(
        refresh,
        document.visibilityState === "hidden" ? 15000 : 2000,
      );
  }
  async function refresh() {
    if (disposed || empty.value) return;
    if (inFlight) return inFlight;
    clearTimeout(pollTimer);
    loading.value = true;
    inFlight = (async () => {
      try {
        const t = taskId.value ? await api.getTask(taskId.value) : null;
        if (disposed) return;
        if (t) {
          task.value = t;
          if (sessionId.value !== (t.session_id || "")) {
            eventCache.clear();
            assets.value = [];
            session.value = null;
            run.value = null;
            capabilities.value = null;
            interactions.value = [];
            sessionId.value = t.session_id || "";
          }
          runId.value = t.run_id || "";
        }
        const results = await Promise.allSettled([
          sessionId.value ? api.getSession(sessionId.value) : null,
          runId.value ? api.getRun(runId.value) : null,
          sessionId.value
            ? api.getCapabilities(sessionId.value, runId.value)
            : null,
          sessionId.value ? readEvents() : null,
          sessionId.value ? api.getInteractions(sessionId.value) : [],
          taskId.value ? api.getTaskEvents(taskId.value) : [],
          sessionId.value && !assets.value.length
            ? api.getAssets(sessionId.value)
            : assets.value,
        ]);
        if (disposed) return;
        const errors = [],
          targets = [
            session,
            run,
            capabilities,
            null,
            interactions,
            taskEvents,
            assets,
          ];
        results.forEach((r, i) => {
          if (r.status === "rejected")
            errors.push(
              [
                "商品信息",
                "运行状态",
                "能力状态",
                "执行节点",
                "人工确认",
                "任务进度",
                "主图",
              ][i] +
                "：" +
                api.errorMessage(r.reason),
            );
          else if (targets[i]) targets[i].value = r.value;
        });
        if (!taskId.value && session.value?.active_task_id)
          taskId.value = session.value.active_task_id;
        missing.value = false;
        disconnected.value = Boolean(errors.length);
        loadError.value = errors.length
          ? "部分状态读取失败，保留上次结果并重连。" + errors.join("；")
          : "";
        syncStatus.value = errors.length
          ? "连接异常，正在重连"
          : "已同步 " +
            new Date().toLocaleTimeString("zh-CN", { hour12: false });
        persist();
      } catch (e) {
        if (disposed) return;
        disconnected.value = true;
        missing.value = e.status === 404;
        if (missing.value) clearTask();
        loadError.value = missing.value
          ? "该任务已删除或不存在，请到任务列表选择其他任务。"
          : "状态读取失败，保留上次结果并重连。" + api.errorMessage(e);
      }
    })();
    try {
      await inFlight;
    } finally {
      inFlight = null;
      loading.value = false;
      schedule();
    }
  }
  async function perform(operation) {
    if (actionBusy.value || disconnected.value) return;
    actionBusy.value = true;
    try {
      const response = await operation();
      if (disposed) return;
      if (response?.run_id) runId.value = response.run_id;
      notify("操作已提交");
      await refresh();
    } catch (e) {
      if (!disposed) notify(api.errorMessage(e), true);
    } finally {
      actionBusy.value = false;
    }
  }
  function capabilityAction(name, action) {
    if (!sessionId.value) return;
    return perform(() =>
      ({
        retry: api.retryCapability,
        resume: api.resumeCapability,
        refresh: api.refreshCapability,
      })[action](sessionId.value, name),
    );
  }
  function resolveInteraction() {
    const item = interaction.value;
    if (!item) return;
    if (
      isConfirmation.value &&
      !window.confirm("确认向 1688 正式发布当前商品？")
    )
      return;
    const peer = (item.options || []).find((o) => o?.peer_task_id);
    if (!isConfirmation.value && !peer)
      return notify("人工交互缺少同行任务编号", true);
    return perform(() =>
      api.resolveInteraction(
        sessionId.value,
        item.interaction_id,
        isConfirmation.value
          ? { confirmed: true }
          : { peer_task_id: peer.peer_task_id },
      ),
    );
  }
  function stop() {
    if (!task.value || !window.confirm("确认停止当前任务？")) return;
    return perform(() => api.stopTask(taskId.value, task.value.revision));
  }
  function visibility() {
    clearTimeout(pollTimer);
    if (document.visibilityState === "visible") refresh();
    else schedule();
  }
  onMounted(() => {
    document.addEventListener("visibilitychange", visibility);
    refresh();
  });
  onBeforeUnmount(() => {
    disposed = true;
    clearTimeout(pollTimer);
    document.removeEventListener("visibilitychange", visibility);
  });
  return {
    taskId,
    sessionId,
    runId,
    task,
    session,
    run,
    assets,
    disconnected,
    actionBusy,
    loading,
    loadError,
    syncStatus,
    interaction,
    isConfirmation,
    hasContent,
    empty,
    mainImage,
    branches,
    rows,
    refresh,
    capabilityAction,
    resolveInteraction,
    stop,
  };
}
