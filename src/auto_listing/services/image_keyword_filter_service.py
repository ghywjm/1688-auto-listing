"""多模态图片关键词相关性审核服务。

在候选关键词池生成后，通过商品图片过滤掉明显不相关的候选词。
不是提取关键词，而是审核已有候选词的视觉相关性。
"""

from __future__ import annotations

from langchain_core.messages import HumanMessage
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from auto_listing.services.model_fallback_service import (
    build_fallback_model_call,
    model_request_timeout_seconds,
)
from auto_listing.services.retry_service import (
    ModelOutputError,
    ModelRetryConfig,
    invoke_model_with_fallback,
)


class VisualProductAnchor(BaseModel):
    """视觉商品主体信息。"""

    primary_product: str = Field(description="主要商品名称")
    visual_category: str = Field(description="视觉类目")
    visible_gender_hint: str = Field(default="unknown", description="可见性别倾向")
    visible_age_hint: str = Field(default="unknown", description="可见年龄倾向")
    visible_structure_features: list[str] = Field(
        default_factory=list, description="可见结构特征"
    )
    visible_attributes: list[str] = Field(
        default_factory=list, description="可见属性"
    )
    supported_scene_hints: list[str] = Field(
        default_factory=list, description="支持的场景提示"
    )
    not_supported_features: list[str] = Field(
        default_factory=list, description="不支持的功能"
    )


class TermDecision(BaseModel):
    """单个关键词的审核决策。"""

    term_id: str = Field(description="关键词 ID")
    keyword: str = Field(description="关键词文本")
    decision: str = Field(description="决策：keep/remove/uncertain")
    reason: str = Field(description="原因（不超过20个中文字符）")
    confidence: str = Field(description="置信度：high/medium/low")


class FilterSummary(BaseModel):
    """过滤摘要统计。"""

    total_terms_checked: int = Field(description="检查的总词数")
    remove_count: int = Field(description="删除数量")
    keep_count: int = Field(description="保留数量")
    uncertain_count: int = Field(description="不确定数量")


class ImageKeywordFilterResult(BaseModel):
    """图片关键词过滤结果。"""

    success: bool = Field(default=True)
    visual_product_anchor: VisualProductAnchor
    remove_keywords: list[str] = Field(
        default_factory=list, description="需要删除的关键词"
    )
    remove_term_ids: list[str] = Field(
        default_factory=list, description="需要删除的 term_id（唯一删除依据）"
    )
    keep_keywords: list[str] = Field(
        default_factory=list, description="明确保留的关键词"
    )
    uncertain_keywords: list[str] = Field(
        default_factory=list, description="无法确认但保留的关键词"
    )
    term_decisions: list[TermDecision] = Field(description="每个词的详细决策")
    filter_summary: FilterSummary


