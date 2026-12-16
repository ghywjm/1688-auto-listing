"""属性工作流的版本化店铺策略；官方值只从实时 Schema 解析。"""
from copy import deepcopy

# 巨妙模板的店铺推荐静态图和资质图，仅用于本店商品详情。
DETAIL_PREFIXES = {
    "jumiao": (
        "https://cbu01.alicdn.com/img/ibank/O1CN01nS7Mf91N3v95wD0UR_!!6000000001515-0-cib.jpg",
        "https://cbu01.alicdn.com/img/ibank/O1CN01T6GGR11feFZJDG6Ac_!!2211401194031-0-cib.jpg",
    )
}

_POLICY = {
    "config_version": "2.4-python-20261216",
    "cat_prop_values": {
        "p-346": {"label": "产地", "value_text": "义乌", "priority": "fixed_first"},
        "p-2176": {"label": "品牌", "value_text": "物岛", "priority": "fixed_first"},
        "p-182282223": {"label": "是否跨境出口专供货源", "value_text": "是", "priority": "fixed_first"},
        "p-246192626": {"label": "是否IP授权", "value_text": "否", "priority": "fixed_first"},
    },
    # 同行详情页与 1688 Schema 使用的展示名不总是一致；只在确定同义的字段上做映射。
    "attribute_aliases": {
        "产品类别": ["产品类别", "产品类型"],
        "面料名称": ["面料名称", "材质"],
        "功能": ["功能", "商品功能", "功能特点"],
        "处理工艺": ["处理工艺", "工艺", "加工工艺", "制作工艺"],
    },
    "sale_prop_values": {"p-450": {"label": "尺码", "value_text": "均码", "priority": "fallback"}},
    "dynamic_field_rules": {"主要销售地区": {"aliases": ["主要销售地区", "销售地区", "主要市场"], "strategy": "select_all_options"}},
    "component_values": {
        "invReduce": {"label": "库存扣减设置", "aliases": ["库存扣减方式", "库存扣减"], "option_text": "支付时扣减"},
        "supplyType": {"label": "供货方式", "aliases": ["供货类型", "供应方式"], "option_text": "现货",
                       "option_texts": ["现货", "定制"]},
        "operateChannel": {"label": "适配渠道", "channel": "cross_border"},
        "officialLogistics": {"label": "件重尺", "measuredImageVerify": True},
        "onlineTrade": {"label": "网上订购", "aliases": ["在线订购", "支持网上订购", "在线交易"], "option_text": "支持"},
        "lightCustom": {"label": "属性定制", "aliases": ["支持定制", "定制"], "option_text": "支持"},
        "mixBatch": {"label": "混批", "aliases": ["支持混批"], "option_text": "支持混批"},
        "upshelfTime": {"label": "上架时间", "aliases": [], "option_text": "定时开售",
                        "schedule_policy": {"start_time": "06:00", "end_time": "07:00", "strategy": "scheduled_sale_time_window",
                                             "platform_contract": "enum_only_value",
                                             "submit_time_fields": False}},
    },
    # 用户本次明确选择脚本的实际值，覆盖旧样本中的 1000。
    "sku_defaults": {"stock": 57897, "stock_mode": "fixed_per_real_sku"},
    "quotation_policy": {"decimal_scale": 4, "require_positive": True, "same_cost": "quantity_pending_backend",
                         "different_cost": "jushuitan_basic_sale_price", "missing_policy": "blocking"},
}


def load_listing_policy():
    return deepcopy(_POLICY)
