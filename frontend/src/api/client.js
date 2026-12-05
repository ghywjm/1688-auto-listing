class ApiError extends Error {
  constructor(message, status, detail) {
    super(message);
    this.name = "ApiError";
    this.status = status || 0;
    this.detail = detail || null;
    this.retryable = !status || status === 429 || status >= 500;
  }
}

async function request(method, path, options) {
  const config = options || {};
  const controller = new AbortController();
  const timeout = window.setTimeout(function () {
    controller.abort();
  }, config.timeout || 30000);
  if (config.signal) {
    if (config.signal.aborted) controller.abort();
    else
      config.signal.addEventListener(
        "abort",
        function () {
          controller.abort();
        },
        { once: true },
      );
  }
  const isForm = config.body instanceof FormData;
  const headers = Object.assign(
    { Accept: "application/json" },
    config.headers || {},
  );
  if (!isForm && config.body !== undefined && config.body !== null)
    headers["Content-Type"] = "application/json";
  try {
    const response = await fetch(path, {
      method: method,
      headers: headers,
      credentials: "same-origin",
      signal: controller.signal,
      body:
        isForm || config.body == null
          ? config.body
          : JSON.stringify(config.body),
    });
    if (!response.ok) {
      const payload = await response.json().catch(function () {
        return {};
      });
      const detail = payload.detail;
      const message =
        typeof detail === "string"
          ? detail
          : Array.isArray(detail)
            ? "请求数据校验失败"
            : "请求失败（HTTP " + response.status + "）";
      throw new ApiError(message, response.status, detail);
    }
    if (response.status === 204) return null;
    if (config.responseType === "blob") return response.blob();
    return response.json();
  } catch (error) {
    if (error instanceof ApiError) throw error;
    if (error && error.name === "AbortError")
      throw new ApiError("请求超时或已取消", 0, error.message);
    throw new ApiError(
      "无法连接到服务，请确认后端已启动",
      0,
      error && error.message,
    );
  } finally {
    window.clearTimeout(timeout);
  }
}

function encode(value) {
  return encodeURIComponent(value == null ? "" : String(value));
}
function formFile(slot, file) {
  const form = new FormData();
  form.append("slot", slot);
  form.append("file", file, file.name || "upload.bin");
  return form;
}