class ImageKeywordFilterService:
    """多模态图片关键词相关性审核服务。

    职责：根据商品图片审核候选关键词池，过滤掉明显不相关的词。
    不是提取关键词，而是过滤已有候选词。
    """

    def __init__(
        self,
        model_name: str | None = None,
        temperature: float | None = None,
        retry_config: ModelRetryConfig | None = None,
    ):
        """初始化服务。

        Args:
            model_name: 使用的模型名称（必须支持 vision）
            temperature: 温度参数
            retry_config: 统一模型重试策略
        """
        from auto_listing.config.model_config import (
            get_service_model,
            get_service_temperature,
        )

        self.model_name = model_name or get_service_model("image_keyword_filter")
        self.temperature = temperature if temperature is not None else get_service_temperature("image_keyword_filter")
        self.retry_config = retry_config or ModelRetryConfig.from_env()

    def filter_candidate_terms(
        self,
        image_url: str,
        product_info: str,
        candidate_terms: list[dict],
    ) -> ImageKeywordFilterResult:
        """根据图片审核候选关键词相关性。

        Args:
            image_url: 商品图片 URL
            product_info: 商品信息
            candidate_terms: 候选关键词列表（带 term_id）

        Returns:
            ImageKeywordFilterResult: 过滤结果
        """
        # 创建支持 Vision 的 LLM
        llm = ChatOpenAI(
            model=self.model_name,
            temperature=self.temperature,
            timeout=model_request_timeout_seconds(),
            max_retries=0,
        )

        # 构建多模态消息
        messages = [
            HumanMessage(
                content=[
                    {
                        "type": "text",
                        "text": self._get_prompt(product_info, candidate_terms),
                    },
                    {
                        "type": "image_url",
                        "image_url": {"url": image_url},
                    },
                ]
            )
        ]

        structured_models = {}

        def invoke_model(model) -> ImageKeywordFilterResult:
            """调用一次模型并校验业务对象，失败交给公共重试器。"""
            structured_llm = structured_models.get(id(model))
            if structured_llm is None:
                structured_llm = model.with_structured_output(
                    ImageKeywordFilterResult,
                    include_raw=True,
                )
                structured_models[id(model)] = structured_llm
            response = structured_llm.invoke(messages)
            parsed = response.get("parsed") if isinstance(response, dict) else None
            if parsed is not None:
                return ImageKeywordFilterResult.model_validate(parsed)

            raw = response.get("raw") if isinstance(response, dict) else None
            raw_content = getattr(raw, "content", None)
            parsing_error = (
                response.get("parsing_error") if isinstance(response, dict) else None
            )
            raise ModelOutputError(
                "parsing_error="
                f"{parsing_error!s}; raw_content_type={type(raw_content).__name__}; "
                f"raw_content={raw_content!r}"[:1000]
            )

        fallback_call = build_fallback_model_call(
            model_factory=ChatOpenAI,
            primary_model_name=self.model_name,
            temperature=self.temperature,
            invoke_model=invoke_model,
        )
        return invoke_model_with_fallback(
            lambda: invoke_model(llm),
            fallback_call,
            self.retry_config,
            operation="image_keyword_filter",
        )

    def _get_prompt(self, product_info: str, candidate_terms: list[dict]) -> str:
        """构建审核 Prompt。"""
        import json

        candidate_terms_json = json.dumps(candidate_terms, ensure_ascii=False, indent=2)

        return f"""你是一名电商商品图与候选关键词相关性审核专家。
你的唯一任务是：根据商品图片、商品信息和 candidate_terms，判断哪些候选关键词与当前图片商品明显不相关，并输出需要移除的关键词与 term_id。

你必须严格遵守以下规则：
1. 只判断"商品图片与候选关键词的视觉/商品主体相关性"。
2. 不判断 SEO 权重。
3. 不重新打分。
4. 不重新分配关键词类别。
5. 不修改任何关键词文本。
6. 不修改任何 term_id、sources、source_detail、metrics、rank、score、raw_records、word_type、usage_type、relevance_score 等元数据。
7. 不新增关键词。
8. 不改写关键词。
9. 不输出标题。
10. 不输出分析过程。
11. 不输出 Markdown。
12. 不输出代码块。
13. 不输出 reasoningContent、思考过程、推理过程、解释性长文。
14. 只能输出一个可被 JSON.parse 直接解析的 JSON 对象。

判断原则：
1. 如果关键词明显指向另一个商品主体、另一种商品结构、另一种材质形态、另一种用途类型，必须标记为 remove。
2. 如果关键词与图片中的商品主体完全一致，或属于图片中可直接观察到的外观、形状、结构、颜色、纹理、基础品类名称、明确同义名称，可以标记为 keep。
3. 如果关键词涉及图片无法直接证明的信息，应标记为 uncertain，不能直接 keep。
4. 以下类型默认属于图片无法直接证明的信息，除非商品信息中有明确支持，否则必须标记为 uncertain：
   * 规格尺寸类
   * 材质类
   * 产地来源类
   * 适用机型类
   * 适用对象类
   * 功能效果类
   * 营销描述类
   * 使用效果类
   * 性能增强类
   * 需要实际使用后才能验证的功能类
5. 如果关键词只是在功能上可能相关，但图片无法确认该商品是否具备该功能，应标记为 uncertain。
6. 如果关键词只是在使用场景上可能相关，但图片无法确认具体适用场景或适用设备，应标记为 uncertain。
7. 如果关键词只是在材质上看起来相似，但无法从图片确定具体材质，应标记为 uncertain。
8. 如果关键词是营销词、夸张词、泛化卖点词，不改变商品主体，但图片无法证明，应标记为 uncertain。
9. uncertain 不能删除。
10. keep 和 uncertain 都只是保留记录，不作为后续权重依据。
11. remove_term_ids 是后续脚本唯一允许执行删除的依据。

【组合关键词内部属性冲突规则】
1. 对每个组合关键词，必须分别检查：
   - 商品主体
   - 材质
   - 颜色
   - 尺寸规格
   - 结构形态
   - 功能效果
   - 场景及适用对象
2. 不能因为组合词中的商品主体与图片一致，就忽略其中其他成分的明确冲突。
3. 如果组合词中任意一个不可拆除的事实属性与商品图片或已确认商品信息明确冲突，则整个 term_id 必须判定为 remove。
4. 示例：
   商品主体是地漏贴，但商品明确不是不锈钢：
   "地漏过滤网不锈钢"必须 remove，
   不能因为"地漏过滤网"相关就 keep。
5. "图片无法确认"与"已确认冲突"必须严格区分：
   - 无法确认 → uncertain
   - 明确冲突 → remove

keep 判定边界：
只有满足以下任一条件时，才允许标记为 keep：
1. 关键词是当前图片商品的基础主体名称。
2. 关键词是当前图片商品的明确同义名称。
3. 关键词描述的是图片中可直接看见的形状、结构、颜色、纹理、外观特征。
4. 关键词描述的是商品信息中已经明确给出的基础用途或基础功能。
5. 关键词不依赖推测、不依赖使用效果、不依赖材质判断、不依赖适用设备判断。
不满足以上条件，但又不能确定明显不相关的，一律标记为 uncertain。

reason 字段要求：
1. 每个 reason 不超过 20 个中文字符。
2. 只说明判断依据。
3. 不写长段解释。
4. 不输出推理过程。

【商品图片】
请结合传入图片识别当前商品主体、结构特征、明显人群倾向、明显场景倾向。

【商品信息】
{product_info}

【候选关键词列表】
{candidate_terms_json}

你的任务是：
1. 先根据图片提取 visual_product_anchor；
2. 再逐条审核 candidate_terms；
3. 对每个 candidate_term 输出 keep / uncertain / remove；
4. 只删除明显与当前图片商品不符的词；
5. 对图片无法确认但类目合理相关的词，保留或标记 uncertain；
6. 不要因为图片没有展示某个功能、材质、规格、场景、用途或弱结构，就直接删除对应关键词；
7. 最终只输出合法 JSON，不输出任何解释文字。"""
