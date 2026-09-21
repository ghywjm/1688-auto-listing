"""图搜商品轻清洗；保留标题语义和原始商品证据。"""

import re


def _text(value):
    """执行 _text 对应的处理逻辑。"""
    return re.sub(r'\s+', ' ', str(value or '')).replace('：', ':').strip()


def _items(value):
    """执行 _items 对应的处理逻辑。"""
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        for key in ('items', 'data', 'list', 'api_result', 'content'):
            if key in value:
                found = _items(value[key])
                if found:
                    return found
        keys = sorted((k for k in value if str(k).isdigit()), key=int)
        return [value[k] for k in keys]
    return []


def _sales(item):
    """执行 _sales 对应的处理逻辑。"""
    value = item.get('sales_num', item.get('salesNum'))
    if value is not None:
        try:
            return float(value)
        except (ValueError, TypeError):
            pass
    match = re.search(r'(\d+(?:\.\d+)?)\s*(万)?', _text(item.get('sales', item.get('sales_count'))))
    return float(match[1]) * (10000 if match[2] else 1) if match else 0


def clean_competitor_result(raw, max_results=10):
    """清洗、销量排序、去重、限量；没有有效标题时拒绝进入模型。"""
    items = _items(raw)
    cleaned = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        title = _text(item.get('title') or item.get('raw_text'))
        if not title:
            continue
        text = re.sub(r'^找相似', '', title).strip()
        text = re.sub(r'姣斾笅娓稿悓娆句綆[0-9.]+%?', '', text)
        text = re.split(r'¥\s*\d', text, maxsplit=1)[0]
        text = re.sub(r'商机组货:[^｜|¥]+|品类店铺|下单返拿样费|全网低价|近\d+天低价|首单减\d+元', '', text)
        text = re.sub(r'[｜|]?\s*(?:运费\d+(?:\.\d+)?元起|\d+(?:\.\d+)?万?\+?件|先采后付|回头率\d*%?|7天无理由|入驻\d*年|新人包邮价|新人价|包邮价).*$', '', text)
        text = _text(text).strip('｜|')
        if not text:
            continue
        cleaned.append({**item, 'title': title, 'clean_title': text,
                        'rank': item.get('rank') or index + 1, 'sales_num': _sales(item)})
    cleaned.sort(key=lambda x: x['sales_num'], reverse=True)
    seen_ids, seen_titles, unique = set(), set(), []
    for item in cleaned:
        offer_id, title = item.get('offer_id'), item['clean_title']
        if (offer_id and offer_id in seen_ids) or title in seen_titles:
            continue
        if offer_id:
            seen_ids.add(offer_id)
        seen_titles.add(title)
        unique.append(item)
    unique = unique[:max(1, min(int(max_results), 30))]
    if not unique:
        raise ValueError('图搜清洗后没有有效标题，停止关键词解析')
    titles = [x['clean_title'] for x in unique]
    return {'clean_items': unique, 'clean_titles': titles,
            'clean_titles_text': '\n'.join(f'{i + 1}. {t}' for i, t in enumerate(titles)),
            'competitor_summary': '\n\n'.join(f"{x['clean_title']}\n价格：{x.get('price', '')}\n销量：{x.get('sales', '')}\n店铺：{x.get('shop_name', '')}\n链接：{x.get('url', '')}" for x in unique),
            'valid_item_count': len(unique), 'cleaning_warnings': [],
            'debug_info': {'raw_items_count': len(items), 'clean_items_count': len(unique)}}
