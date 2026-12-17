"""读取标题、属性与会话助手的模型配置。"""

import json
import os
from dataclasses import dataclass, field
from functools import lru_cache


@dataclass(frozen=True)
class ModelProviderConfig:
    """OpenAI 兼容模型服务的连接配置。"""

    base_url: str
    api_key: str = field(repr=False)
    model: str = ""
    use_responses_api: bool | None = None
    default_headers: dict[str, str] = field(default_factory=dict)

    @property
    def enabled(self) -> bool:
        """地址和密钥齐备时启用该服务。"""
        return bool(self.base_url and self.api_key)


@lru_cache(maxsize=1)
def get_model_config() -> dict[str, dict[str, str | float]]:
    """为标题和属性使用同一个模型名称，并读取各节点的温度。"""
    listing_model = os.getenv("LISTING_MODEL", "gpt-6.1-sol")
    return {
        "keyword_parser": {
            "model": listing_model,
            "temperature": float(os.getenv("KEYWORD_PARSER_TEMPERATURE", "0.3")),
        },
        "keyword_planner": {
            "model": listing_model,
            "temperature": float(os.getenv("KEYWORD_PLANNER_TEMPERATURE", "0.3")),
        },
        "title_generator": {
            "model": listing_model,
            "temperature": float(os.getenv("TITLE_GENERATOR_TEMPERATURE", "0.7")),
        },
        "title_semantic_reviewer": {
            "model": listing_model,
            "temperature": float(os.getenv("TITLE_SEMANTIC_REVIEWER_TEMPERATURE", "0.3")),
        },
        "title_slot_repair": {
            "model": listing_model,
            "temperature": float(os.getenv("TITLE_SLOT_REPAIR_TEMPERATURE", "0.5")),
        },
        "image_keyword_filter": {
            "model": listing_model,
            "temperature": float(os.getenv("IMAGE_KEYWORD_FILTER_TEMPERATURE", "0.3")),
        },
        "attribute_relevance": {
            "model": listing_model,
            "temperature": 0.0,
        },
        "assistant": {
            "model": os.getenv("ASSISTANT_MODEL", "qwen3.6-plus"),
            "temperature": float(os.getenv("ASSISTANT_TEMPERATURE", "0.2")),
        },
    }


def get_service_model(service_name: str) -> str:
    """获取指定服务的模型名称。

    Args:
        service_name: 服务名称

    Returns:
        模型名称
    """
    config = get_model_config()
    return str(config.get(service_name, {}).get("model", "gpt-4"))


def get_service_temperature(service_name: str) -> float:
    """获取指定服务的温度参数。

    Args:
        service_name: 服务名称

    Returns:
        温度参数
    """
    config = get_model_config()
    return float(config.get(service_name, {}).get("temperature", 0.3))


def get_listing_model_provider(*, fallback: int = 0) -> ModelProviderConfig:
    """按优先级读取标题和属性的主通道、第一备用或第二备用。"""
    prefix = ("LISTING_MODEL", "LISTING_MODEL_FALLBACK", "LISTING_MODEL_FALLBACK_2")[fallback]
    return ModelProviderConfig(
        base_url=os.getenv(f"{prefix}_BASE_URL", "").strip().rstrip("/"),
        api_key=os.getenv(f"{prefix}_API_KEY", "").strip(),
        model=os.getenv(f"{prefix}_MODEL", "").strip() if fallback else "",
        use_responses_api=os.getenv(f"{prefix}_PROTOCOL", "chat_completions") == "responses",
        default_headers=json.loads(os.getenv(f"{prefix}_HEADERS", "{}")),
    )


def get_model_fallback_config() -> ModelProviderConfig:
    """读取会话助手的备用通道，模型名留空时沿用助手主模型。"""
    return ModelProviderConfig(
        base_url=os.getenv(
            "MODEL_FALLBACK_BASE_URL",
            "https://gpt.wlc-fyj.asia/v1",
        )
        .strip()
        .rstrip("/"),
        api_key=os.getenv("MODEL_FALLBACK_API_KEY", "").strip(),
        model=os.getenv("MODEL_FALLBACK_MODEL", "").strip(),
    )
