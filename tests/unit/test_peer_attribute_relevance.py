"""仅验证同行筛选节点的双输入、输出出处与下游原始频次。"""
import json
from types import SimpleNamespace

import pytest

from auto_listing.domain.attribute_facts import (
    NormalizedPeerEvidence, PeerAttributeCandidate, PeerAttributeStat,
)
from auto_listing.services.peer_attribute_relevance import (
    PeerAttributeRelevanceEvaluator, ranked_peer_candidates,
)


class RecordingModel:
    """记录模型请求，并按真实统计值生成可控的离线输出。"""

    def __init__(self, transform=None):
        self.calls = []
        self.transform = transform

    def bind(self, **kwargs):
        assert kwargs == {"response_format": {"type": "json_object"}}
        return self

    def invoke(self, messages):
        self.calls.append(messages)
        text = messages[-1].content[0]["text"]
        data = json.loads(text.split("【同行清洗完整结果】\n", 1)[1].split("\n\n要求：", 1)[0])
        result = {"attribute_candidates": [
            {"attribute_name": attribute["property_name"],
             "candidates": [
                 {"text": item["text"], "match_score": 0.8 - index * 0.1}
                 for index, item in enumerate(attribute["value_statistics"][:5])
             ]}
            for attribute in data["attribute_statistics"]["attributes"]
        ]}
        if self.transform:
            self.transform(result)
        return SimpleNamespace(content=json.dumps(result, ensure_ascii=False))


def evidence():
    """模拟清洗节点输出的来源及两个互不合并的同行属性。"""
    return NormalizedPeerEvidence(
        peer_count=2,
        candidates=[
            PeerAttributeCandidate(property_name="材质", value_text="棉",
                                   occurrence_count=2, source_peer_ids=["A", "B"]),
            PeerAttributeCandidate(property_name="材质", value_text="羊毛",
                                   source_peer_ids=["B"]),
            PeerAttributeCandidate(property_name="颜色", value_text="黑色",
                                   source_peer_ids=["A"]),
        ],
        statistics=[
            PeerAttributeStat(property_name="材质", coverage=1),
            PeerAttributeStat(property_name="颜色", coverage=0.5),
        ],
        products=[
            {"title": "贝雷帽女帽", "attributes": [{"name": "材质", "values": ["棉"]}]},
            {"title": "羊毛贝雷帽", "attributes": [{"name": "材质", "values": ["羊毛"]}]},
        ],
        cleaning_summary={"cleaned_attribute_count": 3},
    )


def test_model_only_receives_cleaned_peers_and_main_image():
    model = RecordingModel()
    original = evidence()
    result = PeerAttributeRelevanceEvaluator(model=model).evaluate(
        "data:image/jpeg;base64,YQ==", original
    )
    assert len(model.calls) == 1
    messages = model.calls[0]
    text = messages[-1].content[0]["text"]
    data = json.loads(text.split("【同行清洗完整结果】\n", 1)[1].split("\n\n要求：", 1)[0])
    assert set(data) == {"peer_count", "attribute_statistics", "products", "cleaning_summary"}
    assert data["products"][0]["title"] == "贝雷帽女帽"
    assert data["attribute_statistics"]["attributes"][0]["value_statistics"][0]["text"] == "棉"
    for forbidden in ("schema_item_properties", "fixed_config", "jushuitan", "product_name", "category"):
        assert forbidden not in text
    assert messages[-1].content[1]["image_url"]["url"] == "data:image/jpeg;base64,YQ=="
    assert [attribute.attribute_name for attribute in result.attribute_candidates] == ["材质", "颜色"]
    selected = ranked_peer_candidates(original, result)
    assert selected[0].occurrence_count == 2
    assert selected[0].source_peer_ids == ["A", "B"]


@pytest.mark.parametrize("mutation,match", [
    (lambda value: value["attribute_candidates"].reverse(), "数量、名称和顺序"),
    (lambda value: value["attribute_candidates"].pop(), "数量、名称和顺序"),
    (lambda value: value["attribute_candidates"][0]["candidates"][0].update(text="黑色"), "跨属性或伪造"),
    (lambda value: value["attribute_candidates"][0].update(candidates=[]), "候选为空"),
    (lambda value: value["attribute_candidates"][0]["candidates"].reverse(), "分数降序"),
    (lambda value: value["attribute_candidates"][0]["candidates"][0].update(match_score=1.1), "less_than_equal"),
])
def test_rejects_missing_attributes_and_unproven_values(mutation, match):
    with pytest.raises(Exception, match=match):
        PeerAttributeRelevanceEvaluator(model=RecordingModel(transform=mutation)).evaluate(
            "data:image/jpeg;base64,YQ==", evidence()
        )
