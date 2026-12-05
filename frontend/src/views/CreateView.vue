<script setup>
import { reactive, computed } from "vue";
import { useCreateDraft, normalizeSkuColors } from "../composables/useCreateDraft.js";
import AssetManager from "../components/AssetManager.vue";
import AssistantPanel from "../components/AssistantPanel.vue";
const draft = reactive(useCreateDraft());
const colors = computed(() => normalizeSkuColors(draft.form.skuColors));
const originals = computed(() => draft.assets.filter(asset => ["main", "sku", "detail_image"].includes(asset.slot)));
</script>
<template>
  <div class="create-view">
    <div class="page">
      <header class="page-heading">
        <div>
          <div class="eyebrow">NEW PRODUCT</div>
          <h1>新建商品</h1>
          <p>准备商品资料，交给工作流完成制作。</p>
        </div>
        <span class="saved-state" id="draft-state" role="status"
          ><UiIcon name="CheckCheck" :size="17" />{{ draft.draftState }}</span
        >
      </header>
      <div v-if="draft.restoreFailed" class="notice error" role="alert">
        {{ draft.assetError
        }}<button class="button secondary" type="button" @click="draft.restore">
          重新读取
        </button>
      </div>
      <div v-if="draft.locked" class="notice">
        当前草稿已提交或取消。<button
          class="button secondary"
          type="button"
          @click="draft.newDraft"
        >
          新建草稿
        </button>
      </div>
      <section class="create-layout layout">
        <article class="product-editor stage">
          <section class="editor-section">
            <div class="numbered-heading">
              <span>01</span>
              <h2>基础信息</h2>
              <span class="section-tag">必填</span>
            </div>
            <div class="basic-info-grid">
              <div>
                <div class="product-visual draft-visual">
                  <img
                    :hidden="!draft.mainPreview"
                    :src="draft.mainPreview?.url"
                    :alt="draft.mainPreview?.name || '商品主图'"
                  /><span
                    class="product-preview-empty"
                    id="main-preview-empty"
                    :hidden="Boolean(draft.mainPreview)"
                    ><UiIcon name="ImagePlus" :size="30" />尚未上传主图</span
                  >
                </div>
                <div class="product-caption visual-caption">
                  <span id="main-preview-name">{{
                    draft.mainPreview?.name || "商品主图"
                  }}</span
                  ><span id="main-preview-size">{{
                    draft.mainPreview
                      ? Math.max(1, Math.round(draft.mainPreview.size / 1024)) +
                        " KB"
                      : "未上传"
                  }}</span>
                </div>
              </div>
              <form
                id="task-form"
                class="form-fields form-column"
                @submit.prevent="draft.createTask()"
              >
                <fieldset :disabled="draft.blocked">
                  <label class="field-label" for="product-name"
                    >商品名称<span>*</span></label
                  ><input
                    id="product-name"
                    v-model="draft.form.productName"
                    placeholder="输入商品名称"
                    autocomplete="off"
                  /><label class="field-label" for="category"
                    >目标类目<span>*</span></label
                  ><input
                    id="category"
                    v-model="draft.form.categoryIntent"
                    placeholder="输入目标类目"
                    autocomplete="off"
                  /><label class="field-label" for="sku-colors"
                    >SKU 颜色<span>*</span></label
                  ><input
                    id="sku-colors"
                    v-model="draft.form.skuColors"
                    placeholder="例如：黑色、卡其色、米白色"
                    autocomplete="off"
                  />
                  <p class="field-note">多个颜色以逗号、顿号或换行分隔</p>
                </fieldset>
              </form>
            </div>
          </section>
          <section class="editor-section materials-section">
            <div class="numbered-heading">
              <span>02</span>
              <h2>商品素材</h2>
              <span class="section-endnote">点击添加，也可拖入文件</span>
            </div>
            <AssetManager :model="draft" />
            <div v-if="colors.length" class="advanced-grid">
              <label v-for="color in colors" :key="color">{{ color }}对应原图
                <select v-model="draft.form.skuBindings[color]" :disabled="draft.blocked">
                  <option :value="undefined">请选择对应颜色的商品原图</option>
                  <option v-for="asset in originals" :key="asset.asset_id" :value="asset.asset_id">{{ asset.original_name }}</option>
                </select>
              </label>
            </div>
          </section>
          <section class="editor-section advanced-section">
            <details class="advanced-settings">
              <summary class="advanced-toggle text-button">
                <UiIcon name="Settings2" :size="16" />高级设置<UiIcon
                  name="ChevronDown"
                  :size="15"
                />
              </summary>
              <div class="advanced-grid">
                <label
                  >发布策略<select
                    id="publish-policy"
                    v-model="draft.form.publishPolicy"
                    :disabled="draft.blocked"
                    aria-label="发布策略"
                  >
                    <option value="CONFIRM_BEFORE_PUBLISH">发布前确认</option>
                    <option value="DRAFT_ONLY">仅生成草稿</option>
                    <option value="AUTO">自动发布</option>
                  </select></label
                ><label
                  >相册名称<input
                    id="album-name"
                    v-model="draft.form.albumName"
                    :disabled="draft.blocked"
                    aria-label="相册名称"
                /></label>
              </div>
            </details>
          </section>
          <footer class="editor-footer stage-footer">
            <div class="stage-footer-note">
              <span class="completion-blocks"
                ><i
                  v-for="n in 4"
                  :key="n"
                  :class="{ complete: n <= draft.completion }"
                ></i></span
              ><b id="completion-count">输入完整度 {{ draft.completion }} / 4</b
              ><span class="sr-only" id="completion-copy">{{
                draft.completion === 4 ? "必填输入均已就绪" : "请补齐必填输入"
              }}</span>
            </div>
            <button
              type="button"
              class="button primary primary-cta"
              id="start-button"
              :disabled="draft.blocked"
              @click="draft.createTask()"
            >
              <UiIcon
                :name="draft.creating ? 'Loader2' : 'WandSparkles'"
                :size="18"
                :class="{ spin: draft.creating }"
              />{{ draft.creating ? "正在创建…" : "开始创建任务"
              }}<UiIcon name="ArrowRight" :size="17" />
            </button>
          </footer>
        </article>
        <AssistantPanel :model="draft" />
      </section>
    </div>
  </div>
</template>
