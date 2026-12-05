<script setup>
import { computed, nextTick, ref, watch } from "vue";
import { formatTime } from "../utils/format.js";
import { SendHorizontal } from "lucide-vue-next";
const props = defineProps({ model: { type: Object, required: true } });
const list = ref(null);
const messages = computed(() =>
  props.model.messages.length
    ? props.model.messages
    : [
        {
          role: "assistant",
          content:
            "你好，我会帮你准备这次商品发布。先填写商品名称、类目、SKU 颜色并上传必填素材。",
        },
      ],
);
function actionFor(message) {
  return props.model.actions.find(
    (a) =>
      a.action_id === message.metadata?.action_id && a.status === "PENDING",
  );
}
watch(
  () => props.model.messages,
  async () => {
    await nextTick();
    if (list.value) list.value.scrollTop = list.value.scrollHeight;
  },
);
</script>
<template>
  <aside class="side-panel assistant-panel" aria-label="AI 商品发布助手">
    <header class="assistant-head">
      <span class="assistant-icon"><UiIcon name="Sparkles" :size="20" /></span
      ><strong>商品发布助手</strong
      ><span class="assistant-state">{{
        model.assistantBusy ? "正在处理…" : "草稿模式"
      }}</span>
    </header>
    <div
      ref="list"
      class="assistant-messages"
      id="assistant-messages"
      aria-live="polite"
    >
      <article
        v-for="(message, index) in messages"
        :key="message.message_id || index"
        class="assistant-message"
        :class="{ user: message.role === 'user' }"
      >
        <span class="assistant-avatar"
          ><UiIcon
            v-if="message.role !== 'user'"
            name="Sparkles"
            :size="14"
          /><span v-else>你</span></span
        >
        <div class="assistant-copy">
          <div class="assistant-meta">
            <strong>{{
              message.role === "user" ? "你的补充" : "发布助手"
            }}</strong
            ><time>{{ formatTime(message.created_at) }}</time>
          </div>
          <p>{{ message.content }}</p>
          <div v-if="actionFor(message)" class="assistant-suggestions">
            <button
              type="button"
              :disabled="model.blocked"
              @click="model.confirmAction(actionFor(message))"
            >
              确认执行</button
            ><button
              type="button"
              :disabled="model.blocked"
              @click="model.cancelAction(actionFor(message))"
            >
              取消
            </button>
          </div>
        </div>
      </article>
    </div>
    <form
      id="assistant-form"
      class="assistant-composer"
      @submit.prevent="model.sendAssistant"
    >
      <textarea
        id="assistant-input"
        v-model="model.assistantInput"
        :disabled="model.blocked"
        placeholder="补充这次商品发布的要求"
        aria-label="补充要求"
      ></textarea
      ><button
        type="submit"
        class="assistant-send"
        :aria-label="model.assistantBusy ? '正在发送' : '发送'"
        :data-tooltip="model.assistantBusy ? '正在发送' : '发送'"
        :disabled="model.blocked || !model.assistantInput.trim()"
      >
        <SendHorizontal :size="17" />
      </button>
    </form>
  </aside>
</template>
