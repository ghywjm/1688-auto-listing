"""统一完成 1688 开放平台签名、HTTP 请求和业务响应解析。"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from collections.abc import Callable, Mapping

import httpx

from auto_listing.domain.buyer_protection import PtsTagQueryResult
from auto_listing.domain.errors import AlibabaApiError, AlibabaResponseError
from auto_listing.domain.marketplace import CategoryCandidate, CategoryInfo
from auto_listing.domain.payload import PublishPayload
from auto_listing.domain.video import VideoCenterGetResult
from auto_listing.services.custom_delivery_service import build_custom_delivery_edit_body


def generate_signature(
    url_path: str,
    params: Mapping[str, object],
    app_secret: str,
) -> str:
    """按照 1688 HMAC-SHA1 规则生成十六进制大写签名。"""
    filtered_params = {
        key: str(value)
        for key, value in params.items()
        if key != "_aop_signature" and value is not None
    }
    sign_text = url_path + "".join(
        f"{key}{value}" for key, value in sorted(filtered_params.items())
    )
    return (
        hmac.new(
            app_secret.encode("utf-8"),
            sign_text.encode("utf-8"),
            hashlib.sha1,
        )
        .hexdigest()
        .upper()
    )


def _current_timestamp_ms() -> int:
    """返回当前 Unix 毫秒时间戳供 1688 公共参数使用。"""
    return int(time.time() * 1000)


def _is_success(value: object) -> bool:
    """兼容 1688 历史接口返回的布尔值和字符串成功标记。"""
    return value is True or (isinstance(value, str) and value.lower() == "true")


class Alibaba1688Client:
    """统一完成 1688 开放平台签名、HTTP 请求和业务响应解析。"""

    base_url = "https://gw.open.1688.com/openapi"
    namespace = "com.alibaba.product"

    def __init__(
        self,
        app_key: str,
        app_secret: str,
        access_token: str,
        http_client: httpx.Client,
        *,
        access_token_provider: Callable[[], str] | None = None,
        timestamp_ms: Callable[[], int] = _current_timestamp_ms,
        timeout_seconds: float = 30.0,
    ) -> None:
        """保存凭证和可注入 HTTP、时间依赖，便于无网络测试。"""
        self.app_key = app_key
        self._app_secret = app_secret
        self._access_token = access_token
        self._access_token_provider = access_token_provider
        self._http_client = http_client
        self._timestamp_ms = timestamp_ms
        self._timeout_seconds = timeout_seconds

    @property
    def video_cache_scope(self) -> str:
        """返回不含凭证的应用级视频缓存范围；复用前仍会用当前账号查询验证。"""
        return f"app:{self.app_key}"

    def search_categories(self, keyword: str) -> list[CategoryCandidate]:
        """按关键词查询并标准化类目候选。"""
        payload = self._call(
            "alibaba.category.searchByKeyword",
            {"keyword": keyword},
        )
        self._raise_top_level_error(payload)
        products = payload.get("products")
        if not isinstance(products, list):
            raise AlibabaResponseError("类目搜索响应缺少 products 数组")
        try:
            return [CategoryCandidate.model_validate(item) for item in products]
        except (TypeError, ValueError) as exc:
            raise AlibabaResponseError("类目搜索 products 数据结构不合法") from exc

    def get_category(self, category_id: int) -> CategoryInfo:
        """获取单个类目的类型和叶子状态。"""
        payload = self._call(
            "alibaba.category.get",
            {"categoryID": category_id},
        )
        self._raise_top_level_error(payload)
        raw_category_info = payload.get("categoryInfo")
        if isinstance(raw_category_info, Mapping):
            candidates = [raw_category_info]
        elif isinstance(raw_category_info, list):
            candidates = raw_category_info
        else:
            raise AlibabaResponseError("类目详情响应缺少 categoryInfo")

        try:
            categories = [CategoryInfo.model_validate(item) for item in candidates]
        except (TypeError, ValueError) as exc:
            raise AlibabaResponseError("categoryInfo 数据结构不合法") from exc
        for category in categories:
            if category.category_id == category_id:
                return category
        raise AlibabaResponseError(f"categoryInfo 未返回请求的类目 {category_id}")

    def get_schema(
        self,
        category_id: int,
        scene: str,
        offer_id: int | None = None,
    ) -> dict[str, object]:
        """获取并解码新版商品发布 Schema。"""
        params: dict[str, object] = {"catId": category_id, "scene": scene}
        if offer_id is not None:
            params["offerId"] = offer_id
        payload = self._call(
            "alibaba.new.product.getSchema",
            params,
        )
        return self._decode_business_data(payload, "getSchema")

    def align_custom_delivery_service(
        self,
        product_id: int,
        *,
        category_id: int,
        scene: str,
        service_code: str,
        fallback_description: Mapping[str, object] | None = None,
    ) -> dict[str, object]:
        """读取商品当前编辑值，把现货和定制发货阶梯统一后提交新版编辑接口。"""
        schema = self.get_schema(category_id, scene, offer_id=product_id)
        data_body, before, after, description_restored = build_custom_delivery_edit_body(
            schema,
            service_code,
            fallback_description=fallback_description,
        )
        if before == after and not description_restored:
            return {
                "changed": False,
                "before": before,
                "after": after,
                "description_restored": False,
            }
        self.get_sub_schema(category_id, scene, data_body)
        payload = self._call(
            "alibaba.new.product.edit",
            {
                "catId": category_id,
                "offerId": product_id,
                "scene": scene,
                "dataBody": json.dumps(
                    data_body,
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
            },
        )
        result = self._decode_business_data(payload, "editProduct")
        return {
            "changed": True,
            "before": before,
            "after": after,
            "description_restored": description_restored,
            "result": result,
        }

    def recent_category_offer_ids(self, category_id: int) -> list[int]:
        """从本账号的在售商品首页取最多三个同类目样本，不全店翻页。"""
        payload = self._call(
            "alibaba.product.list.get",
            {
                "pageNo": 1,
                "pageSize": 20,
                "webSite": "1688",
                "status": "published",
                "categoryID": category_id,
            },
        )
        self._raise_top_level_error(payload)
        rows = payload["result"]["pageResult"].get("resultList") or []
        return [
            int(row["productID"])
            for row in rows
            if row["status"] == "published" and int(row["categoryID"]) == category_id
        ][:3]

    def query_custom_services(
        self,
        offer_id: int | None,
        cate1_id: int,
        cate2_id: int,
        cate3_id: int,
    ) -> dict[str, object]:
        """查询类目下商家可用的商品定制服务。"""
        params: dict[str, object] = {
            "cate1Id": cate1_id,
            "cate2Id": cate2_id,
            "cate3Id": cate3_id,
        }
        if offer_id is not None:
            params["offerId"] = offer_id
        payload = self._call(
            "custom.query.byCate",
            params,
            namespace="com.alibaba.factory",
        )
        self._raise_top_level_error(payload)
        return payload

    def save_custom_services(
        self,
        offer_ids: list[int],
        value_ids: list[int],
        source: str = "ISV",
    ) -> bool:
        """将已选择的定制服务 V 值绑定到已发布商品。"""
        payload = self._call(
            "custom.offerV.save",
            {
                "offerIds": json.dumps(offer_ids, separators=(",", ":")),
                "valueIds": json.dumps(value_ids, separators=(",", ":")),
                "source": source,
            },
            namespace="com.alibaba.factory",
        )
        self._raise_top_level_error(payload)
        result = payload.get("result")
        if isinstance(result, Mapping):
            return _is_success(result.get("success"))
        if result is not None:
            return bool(result)
        return _is_success(payload.get("success")) and payload.get("model") is not False

    def get_sub_schema(
        self,
        category_id: int,
        scene: str,
        data_body: dict[str, object],
    ) -> dict[str, object]:
        """获取并解码当前填写值触发的增量 Schema。"""
        payload = self._call(
            "alibaba.new.product.getSubSchema",
            {
                "catId": category_id,
                "scene": scene,
                "dataBody": json.dumps(
                    data_body,
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
            },
        )
        return self._decode_business_data(payload, "getSubSchema")

    def query_async_info(
        self,
        opt_type: str,
        data_json: Mapping[str, object],
    ) -> dict[str, object]:
        """按 Schema 中的异步选项类型查询品牌等动态值。"""
        payload = self._call(
            "product.asyncQueryInfo.getInfo",
            {
                "optType": opt_type,
                "dataJson": json.dumps(data_json, ensure_ascii=False, separators=(",", ":")),
            },
        )
        self._raise_top_level_error(payload)
        result = payload.get("result")
        if isinstance(result, Mapping):
            return dict(result)
        if isinstance(result, str):
            try:
                decoded = json.loads(result)
            except json.JSONDecodeError as exc:
                raise AlibabaResponseError("异步选项查询 result 不是有效 JSON") from exc
            if isinstance(decoded, dict):
                return decoded
        raise AlibabaResponseError("异步选项查询响应缺少 result")

    def get_freight_templates(
        self, category_id: int, address_id: int | None = None
    ) -> list[dict[str, object]]:
        """按类目和可选发货地址获取当前账号可用的运费模板。"""
        params: dict[str, object] = {
            "webSite": "1688",
            "categoryId": category_id,
        }
        if address_id is not None:
            params["addressId"] = address_id
        payload = self._call(
            "alibaba.logistics.freightTemplate.getList",
            params,
            namespace="com.alibaba.logistics",
        )
        self._raise_top_level_error(payload)
        templates = payload.get("freightTemplates")
        if not isinstance(templates, list):
            raise AlibabaResponseError("运费模板响应缺少 freightTemplates 数组")
        return [dict(item) for item in templates if isinstance(item, Mapping)]

    def list_send_goods_addresses(self) -> list[dict[str, object]]:
        """获取当前授权卖家的发货地址列表。"""
        payload = self._call(
            "alibaba.logistics.mySendGoodsAddress.list.get",
            {},
            namespace="com.alibaba.logistics",
        )
        self._raise_top_level_error(payload)
        addresses = payload.get("result")
        if not isinstance(addresses, list):
            raise AlibabaResponseError("发货地址响应缺少 result 数组")
        return [dict(item) for item in addresses if isinstance(item, Mapping)]

    def query_pts_tags(
        self, sub_category_id: int, offer_id: int | None = None
    ) -> PtsTagQueryResult:
        """按类目（及可选商品）查询账号已开通的买家保障服务。"""
        params: dict[str, object] = {"subCategoryId": sub_category_id}
        if offer_id is not None:
            params["offerId"] = offer_id
        payload = self._call("alibaba.product.ptsTag.query", params)
        if not _is_success(payload.get("success")):
            code = payload.get("code") or "UNKNOWN"
            message = payload.get("message") or "未知错误"
            raise AlibabaApiError(f"买家保障服务查询失败：{code} {message}")
        result = payload.get("result")
        if not isinstance(result, Mapping):
            raise AlibabaResponseError("买家保障服务查询响应缺少 result")
        return PtsTagQueryResult.model_validate(result)

    def list_my_freight_templates(
        self,
        template_id: int | None = None,
        *,
        query_sub_template: bool = False,
        query_rate: bool = False,
    ) -> list[dict[str, object]]:
        """按可选模板 ID 获取当前授权卖家的物流模板详情。"""
        params: dict[str, object] = {
            "querySubTemplate": str(query_sub_template).lower(),
            "queryRate": str(query_rate).lower(),
        }
        if template_id is not None:
            params["templateId"] = template_id
        payload = self._call(
            "alibaba.logistics.myFreightTemplate.list.get",
            params,
            namespace="com.alibaba.logistics",
        )
        self._raise_top_level_error(payload)
        templates = payload.get("result")
        if not isinstance(templates, list):
            raise AlibabaResponseError("物流模板详情响应缺少 result 数组")
        return [dict(item) for item in templates if isinstance(item, Mapping)]

    def upload_photo(
        self,
        album_name: str,
        file_name: str,
        image_bytes: bytes,
    ) -> tuple[str, str]:
        """查找或创建目标相册，上传单张图片并返回官方图片 ID 与 URL。"""
        if not album_name.strip():
            raise AlibabaResponseError("相册名称不能为空")
        if not file_name.strip():
            raise AlibabaResponseError("图片文件名不能为空")
        if not image_bytes:
            raise AlibabaResponseError("上传图片内容不能为空")
        album_id = self._get_or_create_album(album_name.strip())
        payload = self._call(
            "alibaba.photobank.photo.add",
            {
                "albumID": album_id,
                "name": file_name[:30],
                "drawTxt": "false",
                "webSite": "1688",
            },
            files={"imageBytes": (file_name[:30], image_bytes, "application/octet-stream")},
        )
        self._raise_top_level_error(payload)
        image = payload.get("image")
        if not isinstance(image, Mapping):
            raise AlibabaResponseError("相册上传响应缺少 image")
        image_id = image.get("id")
        image_url = image.get("url")
        if image_id in (None, "") or not isinstance(image_url, str) or not image_url:
            raise AlibabaResponseError("相册上传响应缺少图片 ID 或 URL")
        return str(image_id), image_url

    def upload_video(
        self,
        file_name: str,
        *,
        file_url: str | None = None,
        file_data: bytes | None = None,
    ) -> int:
        """上传视频到视频中心，返回视频 ID。"""
        if not file_name.strip():
            raise AlibabaResponseError("视频文件名不能为空")
        if file_url is None and file_data is None:
            raise AlibabaResponseError("必须提供 file_url 或 file_data")
        if file_url is not None and file_data is not None:
            raise AlibabaResponseError("file_url 和 file_data 不能同时提供")
        params: dict[str, object] = {"fileName": file_name[:100]}
        files = None
        if file_url is not None:
            params["fileUrl"] = file_url
        else:
            assert file_data is not None
            files = {"fileData": (file_name[:100], file_data, "application/octet-stream")}
        payload = self._call(
            "alibaba.video.videocenter.upload",
            params,
            files=files,
            namespace="com.alibaba.multimedia",
        )
        self._raise_top_level_error(payload)
        result = payload.get("result")
        if not isinstance(result, Mapping):
            raise AlibabaResponseError("视频上传响应缺少 result")
        video_id = result.get("videoId")
        if not isinstance(video_id, int) or video_id <= 0:
            raise AlibabaResponseError("视频上传响应缺少有效 videoId")
        return video_id

    def get_video(self, video_id: int) -> VideoCenterGetResult:
        """查询视频转码状态和播放地址。"""
        payload = self._call(
            "alibaba.video.videocenter.get",
            {"videoId": video_id},
            namespace="com.alibaba.multimedia",
        )
        self._raise_top_level_error(payload)
        result = payload.get("result")
        if not isinstance(result, Mapping):
            raise AlibabaResponseError("视频查询响应缺少 result")
        return VideoCenterGetResult.model_validate(result)

    def attach_video(self, product_id: str, video_id: int, location: str) -> bool:
        """将视频中心的视频关联到商品指定展示位，返回是否绑定成功。"""
        payload = self._call(
            "alibaba.video.videocenter.attach",
            {
                "productId": product_id,
                "location": location,
                "videoId": video_id,
            },
            namespace="com.alibaba.multimedia",
        )
        self._raise_top_level_error(payload)
        return bool(payload.get("result"))

    def publish_product(self, payload: PublishPayload) -> dict[str, object]:
        """调用新版商品发布接口并解码 itemId 等发布结果。"""
        raw = self._call(
            "alibaba.new.product.add",
            {
                "catId": payload.cat_id,
                "scene": payload.scene,
                "dataBody": json.dumps(
                    payload.data_body, ensure_ascii=False, separators=(",", ":")
                ),
            },
        )
        result = raw.get("result")
        if not isinstance(result, Mapping):
            raise AlibabaApiError(
                f"新版商品发布业务失败：响应缺少 result，原始响应={json.dumps(raw, ensure_ascii=False)}"
            )
        if not _is_success(result.get("success")):
            biz_code = result.get("bizCode") or "UNKNOWN"
            biz_message = result.get("bizMsg") or "未知错误"
            raise AlibabaApiError(
                f"新版商品发布业务失败：{biz_code} {biz_message}，原始 result={json.dumps(result, ensure_ascii=False)}"
            )
        biz_data = result.get("bizData")
        if not isinstance(biz_data, Mapping):
            raise AlibabaResponseError("新版商品发布响应缺少 bizData")
        data_json = biz_data.get("dataJson")
        if isinstance(data_json, str):
            try:
                value = json.loads(data_json)
            except json.JSONDecodeError as exc:
                raise AlibabaResponseError("新版商品发布 dataJson 不是有效 JSON") from exc
        else:
            value = data_json
        if not isinstance(value, dict):
            raise AlibabaResponseError("新版商品发布结果结构不合法")
        return value

    def _get_or_create_album(self, album_name: str) -> str:
        """按名称查询店铺相册，不存在时创建公开相册并返回 ID。"""
        payload = self._call(
            "alibaba.photobank.album.getList",
            {"webSite": "1688"},
        )
        self._raise_top_level_error(payload)
        album_infos = payload.get("albumInfos", [])
        if not isinstance(album_infos, list):
            raise AlibabaResponseError("相册列表响应 albumInfos 必须是数组")
        for album in album_infos:
            if isinstance(album, Mapping) and album.get("name") == album_name:
                album_id = album.get("albumID")
                if album_id not in (None, ""):
                    return str(album_id)
        created = self._call(
            "alibaba.photobank.album.add",
            {"name": album_name[:30], "authority": "1", "webSite": "1688"},
        )
        self._raise_top_level_error(created)
        album_id = created.get("albumID")
        if album_id in (None, ""):
            raise AlibabaResponseError("创建相册响应缺少 albumID")
        return str(album_id)

    def _api_path(self, api_name: str, namespace: str | None = None) -> str:
        """构造参与签名并附带 App Key 的 1688 API 相对路径。"""
        return f"param2/1/{namespace or self.namespace}/{api_name}/{self.app_key}"

    def _call(
        self,
        api_name: str,
        business_params: Mapping[str, object],
        *,
        files: Mapping[str, tuple[str, bytes, str]] | None = None,
        namespace: str | None = None,
    ) -> dict[str, object]:
        """加入公共参数、签名并发送单次 1688 表单请求。"""
        api_path = self._api_path(api_name, namespace)
        access_token = (
            self._access_token_provider()
            if self._access_token_provider is not None
            else self._access_token
        )
        params: dict[str, object] = {
            **business_params,
            "access_token": access_token,
            "_aop_timestamp": str(self._timestamp_ms()),
        }
        params["_aop_signature"] = generate_signature(
            api_path,
            params,
            self._app_secret,
        )
        try:
            response = self._http_client.post(
                f"{self.base_url}/{api_path}",
                data=params,
                files=files,
                timeout=self._timeout_seconds,
            )
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            response = exc.response
            detail = response.text[:1000]
            for secret in (access_token, self._app_secret):
                if secret:
                    detail = detail.replace(secret, "***")
            log_id = (
                response.headers.get("x-log-id")
                or response.headers.get("x-ca-request-id")
                or response.headers.get("eagleeye-traceid")
                or ""
            )
            suffix = f"; log_id={log_id}" if log_id else ""
            if detail:
                suffix += f"; response={detail}"
            raise AlibabaApiError(
                f"1688 HTTP 请求失败：HTTP {response.status_code}{suffix}"
            ) from exc
        except httpx.HTTPError as exc:
            raise AlibabaApiError(f"1688 HTTP 请求失败：{exc}") from exc
        try:
            payload = response.json()
        except ValueError as exc:
            raise AlibabaResponseError("1688 响应不是有效 JSON") from exc
        if not isinstance(payload, dict):
            raise AlibabaResponseError("1688 响应根节点必须是对象")
        return payload

    def _raise_top_level_error(self, payload: Mapping[str, object]) -> None:
        """把旧版类目接口的顶层错误字段转换为领域异常。"""
        error_code = payload.get(
            "errorCode",
            payload.get("errCode", payload.get("bizCode")),
        )
        success = payload.get("success", payload.get("succes"))
        if error_code not in (None, "", "0", 0) or success is False or success == "false":
            error_message = (
                payload.get("errorMsg")
                or payload.get("errMsg")
                or payload.get("bizMsg")
                or "未知错误"
            )
            raise AlibabaApiError(f"1688 接口失败：{error_code} {error_message}")

    def _decode_business_data(
        self,
        payload: Mapping[str, object],
        operation_name: str,
    ) -> dict[str, object]:
        """校验新版接口业务结果并解码字符串形式的 bizData。"""
        result = payload.get("result")
        if not isinstance(result, Mapping):
            raise AlibabaResponseError(f"{operation_name} 响应缺少 result")
        if not _is_success(result.get("success")):
            biz_code = result.get("bizCode") or "UNKNOWN"
            biz_message = result.get("bizMsg") or "未知错误"
            raise AlibabaApiError(f"{operation_name} 业务失败：{biz_code} {biz_message}")

        biz_data = result.get("bizData")
        if isinstance(biz_data, Mapping):
            return dict(biz_data)
        if not isinstance(biz_data, str):
            raise AlibabaResponseError(f"{operation_name} 响应缺少 bizData")
        try:
            decoded = json.loads(biz_data)
        except json.JSONDecodeError as exc:
            raise AlibabaResponseError(f"{operation_name} bizData 不是有效 JSON") from exc
        if not isinstance(decoded, dict):
            raise AlibabaResponseError(f"{operation_name} bizData 根节点必须是对象")
        return decoded

    def generate_recognise_id(self, outer_biz_id: str) -> dict[str, str]:
        """生成智能详情页唯一识别号。

        Args:
            outer_biz_id: 业务系统唯一ID（可使用job_id）

        Returns:
            {"recogniseId": "...", "outerBizId": "..."}
        """
        payload = self._call(
            "ai.generate.recogniseId",
            {"outerBizId": outer_biz_id},
            namespace="com.alibaba.ai",
        )
        recognise_id = payload.get("recogniseId")
        if not recognise_id:
            raise AlibabaResponseError("生成识别号响应缺少 recogniseId")
        return {
            "recogniseId": str(recognise_id),
            "outerBizId": str(payload.get("outerBizId", outer_biz_id)),
        }

    def get_product_detail_extendinfo(self, product_id: int) -> dict[str, str]:
        """查询已发布商品的智能详情页绑定信息。

        Args:
            product_id: 1688商品ID

        Returns:
            {"pageId": "...", "recogniseId": "...", "productId": "..."}
        """
        payload = self._call(
            "ai.decorate.product.extendinfo.get",
            {"productId": product_id},
            namespace="com.alibaba.ai",
        )
        if payload.get("success") != "success":
            raise AlibabaApiError(
                f"查询智能详情页绑定信息失败：{payload.get('message', '未知错误')}"
            )
        return {
            "pageId": str(payload.get("pageId", "")),
            "recogniseId": str(payload.get("recogniseId", "")),
            "productId": str(payload.get("productId", product_id)),
        }

    def get_intelligent_editor_url(
        self,
        page_id: str | None = None,
        recognise_id: str | None = None,
    ) -> str:
        """获取智能详情页编辑器URL。

        Args:
            page_id: 页面ID（修改已有详情页时传入）
            recognise_id: 识别号（新建详情页时传入）

        Returns:
            编辑器URL字符串
        """
        params: dict[str, object] = {}
        if page_id:
            params["pageId"] = page_id
        if recognise_id:
            params["recogniseId"] = recognise_id

        payload = self._call(
            "ai.decorate.isv.editor",
            params,
            namespace="com.alibaba.ai",
        )
        if not _is_success(payload.get("success")):
            raise AlibabaApiError(
                f"获取编辑器URL失败：{payload.get('message', '未知错误')}"
            )
        decorate_url = payload.get("decorateUrl")
        if not decorate_url:
            raise AlibabaResponseError("编辑器响应缺少 decorateUrl")
        return str(decorate_url)
