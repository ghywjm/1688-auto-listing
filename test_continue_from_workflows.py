#!/usr/bin/env python3
"""从已完成的三大工作流继续测试后续流程到发布。

使用方法：
    python test_continue_from_workflows.py TEST-20260812-091728
"""

import os
import sys

import httpx

API_BASE = "http://localhost:4060/api/v2"
API_KEY = os.environ.get("AUTO_LISTING_API_KEY", "").strip()


def api_request(method: str, path: str, **kwargs):
    """发送 API 请求。"""
    headers = kwargs.pop("headers", {})
    headers["X-API-Key"] = API_KEY

    url = f"{API_BASE}{path}"
    response = httpx.request(method, url, headers=headers, timeout=30.0, **kwargs)

    try:
        response.raise_for_status()
        return response.json()
    except httpx.HTTPStatusError as e:
        print(f"\n❌ API 错误 [{e.response.status_code}]: {e.response.text}")
        raise


def main():
    if not API_KEY:
        print("请先设置 AUTO_LISTING_API_KEY")
        sys.exit(2)
    if len(sys.argv) < 2:
        print("用法: python test_continue_from_workflows.py <TASK_ID>")
        print("示例: python test_continue_from_workflows.py TEST-20260812-091728")
        sys.exit(1)

    task_id = sys.argv[1]
    print(f"📋 任务ID: {task_id}")

    # 1. 检查任务状态
    print("\n1️⃣ 检查任务状态...")
    task = api_request("GET", f"/tasks/{task_id}")
    print(f"   状态: {task['state']}")

    # 2. 组装草稿（汇合标题、图片、属性）
    print("\n2️⃣ 组装草稿...")
    draft = api_request("POST", f"/tasks/{task_id}/assemble-draft", json={
        "operations_profile_id": None  # 使用默认运营配置
    })
    print(f"   草稿版本: {draft.get('revision', 'N/A')}")
    print(f"   类目: {draft.get('category_name', 'N/A')}")

    # 3. 准备发布参数（生成最终 payload）
    print("\n3️⃣ 准备发布参数...")
    payload = api_request("POST", f"/tasks/{task_id}/prepare-payload")
    print(f"   Offer ID: {payload.get('offerId', 'N/A')}")
    print(f"   类目 ID: {payload.get('categoryID', 'N/A')}")

    # 4. 获取校验结果
    print("\n4️⃣ 获取校验结果...")
    validation = api_request("GET", f"/tasks/{task_id}/validation")
    if validation:
        print(f"   ⚠️  发现 {len(validation)} 个校验问题:")
        for issue in validation[:5]:  # 只显示前5个
            print(f"      - [{issue['severity']}] {issue['message']}")
    else:
        print("   ✅ 校验通过，无问题")

    # 5. 发布
    print("\n5️⃣ 执行发布...")
    print("   确认词: PUBLISH")

    try:
        result = api_request("POST", f"/tasks/{task_id}/publish", json={
            "confirmation": "PUBLISH"
        })

        print("\n✅ 发布成功!")
        print(f"   Product ID: {result.get('product_id', 'N/A')}")
        print(f"   状态: {result.get('status', 'N/A')}")

        if "url" in result:
            print(f"   商品链接: {result['url']}")

    except httpx.HTTPStatusError as e:
        if e.response.status_code == 409:
            print(f"\n⚠️  发布前置条件不满足: {e.response.text}")
        elif e.response.status_code == 422:
            print(f"\n❌ 校验失败，无法发布: {e.response.text}")
        else:
            raise

    print("\n" + "="*60)
    print("✨ 测试完成")


if __name__ == "__main__":
    main()
