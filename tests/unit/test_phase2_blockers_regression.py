"""说明 test_phase2_blockers_regression 模块的用途。"""


from auto_listing.agent.title_capability_graph import (
    collect_image_search_node,
    load_title_writing_rules_node,
    standardize_candidate_terms_node,
)
from auto_listing.services.title_generator_service import TitleGeneratorService, TitleSemanticReviewer


def test_collect_node_passes_local_path_to_image_search(monkeypatch, tmp_path):
    """验证 test_collect_node_passes_local_path_to_image_search 对应的业务约束。"""
    calls = {}
    class Adapter:
        """说明 Adapter 的职责。"""
        def __init__(self, **kwargs):
            """允许节点传入环境配置后的连接参数。"""
            return None
        def __enter__(self):
            """管理当前对象的上下文生命周期。"""
            return self
        def __exit__(self, *args):
            """管理当前对象的上下文生命周期。"""
            return None
        def collect_raw(self, **kwargs):
            """执行 collect_raw 对应的处理逻辑。"""
            calls.update(kwargs)
            return {"items": [{"title": "面罩针织帽冬季保暖"}]}
    monkeypatch.setattr(
        "auto_listing.agent.title_capability_graph.ImageSearchCollectorHttpAdapter",
        Adapter,
    )
    result = collect_image_search_node(
        {"product_name": "面罩针织帽", "image_urls": [str(tmp_path / "1.jpg")]}
    )
    assert result["error"] is None
    assert calls["local_image_path"] == str(tmp_path/"1.jpg")
    assert calls["image_url"] is None


def test_collect_node_uses_configured_image_search_service(monkeypatch, tmp_path):
    """标题图搜不得在云容器中固定访问自身 localhost。"""
    captured = {}

    class Secret:
        """提供与 Pydantic SecretStr 相同的最小读取接口。"""

        def get_secret_value(self):
            """返回测试使用的服务密钥。"""
            return "image-secret"

    class Config:
        """提供标题图搜节点使用的外部服务配置。"""

        image_search_base_url = "http://100.64.0.10:3000"
        image_search_api_token = Secret()

    class Adapter:
        """记录节点传给 HTTP Adapter 的连接参数。"""

        def __init__(self, *, base_url, api_token):
            """记录节点实际使用的地址和密钥。"""
            captured.update(base_url=base_url, api_token=api_token)

        def __enter__(self):
            """返回可在上下文中使用的测试 Adapter。"""
            return self

        def __exit__(self, *args):
            """结束测试上下文且不吞掉异常。"""
            return None

        def collect_raw(self, **kwargs):
            """返回满足节点校验的最小同行结果。"""
            return {"items": [{"title": "面罩针织帽冬季保暖"}]}

    monkeypatch.setattr(
        "auto_listing.agent.title_capability_graph.Settings",
        lambda: Config(),
    )
    monkeypatch.setattr(
        "auto_listing.agent.title_capability_graph.ImageSearchCollectorHttpAdapter",
        Adapter,
    )

    result = collect_image_search_node(
        {"product_name": "面罩针织帽", "image_urls": [str(tmp_path / "1.jpg")]}
    )

    assert result["error"] is None
    assert captured == {
        "base_url": "http://100.64.0.10:3000",
        "api_token": "image-secret",
    }


def test_collect_node_converts_cloud_asset_path_to_download_url(monkeypatch, tmp_path):
    """混合部署时本地图搜服务应收到可下载 URL，不能收到云容器路径。"""
    captured = {}

    class Secret:
        """提供测试密钥。"""

        def get_secret_value(self):
            """返回图搜服务使用的测试密钥。"""
            return "image-secret"

    class Config:
        """启用云端素材公开基址。"""

        image_search_base_url = "http://100.64.0.10:3000"
        image_search_api_token = Secret()
        public_base_url = "https://listing.example.com/"

    class Adapter:
        """记录图搜请求而不访问真实服务。"""

        def __init__(self, **kwargs):
            """接受节点传入的连接参数。"""
            return None

        def __enter__(self):
            """返回可在上下文中使用的测试 Adapter。"""
            return self

        def __exit__(self, *args):
            """结束测试上下文且不吞掉异常。"""
            return None

        def collect_raw(self, **kwargs):
            """记录跨机器图搜请求并返回最小同行结果。"""
            captured.update(kwargs)
            return {"items": [{"title": "面罩针织帽冬季保暖"}]}

    monkeypatch.setattr(
        "auto_listing.agent.title_capability_graph.Settings",
        lambda: Config(),
    )
    monkeypatch.setattr(
        "auto_listing.agent.title_capability_graph.ImageSearchCollectorHttpAdapter",
        Adapter,
    )
    local_path = tmp_path / "SESSION-CLOUD" / ("main_" + "a" * 24 + ".png")

    result = collect_image_search_node(
        {
            "session_id": "SESSION-CLOUD",
            "product_name": "面罩针织帽",
            "image_urls": [str(local_path)],
        }
    )

    assert result["error"] is None
    assert captured["local_image_path"] is None
    assert captured["image_url"] == (
        "https://listing.example.com/api/v2/agent/sessions/SESSION-CLOUD/assets/"
        + "main_"
        + "a" * 24
        + "/content"
    )


def test_standardize_node_uses_current_standardizer_argument_names(monkeypatch):
    """验证 test_standardize_node_uses_current_standardizer_argument_names 对应的业务约束。"""
    captured = {}
    class N:
        """说明 N 的职责。"""
        def standardize(self, **kwargs):
            """执行 standardize 对应的处理逻辑。"""
            captured.update(kwargs)
            return type("Result", (), {"model_dump": lambda self: {"ok": True}})()
    monkeypatch.setattr(
        "auto_listing.agent.title_capability_graph.CandidateTermsStandardizer", N
    )
    pool = type(
        "Pool",
        (),
        {
            "competitor_parse_result": {"keyword_groups": {}},
            "suggest_keywords": ["y"],
            "sycm_keywords": [],
        },
    )()
    result = standardize_candidate_terms_node(
        {"keyword_pool": pool, "product_name": "面罩针织帽", "product_info": "针织帽"}
    )
    assert result["standardized_result"] == {"ok": True}
    assert captured["high_freq_result"] == {"keyword_groups": {}}
    assert captured["dropdown_result"]["suggestions"] == ["y"]


def test_title_generator_and_reviewer_interfaces_match_graph():
    """验证 test_title_generator_and_reviewer_interfaces_match_graph 对应的业务约束。"""
    assert "title_planning_json" in __import__("inspect").signature(TitleGeneratorService.generate_titles).parameters
    assert not hasattr(TitleSemanticReviewer, "review_title")


def test_generation_result_uses_candidate_titles_field():
    """验证 test_generation_result_uses_candidate_titles_field 对应的业务约束。"""
    from auto_listing.services.title_generator_service import TitleGenerationResult
    assert hasattr(TitleGenerationResult, "model_fields")
    assert "candidate_titles" in TitleGenerationResult.model_fields


def test_rule_loading_uses_existing_rule_fields():
    """验证 test_rule_loading_uses_existing_rule_fields 对应的业务约束。"""
    assert load_title_writing_rules_node({})["error"] is None
