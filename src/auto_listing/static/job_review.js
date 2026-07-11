/** 本脚本负责本地商品草稿页面的标题、属性、SKU、图片、交易物流和确认动作。 */

const app = document.querySelector("#review-app");
const message = document.querySelector("#message");

/** 返回当前任务草稿 API 的公共地址。 */
function draftApi(path) {
  return `/api/jobs/${encodeURIComponent(app.dataset.jobId)}/draft${path}`;
}

/** 返回当前任务相册上传与发布参数 API 的公共地址。 */
function payloadApi(path) {
  return `/api/jobs/${encodeURIComponent(app.dataset.jobId)}${path}`;
}

/** 返回当前页面持有的草稿 revision。 */
function currentRevision() {
  return Number(app.dataset.revision);
}

/** 保存服务端返回的新草稿版本并显示操作结果，可按需刷新页面。 */
function acceptDraft(draft, text, reloadPage = false) {
  app.dataset.revision = String(draft.revision);
  document.querySelector("#draft-revision").textContent = String(draft.revision);
  message.textContent = text;
  if (reloadPage) {
    window.setTimeout(() => window.location.reload(), 350);
  }
}

/** 调用 JSON 写接口，并把冲突或校验错误转换为页面提示。 */
async function sendJson(path, method, body) {
  const response = await fetch(draftApi(path), {
    method,
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(body),
  });
  const data = await response.json();
  if (!response.ok) {
    const detail = Array.isArray(data.detail)
      ? data.detail.map((item) => item.message || item.msg).join("；")
      : data.detail;
    throw new Error(detail || `请求失败：HTTP ${response.status}`);
  }
  return data;
}

/** 从 data 属性中解析服务端写入的 JSON 值。 */
function parseDataJson(value) {
  return JSON.parse(value);
}

/** 读取多行 URL 文本框，空行会被忽略。 */
function readUrlLines(selector) {
  return document.querySelector(selector).value
    .split(/\r?\n/u)
    .map((line) => line.trim())
    .filter(Boolean);
}

/** 读取 JSON 文本框，空内容按空对象保存。 */
function readJsonTextarea(selector, label) {
  const text = document.querySelector(selector).value.trim();
  if (!text) {
    return {};
  }
  try {
    return JSON.parse(text);
  } catch (error) {
    throw new Error(`${label} 不是合法 JSON`);
  }
}

/** 保存人工选择或修改的商品标题。 */
async function saveTitle() {
  const draft = await sendJson("/title", "PUT", {
    revision: currentRevision(),
    selected_title: document.querySelector("#selected-title").value,
  });
  acceptDraft(draft, "标题已保存");
}

/** 收集并保存当前页面全部普通属性值。 */
async function saveAttributes() {
  const attributes = {};
  document.querySelectorAll("[data-attribute]").forEach((field) => {
    if (field.tagName === "SELECT") {
      const option = field.selectedOptions[0];
      attributes[field.dataset.attribute] = {
        value: field.value ? JSON.parse(field.value) : null,
        text: field.value ? option.dataset.text : null,
      };
    } else {
      attributes[field.dataset.attribute] = {
        value: field.value || null,
        text: field.value || null,
      };
    }
  });
  const draft = await sendJson("/attributes", "PUT", {
    revision: currentRevision(), attributes,
  });
  acceptDraft(draft, "普通属性已保存");
}

/** 收集销售属性勾选值，并触发服务端重新生成 SKU 组合。 */
async function saveSaleProperties() {
  const sale_properties = {};
  document.querySelectorAll("[data-sale-property]:checked").forEach((field) => {
    const name = field.dataset.saleProperty;
    if (!sale_properties[name]) {
      sale_properties[name] = [];
    }
    sale_properties[name].push({
      value: parseDataJson(field.dataset.saleValue),
      text: field.dataset.saleText,
      image_url: null,
    });
  });
  const draft = await sendJson("/sale-properties", "PUT", {
    revision: currentRevision(), sale_properties,
  });
  acceptDraft(draft, "销售属性已保存，正在刷新 SKU 表", true);
}

