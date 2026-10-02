"""模型配置管理。

从环境变量加载模型配置，支持不同节点使用不同模型。
"""

import os
from dataclasses import dataclass
from functools import lru_cache


@dataclass(frozen=True)
class ModelFallbackConfig:
    """OpenAI 兼容备用模型 Provider 配置。"""

    base_url: str
    api_key: str
    model: str

    @property
    def enabled(self) -> bool:
        """只有地址和 Key 都存在时才允许执行外部切换。"""
        return bool(self.base_url and self.api_key)


@lru_cache(maxsize=1)
def get_model_config() -> dict[str, dict[str, str | float]]:
    """获取模型配置。

    从环境变量读取，支持为不同服务配置不同模型。

    Returns:
        配置字典，key 为服务名，value 为 {model, temperature}
    """
    return {
        # 1. 关键词解析（从同行标题提取关键词）
        "keyword_parser": {
            "model": os.getenv("KEYWORD_PARSER_MODEL", "qwen3.6-flash"),
            "temperature": float(os.getenv("KEYWORD_PARSER_TEMPERATURE", "0.3")),
        },

        # 2. 关键词规划（P0/P1/P2/P3 分组）
        "keyword_planner": {
            "model": os.getenv("KEYWORD_PLANNER_MODEL", "deepseek-v3.2"),
            "temperature": float(os.getenv("KEYWORD_PLANNER_TEMPERATURE", "0.3")),
        },

        # 3. 标题生成
        "title_generator": {
            "model": os.getenv("TITLE_GENERATOR_MODEL", "qwen3.6-plus"),
            "temperature": float(os.getenv("TITLE_GENERATOR_TEMPERATURE", "0.7")),
        },

        # 4. 语义质检
        "title_semantic_reviewer": {
            "model": os.getenv("TITLE_SEMANTIC_REVIEWER_MODEL", "qwen3.6-plus-2026-04-02"),
            "temperature": float(os.getenv("TITLE_SEMANTIC_REVIEWER_TEMPERATURE", "0.3")),
        },

        # 5. 槽位修复
        "title_slot_repair": {
            "model": os.getenv("TITLE_SLOT_REPAIR_MODEL", "qwen3.6-plus"),
            "temperature": float(os.getenv("TITLE_SLOT_REPAIR_TEMPERATURE", "0.5")),
        },

        # 6. 多模态图片关键词相关性审核（过滤不相关词）
        "image_keyword_filter": {
            "model": os.getenv("IMAGE_KEYWORD_FILTER_MODEL", "qwen3.6-plus"),
            "temperature": float(os.getenv("IMAGE_KEYWORD_FILTER_TEMPERATURE", "0.3")),
        },

        # 7. Session AI 助手意图解析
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


def get_openai_api_key() -> str:
    """获取 OpenAI API Key。"""
    return os.getenv("OPENAI_API_KEY", "")


def get_openai_base_url() -> str | None:
    """获取 OpenAI Base URL。"""
    return os.getenv("OPENAI_BASE_URL")


def get_model_fallback_config() -> ModelFallbackConfig:
    """读取备用中转站；模型名留空时由调用节点沿用主模型名。"""
    return ModelFallbackConfig(
        base_url=os.getenv(
            "MODEL_FALLBACK_BASE_URL",
            "https://gpt.wlc-fyj.asia/v1",
        ).strip().rstrip("/"),
        api_key=os.getenv("MODEL_FALLBACK_API_KEY", "").strip(),
        model=os.getenv("MODEL_FALLBACK_MODEL", "").strip(),
    )
