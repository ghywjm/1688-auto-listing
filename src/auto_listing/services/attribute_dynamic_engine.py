"""属性填写后的动态 Schema 固定点：表单、业务模块和实际探测共同收敛。"""

from copy import deepcopy
import hashlib
import json

from auto_listing.services.attribute_form_resolver import AttributeFormResolver, writable
from auto_listing.services.schema_service import (
    category_property_visibility,
    parse_schema,
    merge_sub_schema,
)


def signature(value):
    return hashlib.sha256(
        json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
        ).encode()
    ).hexdigest()


def unresolved_fields(raw, form, output):
    schema = parse_schema(raw, category_id=form["category_id"], scene=form["scene"])
    visible = category_property_visibility(
        schema, {name: value.get("text") for name, value in form["cat_prop"].items()}
    )
    missing = []
    for props, scope, value_key in [
        (schema.item_properties, "cat_prop", "value"),
        (schema.sale_properties, "sale_prop", "values"),
    ]:
        for prop in props:
            if scope == "cat_prop" and not visible[prop.name]:
                continue
            if (
                prop.required
                and writable(prop.rules)
                and form[scope][prop.name].get(value_key) in (None, "", [])
            ):
                missing.append(prop.name)
    # 标题、图片、运费和数量阶梯由现有最终融合流程补齐。
    deferred = {
        "title",
        "primaryPicture",
        "mainImages",
        "images",
        "image",
        "description",
        "detail",
        "freight",
        "cbuSendAddress",
        "priceRange",
        "skuTable",
        "saleProp",
        "catProp",
    }
    for component in schema.components:
        cid = component.component_id
        if (
            component.required
            and writable(component.rules)
            and cid not in deferred
            and cid not in output.component_values
        ):
            missing.append(cid)
    return sorted(set(missing))


class AttributeDynamicEngine:
    def __init__(self, category_service, *, resolver=None, max_iterations=5):
        if max_iterations < 1:
            raise ValueError("Schema 迭代预算必须大于零")
        self.category_service = category_service
        self.resolver = resolver or AttributeFormResolver()
        self.max_iterations = max_iterations

    def resolve(
        self,
        raw,
        category_id,
        scene,
        category_name,
        facts,
        candidates,
        *,
        all_candidates=None,
        customization=None,
        initial_form=None,
        on_round=None,
    ):
        current = deepcopy(raw)
        rounds, completed = [], {}
        form = (
            deepcopy(initial_form)
            if initial_form is not None
            else self.resolver.resolve(
                current, category_id, scene, facts, candidates, all_candidates=all_candidates
            )
        )
        output = self.resolver.assemble_output(form, current, facts, category_name, customization)
        converged = False
        for iteration in range(1, self.max_iterations + 1):
            body = self.resolver.request_body(form, current, output)
            submitted = {
                name: signature(value) for name, value in body["data"].get("catProp", {}).items()
            }
            pending = {k: v for k, v in submitted.items() if completed.get(k) != v}
            before_schema, before_form = signature(current), signature(body)
            incremental = self.category_service.get_sub_schema(category_id, scene, body)
            merged = merge_sub_schema(current, incremental)
            if merged.requires_full_reload:
                current = self.category_service.gateway.get_schema(category_id, scene)
            else:
                current = merged.merged_schema
            # 成功调用即完成实际提交的探测，不依赖 fields.value 回显。
            completed.update(submitted)
            form = self.resolver.resolve(
                current, category_id, scene, facts, candidates, all_candidates=all_candidates
            )
            output = self.resolver.assemble_output(
                form, current, facts, category_name, customization
            )
            next_body = self.resolver.request_body(form, current, output)
            next_probes = {n: signature(v) for n, v in next_body["data"].get("catProp", {}).items()}
            pending_after = {k: v for k, v in next_probes.items() if completed.get(k) != v}
            missing = unresolved_fields(current, form, output)
            converged = (
                not merged.requires_full_reload
                and before_schema == signature(current)
                and before_form == signature(next_body)
                and not pending_after
                and not missing
            )
            rounds.append(
                {
                    "iteration": iteration,
                    "reload": merged.requires_full_reload,
                    "request": body,
                    "response": incremental,
                    "schema_hash": output.workflow_schema_fingerprint,
                    "pending_probes": pending,
                    "submitted_probes": submitted,
                    "completed_probes": dict(completed),
                    "pending_after": pending_after,
                    "form_stable": before_form == signature(next_body),
                    "schema_structure_stable": before_schema == signature(current),
                    "unresolved_fields": missing,
                    "is_converged": converged,
                }
            )
            if on_round:
                on_round(rounds[-1])
            if converged:
                break
            # 固定点仍缺属性时无须重复相同网络调用；交给明确缺失字段报告。
            if (
                not merged.requires_full_reload
                and before_schema == signature(current)
                and before_form == signature(next_body)
                and not pending_after
                and missing
            ):
                break
        return {
            "is_converged": converged,
            "raw_schema": current,
            "attributes_form": form,
            "output": output.model_dump(mode="json", by_alias=True),
            "rounds": rounds,
            "unresolved_fields": rounds[-1]["unresolved_fields"],
            "schema_hash": output.workflow_schema_fingerprint,
        }