export const api = {
  reviewRequest: function (method, path, body, timeout) {
    return request(method, path, { body, timeout: timeout || 60000 });
  },
  errorMessage: function (error) {
    return error && error.message ? error.message : "请求失败";
  },
  createSession: function (body) {
    return request("POST", "/api/v2/agent/sessions", { body: body });
  },
  patchSessionDraft: function (sessionId, body) {
    return request(
      "PATCH",
      "/api/v2/agent/sessions/" + encode(sessionId) + "/draft",
      { body: body },
    );
  },
  uploadAsset: function (sessionId, slot, file) {
    return request(
      "POST",
      "/api/v2/agent/sessions/" + encode(sessionId) + "/assets",
      { body: formFile(slot, file), timeout: 120000 },
    );
  },
  getAssets: function (sessionId) {
    return request(
      "GET",
      "/api/v2/agent/sessions/" + encode(sessionId) + "/assets",
    );
  },
  deleteAsset: function (sessionId, assetId) {
    return request(
      "DELETE",
      "/api/v2/agent/sessions/" +
        encode(sessionId) +
        "/assets/" +
        encode(assetId),
    );
  },
  getMessages: function (sessionId) {
    return request(
      "GET",
      "/api/v2/agent/sessions/" + encode(sessionId) + "/messages",
    );
  },
  getAssistantActions: function (sessionId) {
    return request(
      "GET",
      "/api/v2/agent/sessions/" + encode(sessionId) + "/assistant/actions",
    );
  },
  sendAssistantTurn: function (sessionId, content) {
    return request(
      "POST",
      "/api/v2/agent/sessions/" + encode(sessionId) + "/assistant/turns",
      { body: { content: content }, timeout: 120000 },
    );
  },
  confirmAssistantAction: function (sessionId, actionId) {
    return request(
      "POST",
      "/api/v2/agent/sessions/" +
        encode(sessionId) +
        "/assistant/actions/" +
        encode(actionId) +
        "/confirm",
      { timeout: 120000 },
    );
  },
  cancelAssistantAction: function (sessionId, actionId) {
    return request(
      "POST",
      "/api/v2/agent/sessions/" +
        encode(sessionId) +
        "/assistant/actions/" +
        encode(actionId) +
        "/cancel",
    );
  },
  commitSession: function (sessionId, body) {
    return request(
      "POST",
      "/api/v2/agent/sessions/" + encode(sessionId) + "/commit",
      { body: body || {}, timeout: 120000 },
    );
  },
  startRun: function (sessionId, instruction) {
    return request(
      "POST",
      "/api/v2/agent/sessions/" + encode(sessionId) + "/runs",
      { body: { user_instruction: instruction || "" } },
    );
  },
  getSession: function (sessionId) {
    return request("GET", "/api/v2/agent/sessions/" + encode(sessionId));
  },
  getRun: function (runId) {
    return request("GET", "/api/v2/agent/runs/" + encode(runId));
  },
  getEvents: function (sessionId, afterEventId) {
    return request(
      "GET",
      "/api/v2/agent/sessions/" +
        encode(sessionId) +
        "/events?limit=1000&after_event_id=" +
        encode(afterEventId || 0),
    );
  },
  getTaskEvents: function (taskId) {
    return request("GET", "/api/v2/tasks/" + encode(taskId) + "/events");
  },
  getInteractions: function (sessionId) {
    return request(
      "GET",
      "/api/v2/agent/sessions/" + encode(sessionId) + "/interactions",
    );
  },
  resolveInteraction: function (sessionId, interactionId, body) {
    return request(
      "POST",
      "/api/v2/agent/sessions/" +
        encode(sessionId) +
        "/interactions/" +
        encode(interactionId) +
        "/resolve",
      { body: body || {} },
    );
  },
  getCapabilities: function (sessionId, runId) {
    return request(
      "GET",
      "/api/v2/agent/sessions/" +
        encode(sessionId) +
        "/capabilities" +
        (runId ? "?run_id=" + encode(runId) : ""),
    );
  },
  refreshCapability: function (sessionId, capability) {
    return request(
      "POST",
      "/api/v2/agent/sessions/" +
        encode(sessionId) +
        "/capabilities/" +
        encode(capability) +
        "/refresh",
    );
  },
  resumeCapability: function (sessionId, capability) {
    return request(
      "POST",
      "/api/v2/agent/sessions/" +
        encode(sessionId) +
        "/capabilities/" +
        encode(capability) +
        "/resume",
      { body: {} },
    );
  },
  retryCapability: function (sessionId, capability) {
    return request(
      "POST",
      "/api/v2/agent/sessions/" +
        encode(sessionId) +
        "/capabilities/" +
        encode(capability) +
        "/retry",
    );
  },
  listTasks: function (options) {
    var config = options || {};
    var query = new URLSearchParams();
    if (config.taskId) query.set("task_id", config.taskId);
    if (config.state) query.set("state", config.state);
    query.set("page", String(config.page || 1));
    query.set("page_size", String(config.pageSize || 20));
    return request("GET", "/api/v2/tasks?" + query.toString());
  },
  getTask: function (taskId) {
    return request("GET", "/api/v2/tasks/" + encode(taskId));
  },
  deleteTask: function (taskId, confirmation, expectedRevision) {
    return request("DELETE", "/api/v2/tasks/" + encode(taskId), {
      body: { confirmation: confirmation, expected_revision: expectedRevision },
    });
  },
  stopTask: function (taskId, revision) {
    return request("POST", "/api/v2/tasks/" + encode(taskId) + "/stop", {
      body: { expected_revision: revision },
    });
  },
  getOperations: function () {
    return request("GET", "/api/v2/operations-config");
  },
  updateOperations: function (body) {
    return request("PUT", "/api/v2/operations-config", { body: body });
  },
  uploadOperations: function (file) {
    const form = new FormData();
    form.append("file", file, file.name || "operations.xlsx");
    return request("POST", "/api/v2/operations-config/upload", {
      body: form,
      timeout: 120000,
    });
  },
  downloadOperations: function () {
    return request("GET", "/api/v2/operations-config/download", {
      responseType: "blob",
      timeout: 120000,
    });
  },
};
