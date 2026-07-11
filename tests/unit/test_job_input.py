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
