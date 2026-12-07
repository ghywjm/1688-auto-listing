import {
  computed,
  onActivated,
  onBeforeUnmount,
  onDeactivated,
  onMounted,
  reactive,
  ref,
  watch,
} from "vue";
import { useRoute, useRouter } from "vue-router";
import { api } from "../api/client.js";
import { notify } from "./useToast.js";
import { rememberTask, taskLocation } from "../utils/taskLocation.js";
import { imageGenerationForm, buildImageGenerationInput } from "../utils/imageGenerationInput.js";

export const assetSlots = {
  main: ["商品原图", 6],
  sku: ["SKU 图片", 30],
  detail_image: ["详情图", 30],
  main_video: ["主图视频", 1],
  intro_video: ["介绍视频", 1],
};
const cacheKey = "listing_command_create_draft_v1";
export function normalizeSkuColors(value) {
  const seen = new Set();
  return String(value || "")
    .split(/[,，、;；\n]+/)
    .map((s) => s.trim())
    .filter((s) => {
      const key = s.toLocaleLowerCase();
      if (!s || seen.has(key)) return false;
      seen.add(key);
      return true;
    });
}
function cachedDraft() {
  try {
    const draft = JSON.parse(localStorage.getItem(cacheKey));
    return draft?.version === 1 && Date.now() - draft.timestamp < 86400000
      ? draft
      : null;
  } catch {
    return null;
  }
}
function policy(value) {
  return (
    {
      自动发布: "AUTO",
      仅生成草稿: "DRAFT_ONLY",
      发布前确认: "CONFIRM_BEFORE_PUBLISH",
    }[value] ||
    (["AUTO", "DRAFT_ONLY", "CONFIRM_BEFORE_PUBLISH"].includes(value)
      ? value
      : "CONFIRM_BEFORE_PUBLISH")
  );
}
export function useCreateDraft() {
  const router = useRouter(),
    route = useRoute(),
    cached = cachedDraft();
  const linkedSessionId =
    typeof route.query.session_id === "string"
      ? route.query.session_id.trim()
      : "";
  let preserveLocalCache = Boolean(linkedSessionId);
  const form = reactive({
    productName: cached?.productName || "",
    categoryIntent: cached?.categoryIntent || "",
    skuColors: cached?.skuColors || "",
    publishPolicy: policy(cached?.publishPolicy),
    albumName: cached?.albumName ?? "1688自动上架",
    imageGeneration: cached?.imageGeneration || imageGenerationForm(),
  });
  const sessionId = ref(linkedSessionId || cached?.sessionId || ""),
    revision = ref(Number(cached?.sessionRevision || 0));
  const files = reactive(
      Object.fromEntries(Object.keys(assetSlots).map((slot) => [slot, []])),
    ),
    assets = ref([]);
  const restoring = ref(true),
    restoreFailed = ref(false),
    assetBusy = ref(false),
    creating = ref(false),
    locked = ref(false),
    assetError = ref(""),
    draftState = ref(cached ? "草稿已恢复" : "草稿未提交");
  const messages = ref([]),
    actions = ref([]),
    assistantInput = ref(""),
    assistantBusy = ref(false);
  let sessionPromise,
    syncQueue = Promise.resolve(),
    syncTimer,
    completed = false,
    lastSynced = "";
  const urls = new Map();
  const blocked = computed(
    () =>
      restoring.value ||
      restoreFailed.value ||
      assetBusy.value ||
      creating.value ||
      locked.value ||
      assistantBusy.value,
  );
  const completion = computed(
    () =>
      Number(Boolean(form.productName.trim())) +
      Number(Boolean(form.categoryIntent.trim())) +
      Number(Boolean(normalizeSkuColors(form.skuColors).length)) +
      Number(
        assets.value.some((a) => a.slot === "main"),
      ),
  );
  function count(slot) {
    return (
      assets.value.filter((a) => a.slot === slot).length + files[slot].length
    );
  }
  function assetUrl(asset) {
    return (
      "/api/v2/agent/sessions/" +
      encodeURIComponent(sessionId.value) +
      "/assets/" +
      encodeURIComponent(asset.asset_id) +
      "/content"
    );
  }
  function localUrl(file) {
    if (!urls.has(file)) urls.set(file, URL.createObjectURL(file));
    return urls.get(file);
  }
  function cleanupUrls() {
    for (const [file, url] of urls)
      if (!Object.values(files).some((list) => list.includes(file))) {
        URL.revokeObjectURL(url);
        urls.delete(file);
      }
  }
  const mainPreview = computed(() => {
    const asset = assets.value.find((a) => a.slot === "main"),
      file = files.main[0];
    return asset
      ? {
          name: asset.original_name,
          size: asset.size_bytes,
          url: assetUrl(asset),
        }
      : file
        ? { name: file.name, size: file.size, url: localUrl(file) }
        : null;
  });
  function persist() {
    if (completed || preserveLocalCache) return;
    try {
      localStorage.setItem(
        cacheKey,
        JSON.stringify({
          version: 1,
          timestamp: Date.now(),
          ...form,
          sessionId: sessionId.value,
          sessionRevision: revision.value,
        }),
      );
    } catch {
      draftState.value = "浏览器存储不可用";
    }
  }
  function payload(values = form) {
    let generation = null;
    try {
      generation = buildImageGenerationInput(values.imageGeneration, values.productName, assets.value);
    } catch {
      // 创建草稿可暂存未完成表单；提交任务前完整校验。
    }
    return {
      revision: revision.value,
      product_name: values.productName.trim() || null,
      category_intent: values.categoryIntent.trim(),
      sku_colors: normalizeSkuColors(values.skuColors),
      pricing_intent: "specification",
      publish_policy: values.publishPolicy,
      album_name: values.albumName.trim() || null,
      image_generation: generation,
    };
  }
  async function ensureSession() {
    if (sessionId.value) return sessionId.value;
    if (!sessionPromise)
      sessionPromise = (async () => {
        const session = await api.createSession({
          action: "CREATE_LISTING",
          ...payload(),
        });
        sessionId.value = session.session_id;
        revision.value = session.revision || 0;
        persist();
        return session.session_id;
      })().finally(() => {
        sessionPromise = null;
      });
    return sessionPromise;
  }
  function fingerprint(values = form) {
    const { revision: ignored, ...fields } = payload(values);
    return JSON.stringify(fields);
  }
  function sync() {
    const operation = syncQueue
      .catch(() => {})
      .then(async () => {
        if (locked.value || completed || restoreFailed.value) return;
        await ensureSession();
        if (lastSynced === fingerprint()) return;
        const update = async () => {
          const body = payload();
          const signature = fingerprint();
          const session = await api.patchSessionDraft(sessionId.value, body);
          revision.value = session.revision;
          lastSynced = signature;
          persist();
          draftState.value = "草稿已同步";
          return session;
        };
        try {
          return await update();
        } catch (e) {
          if (e.status !== 409) throw e;
          const latest = await api.getSession(sessionId.value);
          revision.value = latest.revision;
          if (latest.active_task_id || latest.status === "CANCELLED") {
            locked.value = true;
            throw new Error("任务已提交或取消，请重新创建草稿");
          }
          return update();
        }
      });
    syncQueue = operation;
    return operation;
  }
  function schedule() {
    clearTimeout(syncTimer);
    syncTimer = setTimeout(
      () =>
        sync().catch(() => {
          draftState.value = "本地草稿已保存，服务端同步失败";
        }),
      500,
    );
  }
  watch(
    form,
    () => {
      if (restoring.value || locked.value || completed) return;
      persist();
      draftState.value = "草稿已保存";
      schedule();
    },
    { flush: "sync" },
  );
  function serverForm(session) {
    const context = session.product_context || {};
    return {
      productName: context.product_name || "",
      categoryIntent: context.category_intent || "",
      skuColors: (context.sku_colors || []).join("、"),
      publishPolicy: policy(session.goal?.publish_policy),
      albumName: session.album_name ?? "1688自动上架",
      imageGeneration: imageGenerationForm(context.image_generation),
    };
  }
  function applySession(session) {
    Object.assign(form, serverForm(session));
    revision.value = session.revision;
    lastSynced = fingerprint();
  }
  async function loadAssistant() {
    const result = await Promise.all([
      api.getMessages(sessionId.value),
      api.getAssistantActions(sessionId.value),
    ]);
    messages.value = result[0];
    actions.value = result[1];
  }
  async function restore() {
    restoring.value = true;
    restoreFailed.value = false;
    try {
      if (!sessionId.value) return;
      const [session, remote, msgs, acts] = await Promise.all([
        api.getSession(sessionId.value),
        api.getAssets(sessionId.value),
        api.getMessages(sessionId.value),
        api.getAssistantActions(sessionId.value),
      ]);
      const serverUpdated = Date.parse(session.updated_at || "") || 0;
      const serverSignature = fingerprint(serverForm(session));
      if (
        linkedSessionId ||
        !cached ||
        fingerprint() === serverSignature ||
        cached.timestamp <= serverUpdated
      )
        applySession(session);
      else {
        revision.value = session.revision;
        lastSynced = serverSignature;
      }
      assets.value = remote;
      messages.value = msgs;
      actions.value = acts;
      locked.value =
        Boolean(session.active_task_id) || session.status === "CANCELLED";
      persist();
      if (!locked.value && fingerprint() !== lastSynced) schedule();
    } catch (e) {
      if (e.status === 404) {
        sessionId.value = "";
        revision.value = 0;
        assets.value = [];
        persist();
      } else {
        restoreFailed.value = true;
        assetError.value = "素材恢复失败，请重试：" + api.errorMessage(e);
        notify(assetError.value, true);
      }
    } finally {
      restoring.value = false;
    }
  }
  async function upload(slot) {
    await ensureSession();
    for (const file of [...files[slot]]) {
      const asset = await api.uploadAsset(sessionId.value, slot, file);
      if (!assets.value.some((a) => a.asset_id === asset.asset_id))
        assets.value.push(asset);
      files[slot] = files[slot].filter((f) => f !== file);
      cleanupUrls();
    }
    persist();
  }
  async function saveAssets(slot) {
    if (blocked.value) return;
    assetBusy.value = true;
    assetError.value = "";
    try {
      await upload(slot);
    } catch (e) {
      assetError.value = "上传失败：" + api.errorMessage(e);
      notify(assetError.value, true);
    } finally {
      assetBusy.value = false;
    }
  }
  async function selectFiles(slot, selected) {
    if (blocked.value || !selected.length) return;
    if (count(slot) + selected.length > assetSlots[slot][1])
      return notify(
        "最多还能上传 " +
          Math.max(0, assetSlots[slot][1] - count(slot)) +
          " 份" +
          assetSlots[slot][0],
        true,
      );
    files[slot].push(...selected);
    await saveAssets(slot);
  }
  async function removeAsset(slot, entry) {
    if (blocked.value) return;
    assetBusy.value = true;
    assetError.value = "";
    try {
      if (entry.asset_id) {
        try {
          await api.deleteAsset(sessionId.value, entry.asset_id);
        } catch (e) {
          if (e.status !== 404) throw e;
        }
        assets.value = assets.value.filter(
          (a) => a.asset_id !== entry.asset_id,
        );
      } else files[slot] = files[slot].filter((file) => file !== entry);
      cleanupUrls();
      persist();
      notify("素材已删除");
    } catch (e) {
      assetError.value = "删除失败：" + api.errorMessage(e);
      notify(assetError.value, true);
    } finally {
      assetBusy.value = false;
    }
  }
  async function sendAssistant() {
    const content = assistantInput.value.trim();
    if (!content || blocked.value) return;
    assistantBusy.value = true;
    clearTimeout(syncTimer);
    try {
      await sync();
      await api.sendAssistantTurn(sessionId.value, content);
      await loadAssistant();
      assistantInput.value = "";
    } catch (e) {
      notify(api.errorMessage(e), true);
    } finally {
      assistantBusy.value = false;
    }
  }
  function goTask(taskId, runId) {
    rememberTask(taskId, sessionId.value, runId || "");
    return router.push(taskLocation(taskId, sessionId.value, runId));
  }
  async function createTask(action) {
    if (blocked.value) return;
    if (
      !form.productName.trim() ||
      !form.categoryIntent.trim() ||
      !normalizeSkuColors(form.skuColors).length ||
      !count("main")
    )
      return notify(
        "请填写商品名称、类目和 SKU 颜色，并上传商品主图",
        true,
      );
    try {
      buildImageGenerationInput(form.imageGeneration, form.productName, assets.value);
    } catch (e) {
      return notify(e.message, true);
    }
    creating.value = true;
    clearTimeout(syncTimer);
    let committedId = "";
    try {
      if (action) await syncQueue;
      else await sync();
      for (const slot of Object.keys(assetSlots))
        if (files[slot].length) await upload(slot);
      let taskId, runId;
      if (action) {
        const result = await api.confirmAssistantAction(
          sessionId.value,
          action.action_id,
        );
        if (
          ["REJECTED", "EXPIRED", "CANCELLED"].includes(result.status) ||
          !result.task_id
        )
          throw new Error(result.detail || "助手动作未执行");
        taskId = result.task_id;
        runId = result.run_id;
      } else {
        const committed = await api.commitSession(sessionId.value, {
          album_name: form.albumName.trim() || null,
        });
        committedId = committed.task_id;
        locked.value = true;
        const run = await api.startRun(
          sessionId.value,
          assistantInput.value.trim(),
        );
        taskId = committedId;
        runId = run.run_id;
      }
      completed = true;
      locked.value = true;
      if (!preserveLocalCache) localStorage.removeItem(cacheKey);
      await goTask(taskId, runId);
    } catch (e) {
      notify(api.errorMessage(e), true);
      if (committedId) {
        completed = true;
        localStorage.removeItem(cacheKey);
        await goTask(committedId, "");
      }
    } finally {
      creating.value = false;
    }
  }
  async function confirmAction(action) {
    if (action.intent === "CREATE_TASK") return createTask(action);
    if (blocked.value) return;
    assistantBusy.value = true;
    clearTimeout(syncTimer);
    try {
      await syncQueue;
      const result = await api.confirmAssistantAction(
        sessionId.value,
        action.action_id,
      );
      if (["REJECTED", "EXPIRED", "CANCELLED"].includes(result.status))
        throw new Error(result.detail || "动作未执行");
      applySession(await api.getSession(sessionId.value));
      await loadAssistant();
      persist();
      notify(result.detail || "操作已执行");
    } catch (e) {
      notify(api.errorMessage(e), true);
    } finally {
      assistantBusy.value = false;
    }
  }
  async function cancelAction(action) {
    if (blocked.value) return;
    assistantBusy.value = true;
    try {
      await api.cancelAssistantAction(sessionId.value, action.action_id);
      await loadAssistant();
    } catch (e) {
      notify(api.errorMessage(e), true);
    } finally {
      assistantBusy.value = false;
    }
  }
  function flush() {
    clearTimeout(syncTimer);
    persist();
    if (!blocked.value && !completed && sessionId.value) sync().catch(() => {});
  }
  function newDraft() {
    const wasLinkedSession = preserveLocalCache;
    if (wasLinkedSession) {
      const query = { ...route.query };
      delete query.session_id;
      router.replace({ name: "create", query });
    }
    completed = false;
    locked.value = false;
    sessionId.value = "";
    revision.value = 0;
    assets.value = [];
    messages.value = [];
    actions.value = [];
    assistantInput.value = "";
    assetError.value = "";
    lastSynced = "";
    for (const slot of Object.keys(files)) files[slot] = [];
    Object.assign(form, {
      productName: "",
      categoryIntent: "",
      skuColors: "",
      publishPolicy: "CONFIRM_BEFORE_PUBLISH",
      albumName: "1688自动上架",
      imageGeneration: imageGenerationForm(),
    });
    cleanupUrls();
    preserveLocalCache = false;
    if (!wasLinkedSession) persist();
  }
  onMounted(() => {
    restore();
    window.addEventListener("pagehide", persist);
  });
  onActivated(() => {
    if (completed) newDraft();
  });
  onDeactivated(flush);
  onBeforeUnmount(() => {
    clearTimeout(syncTimer);
    window.removeEventListener("pagehide", persist);
    for (const url of urls.values()) URL.revokeObjectURL(url);
  });
  return {
    form,
    sessionId,
    files,
    assets,
    restoring,
    restoreFailed,
    assetBusy,
    creating,
    locked,
    assetError,
    draftState,
    blocked,
    completion,
    mainPreview,
    messages,
    actions,
    assistantInput,
    assistantBusy,
    count,
    assetUrl,
    localUrl,
    selectFiles,
    saveAssets,
    removeAsset,
    sendAssistant,
    createTask,
    confirmAction,
    cancelAction,
    restore,
    newDraft,
  };
}