/** 收集 SKU 表格中的人工价格、库存、编码和图片 URL。 */
async function saveSkus() {
  const skus = Array.from(document.querySelectorAll("[data-sku-index]")).map((row) => {
    const stock = row.querySelector('[data-sku-field="stock"]').value.trim();
    return {
      combination_key: row.dataset.skuKey,
      sale_values: parseDataJson(row.dataset.saleValues),
      price: row.querySelector('[data-sku-field="price"]').value.trim() || null,
      stock: stock === "" ? null : Number(stock),
      sku_code: row.querySelector('[data-sku-field="sku_code"]').value.trim(),
      image_url: row.querySelector('[data-sku-field="image_url"]').value.trim() || null,
    };
  });
  const draft = await sendJson("/skus", "PUT", {
    revision: currentRevision(), skus,
  });
  acceptDraft(draft, "SKU 商业字段已保存");
}

/** 保存用户人工排序后的主图、详情图和 SKU 图。 */
async function saveImageGroups() {
  const main_images = readUrlLines("#main-images");
  const detail_images = readUrlLines("#detail-images");
  const sku_images = readUrlLines("#sku-images");
  const draft = await sendJson("/image-groups", "PUT", {
    revision: currentRevision(),
    images: {
      image_urls_id: [
        String(main_images.length),
        String(detail_images.length),
        String(sku_images.length),
      ],
      main_images,
      detail_images,
      sku_images,
    },
  });
  acceptDraft(draft, "图片分组已保存，正在刷新预览", true);
}

/** 保存后续发布 Payload 会使用的交易和物流草稿字段。 */
async function saveTerms() {
  const logistics = readJsonTextarea("#logistics-json", "物流 JSON");
  const trade = readJsonTextarea("#trade-json", "交易 JSON");
  const draft = await sendJson("/terms", "PUT", {
    revision: currentRevision(), logistics, trade,
  });
  acceptDraft(draft, "交易与物流草稿已保存");
}

/** 校验并确认当前内容草稿，不触发正式发布。 */
async function approveContent() {
  const draft = await sendJson("/approve-content", "POST", {
    revision: currentRevision(),
  });
  acceptDraft(draft, "内容已确认，仍未发布到 1688");
}

/** 显式请求上传相册图片并生成本地发布参数，绝不调用商品发布接口。 */
async function preparePayload() {
  const response = await fetch(payloadApi("/prepare-payload"), {method: "POST"});
  const data = await response.json();
  if (!response.ok) {
    const detail = Array.isArray(data.detail)
      ? data.detail.map((item) => item.message || item.msg).join("；")
      : data.detail;
    throw new Error(detail || `准备发布参数失败：HTTP ${response.status}`);
  }
  message.textContent = "发布参数已生成，任务停在 READY_FOR_PUBLISH；尚未创建 1688 商品。";
}

/** 统一执行页面异步动作并展示可行动错误。 */
async function runAction(action) {
  message.textContent = "正在保存…";
  try {
    await action();
  } catch (error) {
    message.textContent = `${error.message}。如果是 revision 冲突，请刷新页面后重试。`;
  }
}

document.querySelectorAll(".candidate").forEach((button) => {
  button.addEventListener("click", () => {
    document.querySelector("#selected-title").value = button.dataset.title;
  });
});
document.querySelector("#save-title").addEventListener("click", () => runAction(saveTitle));
document.querySelector("#save-attributes").addEventListener("click", () => runAction(saveAttributes));
document.querySelector("#save-sale-properties").addEventListener("click", () => runAction(saveSaleProperties));
document.querySelector("#save-skus").addEventListener("click", () => runAction(saveSkus));
document.querySelector("#save-image-groups").addEventListener("click", () => runAction(saveImageGroups));
document.querySelector("#save-terms").addEventListener("click", () => runAction(saveTerms));
document.querySelector("#approve-content").addEventListener("click", () => runAction(approveContent));
document.querySelector("#prepare-payload").addEventListener("click", () => runAction(preparePayload));
