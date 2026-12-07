import test from "node:test";
import assert from "node:assert/strict";
import { imageGenerationForm, buildImageGenerationInput } from "../../frontend/src/utils/imageGenerationInput.js";

test("完整输入明确主规格与同规格依据，保持稳定身份并排除废弃字段", () => {
  const form = imageGenerationForm();
  Object.assign(form, { enabled: true, product_asset_ids: ["black", "white"], front_asset_id: "black",
    paramsText: "材质=纯棉\n尺寸=30cm", forbiddenText: "防水",
    variants: [
      { client_variant_id: "b", color_name: "黑色", is_main: true },
      { client_variant_id: "w", color_name: "白色", reference_asset_id: "white" },
    ] });
  const assets = [{ asset_id: "black" }, { asset_id: "white" }];
  const input = buildImageGenerationInput(form, "帽子", assets);
  assert.equal(input.variants[0].reference_asset_id, "black");
  assert.equal(input.variants[1].client_variant_id, "w");
  assert.equal(input.params["材质"], "纯棉");
  assert.deepEqual(input.claim_constraints.forbidden_claims, ["防水"]);
  assert.equal("brand_design_card_md" in input, false);
  assert.deepEqual(buildImageGenerationInput(imageGenerationForm(input), "帽子", assets), input);
  form.variants[1].reference_asset_id = "";
  assert.throws(() => buildImageGenerationInput(form, "帽子", assets), /同规格/);
});

test("删除素材后拒绝提交失效引用，关闭生成时保留人工图片流程", () => {
  const form = imageGenerationForm();
  assert.equal(buildImageGenerationInput(form, "", []), null);
  Object.assign(form, { enabled: true, product_asset_ids: ["missing"], front_asset_id: "missing",
    variants: [{ client_variant_id: "v", color_name: "黑色", is_main: true }] });
  assert.throws(() => buildImageGenerationInput(form, "帽子", []), /已删除/);
});
