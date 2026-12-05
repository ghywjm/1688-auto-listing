<script setup>
import { computed, ref } from "vue";
import { assetSlots } from "../composables/useCreateDraft.js";
import { notify } from "../composables/useToast.js";
import { X } from "lucide-vue-next";
const props = defineProps({ model: { type: Object, required: true } });
const dialog = ref(null),
  managedSlot = ref("main"),
  inputs = new Map();
const entries = computed(() => [
  ...props.model.assets.filter((a) => a.slot === managedSlot.value),
  ...props.model.files[managedSlot.value],
]);
function size(bytes) {
  return bytes >= 1048576
    ? (bytes / 1048576).toFixed(1) + " MB"
    : Math.max(1, Math.round((bytes || 0) / 1024)) + " KB";
}
function open(slot) {
  managedSlot.value = slot;
  dialog.value.showModal();
}
function choose(slot) {
  if (props.model.blocked) return;
  if (props.model.count(slot) >= assetSlots[slot][1]) {
    if (!dialog.value.open) open(slot);
    return notify("该类素材已满，请先删除误传素材", true);
  }
  inputs.get(slot)?.click();
}
function changed(slot, event) {
  managedSlot.value = slot;
  const files = Array.from(event.target.files || []);
  event.target.value = "";
  props.model.selectFiles(slot, files);
}
function add(slot) {
  managedSlot.value = slot;
  choose(slot);
}
function drop(slot, event) {
  if (props.model.blocked) return;
  managedSlot.value = slot;
  props.model.selectFiles(slot, Array.from(event.dataTransfer.files));
}
function retry() {
  if (props.model.files[managedSlot.value].length)
    props.model.saveAssets(managedSlot.value);
  else choose(managedSlot.value);
}
</script>
<template>
  <div class="asset-summary-field">
    <div class="asset-slot-tabs" role="group" aria-label="素材类型">
      <div
        v-for="([label, limit], slot) in assetSlots"
        :key="slot"
        :class="['asset-slot-tab', { active: managedSlot === slot }]"
        @dragover.prevent
        @drop.prevent="drop(slot, $event)"
      >
        <button
          type="button"
          class="asset-slot-select"
          :aria-label="'添加' + label"
          :title="'点击添加' + label + '，也可拖入文件'"
          :disabled="model.blocked"
          @click="add(slot)"
        >
          <UiIcon
            :name="
              slot.includes('video')
                ? 'Video'
                : slot === 'sku'
                  ? 'Tag'
                  : 'Image'
            "
            :size="15"
          /><strong>{{ label }}</strong
          ><span :id="'asset-' + slot + '-meta'"
            >{{ model.count(slot) }} / {{ limit }} ·
            {{ ["main", "sku"].includes(slot) ? "必填" : "可选" }}</span
          >
        </button>
        <button
          type="button"
          class="asset-manage icon-button"
          :data-slot="slot"
          :aria-label="'管理' + (slot === 'sku' ? ' ' : '') + label"
          :data-tooltip="'管理' + label"
          :disabled="model.restoring"
          @click="open(slot)"
        >
          <UiIcon name="FolderOpen" :size="15" />
        </button>
        <input
          :ref="
            (el) => {
              if (el) inputs.set(slot, el);
            }
          "
          class="sr-only"
          type="file"
          :id="'file-' + slot"
          :data-slot="slot"
          :accept="
            slot.includes('video')
              ? 'video/mp4,video/quicktime'
              : 'image/jpeg,image/png,image/webp'
          "
          :multiple="limit > 1"
          :disabled="model.blocked"
          @change="changed(slot, $event)"
        />
      </div>
    </div>
    <div
      v-if="entries.length || model.assetError"
      class="asset-area"
      :aria-busy="model.assetBusy"
    >
      <div
        v-for="entry in entries"
        :key="entry.asset_id || entry"
        class="asset-inline-row"
      >
        <div class="asset-thumbnail">
          <video
            v-if="(entry.media_type || entry.type || '').startsWith('video/')"
            :src="
              entry.asset_id ? model.assetUrl(entry) : model.localUrl(entry)
            "
            controls
            preload="metadata"
          ></video
          ><img
            v-else
            :src="
              entry.asset_id ? model.assetUrl(entry) : model.localUrl(entry)
            "
            :alt="entry.original_name || entry.name"
          />
        </div>
        <div class="asset-description">
          <strong>{{ entry.original_name || entry.name }}</strong
          ><span
            >{{ size(entry.size_bytes || entry.size) }} ·
            {{ entry.asset_id ? "已上传" : "待上传" }}</span
          >
        </div>
        <button
          type="button"
          class="icon-button delete-asset"
          :aria-label="'移除 ' + (entry.original_name || entry.name)"
          data-tooltip="删除素材"
          :disabled="model.blocked"
          @click="model.removeAsset(managedSlot, entry)"
        >
          <UiIcon name="Trash2" :size="17" />
        </button>
      </div>
      <button
        v-if="model.files[managedSlot].length"
        class="button secondary"
        type="button"
        :disabled="model.blocked"
        @click="model.saveAssets(managedSlot)"
      >
        <UiIcon name="RefreshCw" :size="16" />重试上传
      </button>
      <p v-if="model.assetError" class="field-error" role="alert">
        {{ model.assetError }}
      </p>
    </div>
    <dialog
      ref="dialog"
      id="asset-manager"
      class="asset-manager preview-dialog"
      aria-labelledby="asset-manager-title"
      @click="
        (e) => {
          if (e.target === dialog) dialog.close();
        }
      "
    >
      <header class="asset-manager-head">
        <div>
          <h2 id="asset-manager-title">{{ assetSlots[managedSlot][0] }}</h2>
          <p id="asset-manager-count">
            {{ entries.length }} / {{ assetSlots[managedSlot][1] }}
          </p>
        </div>
        <button
          type="button"
          class="asset-manager-close icon-button"
          id="asset-manager-close"
          aria-label="关闭素材管理"
          data-tooltip="关闭"
          @click="dialog.close()"
        >
          <X :size="18" />
        </button>
      </header>
      <div class="asset-manager-body">
        <p
          class="asset-manager-error"
          id="asset-manager-error"
          role="alert"
          :hidden="!model.assetError"
        >
          {{ model.assetError }}
        </p>
        <div
          class="asset-manager-list"
          id="asset-manager-list"
          :aria-busy="model.assetBusy"
        >
          <div
            class="asset-item"
            v-for="entry in entries"
            :key="entry.asset_id || entry"
          >
            <div class="asset-thumbnail">
              <video
                v-if="
                  (entry.media_type || entry.type || '').startsWith('video/')
                "
                :src="
                  entry.asset_id ? model.assetUrl(entry) : model.localUrl(entry)
                "
                controls
                preload="metadata"
              ></video
              ><img
                v-else
                :src="
                  entry.asset_id ? model.assetUrl(entry) : model.localUrl(entry)
                "
                :alt="entry.original_name || entry.name"
                loading="lazy"
              />
            </div>
            <button
              type="button"
              class="asset-remove icon-button"
              :aria-label="'删除 ' + (entry.original_name || entry.name)"
              data-tooltip="删除素材"
              :disabled="model.blocked"
              @click="model.removeAsset(managedSlot, entry)"
            >
              <X :size="18" /></button
            ><strong :title="entry.original_name || entry.name">{{
              entry.original_name || entry.name
            }}</strong
            ><small
              >{{ size(entry.size_bytes || entry.size)
              }}{{ entry.asset_id ? "" : " · 待上传" }}</small
            >
          </div>
        </div>
        <p
          class="asset-manager-empty"
          id="asset-manager-empty"
          :hidden="Boolean(entries.length)"
        >
          暂无素材
        </p>
      </div>
      <footer class="asset-manager-footer">
        <span id="asset-manager-status" role="status">{{
          model.assetBusy
            ? "正在保存素材变更…"
            : model.locked
              ? "任务已提交，素材只读"
              : ""
        }}</span
        ><button
          type="button"
          class="button primary primary-cta"
          id="asset-manager-upload"
          :disabled="
            model.blocked ||
            (entries.length >= assetSlots[managedSlot][1] &&
              !model.files[managedSlot].length)
          "
          @click="retry"
        >
          {{ model.files[managedSlot].length ? "重试上传" : "上传素材" }}
        </button>
      </footer>
    </dialog>
  </div>
</template>
