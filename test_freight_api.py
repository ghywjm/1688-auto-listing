#!/usr/bin/env python3
"""测试1688运费模板API返回字段结构"""

import json
import os
import sys
from pathlib import Path

import httpx

# 添加项目路径
sys.path.insert(0, str(Path(__file__).parent / "src"))

from dotenv import load_dotenv
from auto_listing.adapters.alibaba1688_client import Alibaba1688Client

# 加载环境变量
load_dotenv()

with httpx.Client() as http_client:
    client = Alibaba1688Client(
        app_key=os.getenv("ALIBABA_APP_KEY"),
        app_secret=os.getenv("ALIBABA_APP_SECRET"),
        access_token=os.getenv("ALIBABA_ACCESS_TOKEN"),
        http_client=http_client,
    )

    print("=" * 80)
    print("测试1：获取发货地址列表")
    print("=" * 80)
    addresses = []
    try:
        addresses = client.list_send_goods_addresses()
        print(f"✅ 成功获取 {len(addresses)} 个发货地址")
        for i, addr in enumerate(addresses[:3], 1):
            print(f"\n地址 {i}: {json.dumps(addr, ensure_ascii=False, indent=2)}")
    except Exception as e:
        print(f"❌ 失败: {e}")

    print("\n" + "=" * 80)
    print("测试2：不带参数调用运费模板接口")
    print("=" * 80)
    try:
        payload = client._call(
            "alibaba.logistics.freightTemplate.getList",
            {"webSite": "1688"},
            namespace="com.alibaba.logistics",
        )
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    except Exception as e:
        print(f"❌ 失败: {e}")

    print("\n" + "=" * 80)
    print("测试3：list_my_freight_templates 接口")
    print("=" * 80)
    try:
        templates = client.list_my_freight_templates()
        print(f"✅ 成功获取 {len(templates)} 个运费模板")
        for i, tmpl in enumerate(templates, 1):
            print(f"\n模板 {i}: {json.dumps(tmpl, ensure_ascii=False, indent=2)}")
    except Exception as e:
        print(f"❌ 失败: {e}")

    if addresses:
        print("\n" + "=" * 80)
        print("测试4：带地址参数调用运费模板接口")
        print("=" * 80)
        addr_id = addresses[0].get("addressId")
        print(f"addressId={addr_id}")
        try:
            payload = client._call(
                "alibaba.logistics.freightTemplate.getList",
                {"webSite": "1688", "addressId": addr_id},
                namespace="com.alibaba.logistics",
            )
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        except Exception as e:
            print(f"❌ 失败: {e}")
