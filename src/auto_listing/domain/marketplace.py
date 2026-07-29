"""定义 1688 类目选择和发布 Schema 使用的标准领域模型。"""

from pydantic import BaseModel, ConfigDict, Field, JsonValue


class CategoryCandidate(BaseModel):
    """表示关键词搜索返回的标准化叶子类目候选。"""

    model_config = ConfigDict(populate_by_name=True)

    category_id: int = Field(validation_alias="categoryID")
    name: str
    is_leaf: bool = Field(validation_alias="isLeaf")


class CategoryInfo(CategoryCandidate):
    """表示 category.get 返回并用于决定发布场景的完整类目信息。"""

    category_type: int = Field(validation_alias="categoryType")


class CategorySelection(BaseModel):
    """记录工作流选择并通过 category.get 验证后的类目。"""

    category_id: int
    name: str
    scene: str


class SchemaOption(BaseModel):
    """表示 1688 属性允许选择的一个值和展示文本。"""

    value: JsonValue
    text: str


class SchemaProperty(BaseModel):
    """表示普通属性或销售属性的标准化填写规则。"""

    name: str
    property_id: int
    label: str
    ui_type: str
    field_type: str
    prop_type: str
    required: bool = False
    customizable: bool = False
    max_items: int | None = None
    max_length: int | None = None
    support_img: bool = False
    options: list[SchemaOption] = Field(default_factory=list)
    rules: dict[str, JsonValue] = Field(default_factory=dict)


class SchemaComponent(BaseModel):
    """表示 hierarchy 中激活的一个顶层发布组件。"""

    component_id: str
    component_type: str
    ui_type: str
    label: str
    required: bool = False
    visible: bool = True
    readonly: bool = False
    max_items: int | None = None
    max_length: int | None = None
    precision: int | None = None
    rules: dict[str, JsonValue] = Field(default_factory=dict)


class NormalizedSchema(BaseModel):
    """保存与接口展示和校验器解耦的标准化 1688 发布规则。"""

    category_id: int
    scene: str
    context_path: str
    active_component_ids: list[str]
    components: list[SchemaComponent]
    item_properties: list[SchemaProperty]
    sale_properties: list[SchemaProperty]
    schema_hash: str


class SchemaMergeResult(BaseModel):
    """记录 getSubSchema 合并结果以及是否必须重新获取完整规则。"""

    merged_schema: dict[str, object]
    requires_full_reload: bool = False
