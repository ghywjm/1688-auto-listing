"""验证单任务 YAML 输入的解析、转换和敏感字段拒绝规则。"""

from pathlib import Path

import pytest

from auto_listing.domain.errors import YamlRunnerError
from auto_listing.domain.job_input import load_job_input


def _write_yaml(tmp_path: Path, text: str) -> Path:
    """写入一个 UTF-8 测试 YAML 并返回路径。"""
    path = tmp_path / "job.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_load_job_input_accepts_minimal_mock_coze_yaml(tmp_path: Path) -> None:
    """启用 Mock Coze 时把扁平 YAML 字段转换为正式工作流输入。"""
    path = _write_yaml(
        tmp_path,
        """
job_id: TEST-001
category:
  keyword: 保温杯
coze:
  enabled: true
  category: 保温杯
  Product_Name: 测试商品
  filename: mock-001
  moban: D:/images/template.jpg
bailian:
  enabled: false
""",
    )

    value = load_job_input(path)

    assert value.job_id == "TEST-001"
    assert value.category.keyword == "保温杯"
    assert value.coze.to_workflow_input().product_name == "测试商品"
    assert value.bailian.to_workflow_input() is None


def test_disabled_ai_sections_may_omit_operational_fields(tmp_path: Path) -> None:
    """两个 AI 分支均禁用时无需填写平台业务入参。"""
    path = _write_yaml(
        tmp_path,
        """
job_id: TEST-002
category:
  keyword: 水杯
coze:
  enabled: false
bailian:
  enabled: false
""",
    )

    value = load_job_input(path)

    assert value.coze.to_workflow_input() is None
    assert value.bailian.to_workflow_input() is None


def test_load_job_input_accepts_directory_mode_and_resolves_relative_path(
    tmp_path: Path,
) -> None:
    """目录模式相对路径以 YAML 所在目录为基准转换为绝对路径。"""
    path = _write_yaml(
        tmp_path,
        """
job_id: TEST-DIR
category:
  keyword: 遮阳帽
coze:
  enabled: true
  input_directory: ./TEST-DIR-images
  category: 遮阳帽
  Product_Name: 测试遮阳帽
  filename: hat-001
bailian:
  enabled: false
""",
    )

    value = load_job_input(path)

    assert value.coze.input_directory == (tmp_path / "TEST-DIR-images").resolve()
    with pytest.raises(YamlRunnerError, match="尚未发现"):
        value.coze.to_workflow_input()


def test_load_job_input_resolves_bailian_input_directory(tmp_path: Path) -> None:
    """百炼目录模式相对路径同样以 YAML 所在目录为基准。"""
    path = _write_yaml(
        tmp_path,
        """
job_id: TEST-BAILIAN-DIR
category:
  keyword: 遮阳帽
coze:
  enabled: false
bailian:
  enabled: true
  input_directory: ./TEST-BAILIAN-images
  product_info: 遮阳帽
""",
    )

    value = load_job_input(path)

    assert value.bailian.input_directory == (
        tmp_path / "TEST-BAILIAN-images"
    ).resolve()


def test_bailian_directory_mode_rejects_manual_image_urls(tmp_path: Path) -> None:
    """目录图片与手工百炼 URL 同时填写时拒绝隐式覆盖。"""
    path = _write_yaml(
        tmp_path,
        """
job_id: TEST-BAILIAN-CONFLICT
category:
  keyword: 遮阳帽
coze:
  enabled: false
bailian:
  enabled: true
  input_directory: ./images
  image_url: [https://example.com/main.jpg]
  product_info: 遮阳帽
""",
    )

    with pytest.raises(YamlRunnerError, match="input_directory 不能同时与 image_url"):
        load_job_input(path)


@pytest.mark.parametrize(
    "manual_field",
    [
        "main_image: [D:/images/main.jpg]",
        "detail_image: [D:/images/detail.jpg]",
        "comimage: [D:/images/common.jpg]",
        "sku_info: [D:/images/sku.jpg]",
        "moban: D:/images/template.jpg",
    ],
)
def test_directory_mode_rejects_manual_image_fields(
    tmp_path: Path,
    manual_field: str,
) -> None:
    """自动目录与任一手工图片字段同时出现时拒绝隐式覆盖。"""
    path = _write_yaml(
        tmp_path,
        f"""
job_id: TEST-CONFLICT
category:
  keyword: 遮阳帽
coze:
  enabled: true
  input_directory: ./images
  category: 遮阳帽
  Product_Name: 测试遮阳帽
  filename: hat-001
  {manual_field}
bailian:
  enabled: false
""",
    )

    with pytest.raises(YamlRunnerError, match="不能同时"):
        load_job_input(path)


def test_directory_mode_builds_workflow_input_from_discovered_images(
    tmp_path: Path,
) -> None:
    """目录发现结果与非图片字段合并为既有工作流输入模型。"""
    path = _write_yaml(
        tmp_path,
        """
job_id: TEST-DISCOVERED
category:
  keyword: 遮阳帽
coze:
  enabled: true
  input_directory: ./images
  category: 遮阳帽
  parameters: 彩虹渐变
  Product_Name: 测试遮阳帽
  filename: hat-001
bailian:
  enabled: false
""",
    )
    value = load_job_input(path)

    result = value.coze.to_workflow_input(
        {
            "main_image": ["main.jpg"],
            "detail_image": ["detail.jpg"],
            "comimage": ["common.jpg"],
            "sku_info": [],
            "moban": "template.jpg",
        }
    )

    assert result is not None
    assert result.main_image == ["main.jpg"]
    assert result.detail_image == ["detail.jpg"]
    assert result.comimage == ["common.jpg"]
    assert result.moban == "template.jpg"
    assert result.parameters == "彩虹渐变"


def test_enabled_coze_requires_product_name_and_template(tmp_path: Path) -> None:
    """启用 Coze 但缺少正式必填字段时在发起外部请求前失败。"""
    path = _write_yaml(
        tmp_path,
        """
job_id: TEST-003
category:
  keyword: 水杯
coze:
  enabled: true
  category: 水杯
  filename: mock-003
bailian:
  enabled: false
""",
    )

    with pytest.raises(YamlRunnerError, match="任务 YAML"):
        load_job_input(path)


def test_yaml_rejects_credential_fields(tmp_path: Path) -> None:
    """任务 YAML 不接受 Token 等未声明字段，凭证必须留在 .env。"""
    path = _write_yaml(
        tmp_path,
        """
job_id: TEST-004
category:
  keyword: 水杯
coze:
  enabled: false
  access_token: secret-value
bailian:
  enabled: false
""",
    )

    with pytest.raises(YamlRunnerError, match="任务 YAML"):
        load_job_input(path)


def test_load_job_input_wraps_missing_file_error(tmp_path: Path) -> None:
    """输入文件不存在时返回 CLI 可统一处理的领域异常。"""
    with pytest.raises(YamlRunnerError, match="读取任务 YAML 失败"):
        load_job_input(tmp_path / "missing.yaml")
