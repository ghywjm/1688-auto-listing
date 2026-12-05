import { computed, onBeforeUnmount, ref, watch } from "vue";
import { api } from "../api/client.js";

export function useListingReview(taskId) {
  const review = ref(null),
    product = ref(null),
    schema = ref({}),
    busy = ref(false),
    error = ref(""),
    dirty = ref(false),
    confirm = ref(false);
  let baseline = "",
    timer,
    disposed = false;
  const root = () =>
    "/api/v2/tasks/" + encodeURIComponent(taskId.value) + "/review";
  const ready = computed(
    () =>
      !!review.value?.payload_sha256 &&
      review.value.prepared_revision === review.value.revision &&
      !dirty.value,
  );
  const canPublish = computed(
    () => ready.value && review.value.publish_policy !== "DRAFT_ONLY",
  );
  function accept(value) {
    review.value = value;
    product.value = structuredClone(value.product);
    baseline = JSON.stringify(value.product);
    dirty.value = false;
    confirm.value = false;
  }
  watch(
    product,
    (value) => {
      dirty.value = !!value && JSON.stringify(value) !== baseline;
      if (dirty.value) confirm.value = false;
    },
    { deep: true, flush: "sync" },
  );
  async function load() {
    if (!taskId.value || busy.value || dirty.value || disposed) return;
    try {
      const identity = taskId.value;
      const value = await api.reviewRequest("GET", root());
      if (disposed || dirty.value || busy.value || identity !== taskId.value)
        return;
      if (!review.value || value.revision !== review.value.revision) {
        accept(value);
        schema.value = await api.reviewRequest("GET", root() + "/schema");
        if (
          value.collection_complete &&
          !value.product.category &&
          !value.category_resolution?.status &&
          value.input_context?.category_intent
        )
          await resolveInputCategory();
      }
      error.value = "";
    } catch (e) {
      if (e.status !== 404 && e.status !== 503)
        error.value = api.errorMessage(e);
    }
  }
  async function perform(action) {
    if (busy.value) return;
    busy.value = true;
    error.value = "";
    try {
      return await action();
    } catch (e) {
      error.value = api.errorMessage(e);
    } finally {
      busy.value = false;
    }
  }
  async function saveNow() {
    const fields = [
      "selected_title",
      "attributes",
      "sale_properties",
      "skus",
      "images",
      "videos",
      "intelligent_detail",
      "logistics",
      "trade",
      "pricing",
      "customization",
    ];
    const original = JSON.parse(baseline);
    const current = JSON.parse(JSON.stringify(product.value));
    for (const sku of current.skus) {
      if (sku.price != null) sku.price = String(sku.price);
      for (const key of [
        "stock",
        "weight_g",
        "length_cm",
        "width_cm",
        "height_cm",
      ])
        if (sku[key] === "") sku[key] = null;
    }
    const changes = Object.fromEntries(
      fields
        .filter(
          (key) =>
            JSON.stringify(current[key]) !== JSON.stringify(original[key]),
        )
        .map((key) => [key, current[key]]),
    );
    if (Object.keys(changes).length)
      accept(
        await api.reviewRequest("PATCH", root(), {
          expected_revision: review.value.revision,
          changes,
        }),
      );
  }
  const save = () => perform(saveNow);
  const resolveInputCategory = () =>
    perform(async () => {
      await saveNow();
      accept(
        await api.reviewRequest(
          "POST",
          root() + "/input-category",
          {
            expected_revision: review.value.revision,
          },
          120000,
        ),
      );
      schema.value = await api.reviewRequest("GET", root() + "/schema");
    });
  const assemble = () =>
    perform(async () => {
      await saveNow();
      accept(
        await api.reviewRequest(
          "POST",
          root() + "/assemble",
          {
            expected_revision: review.value.revision,
          },
          180000,
        ),
      );
      schema.value = await api.reviewRequest("GET", root() + "/schema");
      if (review.value.assembled_revision !== review.value.revision) return;
      accept(
        await api.reviewRequest(
          "POST",
          root() + "/prepare",
          {
            expected_revision: review.value.revision,
          },
          180000,
        ),
      );
      schema.value = await api.reviewRequest("GET", root() + "/schema");
    });
  const prepare = () =>
    perform(async () => {
      await saveNow();
      accept(
        await api.reviewRequest(
          "POST",
          root() + "/prepare",
          { expected_revision: review.value.revision },
          180000,
        ),
      );
      schema.value = await api.reviewRequest("GET", root() + "/schema");
    });
  const selectCategory = (id) =>
    perform(async () => {
      await saveNow();
      accept(
        await api.reviewRequest("POST", root() + "/category", {
          expected_revision: review.value.revision,
          category_id: id,
        }),
      );
      schema.value = await api.reviewRequest("GET", root() + "/schema");
    });
  const publish = () =>
    perform(async () => {
      if (!canPublish.value || !confirm.value) return;
      return api.reviewRequest(
        "POST",
        root() + "/publish",
        {
          expected_revision: review.value.revision,
          payload_sha256: review.value.payload_sha256,
          confirmed: true,
        },
        180000,
      );
    });
  watch(
    taskId,
    () => {
      review.value = null;
      product.value = null;
      baseline = "";
      dirty.value = false;
      clearInterval(timer);
      load();
      timer = setInterval(load, 3000);
    },
    { immediate: true },
  );
  onBeforeUnmount(() => {
    disposed = true;
    clearInterval(timer);
  });
  function preview(url) {
    return /^https?:\/\//i.test(url)
      ? url
      : root() + "/asset?source=" + encodeURIComponent(url);
  }
  return {
    review,
    product,
    schema,
    busy,
    error,
    dirty,
    confirm,
    ready,
    canPublish,
    root,
    save,
    assemble,
    resolveInputCategory,
    prepare,
    selectCategory,
    publish,
    perform,
    preview,
  };
}
