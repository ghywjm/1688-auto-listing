export function imageGenerationForm(input = null) {
  return {
    enabled: Boolean(input),
    product_asset_ids: input?.product_asset_ids || [],
    front_asset_id: input?.front_asset_id || "",
    ai_mine_asset_id: input?.ai_mine_asset_id || "",
    detail_asset_ids: input?.detail_asset_ids || [],
    variants: (input?.variants || []).map((v) => ({ ...v })),
    paramsText: Object.entries(input?.params || {}).map(([k, v]) => `${k}=${v}`).join("\n"),
    businessText: (input?.business_positioning || []).join("\n"),
    packagingText: (input?.claim_constraints?.packaging_notes || []).join("\n"),
    forbiddenText: (input?.claim_constraints?.forbidden_claims || []).join("\n"),
    unknownText: (input?.claim_constraints?.unknown_facts || []).join("\n"),
  };
}

const lines = (text) => String(text || "").split("\n").map((s) => s.trim()).filter(Boolean);

export function buildImageGenerationInput(form, productName, assets) {
  if (!form.enabled) return null;
  if (!productName.trim()) throw new Error("请先填写商品名");
  if (!form.product_asset_ids.length || form.product_asset_ids.length > 6)
    throw new Error("请选择 1–6 张商品原图");
  const shared = [...form.product_asset_ids, ...form.detail_asset_ids];
  if (!form.product_asset_ids.includes(form.front_asset_id))
    throw new Error("请在商品原图中选择正面图");
  if (form.ai_mine_asset_id && !shared.includes(form.ai_mine_asset_id))
    throw new Error("请重新选择 AI 挖掘依据图");
  if (!form.variants.length || form.variants.filter((v) => v.is_main).length !== 1)
    throw new Error("请添加视觉规格，并明确选择一个主规格");
  const variants = form.variants.map((v) => {
    if (!v.color_name.trim()) throw new Error("请填写每个视觉规格名称");
    const reference = v.reference_asset_id || (v.is_main ? form.front_asset_id : null);
    if (!v.image_asset_id && !shared.includes(reference))
      throw new Error(`请为“${v.color_name}”选择同规格原图`);
    return {
      client_variant_id: v.client_variant_id, color_name: v.color_name.trim(),
      image_asset_id: v.image_asset_id || null,
      reference_asset_id: v.image_asset_id ? null : reference,
      is_main: Boolean(v.is_main),
    };
  });
  const ids = [...shared, ...variants.filter((v) => v.image_asset_id).map((v) => v.image_asset_id)];
  if (new Set(ids).size !== ids.length) throw new Error("相同原图请使用同规格引用");
  if (ids.some((id) => !assets.some((a) => a.asset_id === id)))
    throw new Error("部分原图已删除，请重新选择");
  const params = {};
  for (const line of lines(form.paramsText)) {
    const split = line.indexOf("=");
    if (split <= 0) throw new Error("商品参数请每行填写：参数名=已确认值");
    const key = line.slice(0, split).trim();
    if (key in params) throw new Error("商品参数名不能重复");
    params[key] = line.slice(split + 1).trim();
  }
  return {
    product_name: productName.trim(), product_asset_ids: [...form.product_asset_ids],
    front_asset_id: form.front_asset_id, ai_mine_asset_id: form.ai_mine_asset_id || null,
    detail_asset_ids: [...form.detail_asset_ids], variants, params,
    business_positioning: lines(form.businessText),
    claim_constraints: {
      packaging_notes: lines(form.packagingText), forbidden_claims: lines(form.forbiddenText),
      unknown_facts: lines(form.unknownText),
    },
  };
}
