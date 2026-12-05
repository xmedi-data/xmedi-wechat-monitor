#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""极媒数据开放 API 客户端（零第三方依赖，仅标准库）。

接口文档：https://www.xmedi.cn/docs
认证方式：请求头 X-XMEDI-Key，Key 在 https://www.xmedi.cn/console 创建。
计费规则：业务成功（code=0）才扣费，失败不扣费；费用见响应 meta.cost_fen（单位：分）。
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

DEFAULT_BASE_URL = "https://api.xmedi.cn/api/v1"
KEY_HEADER = "X-XMEDI-Key"


class XmediError(Exception):
    """API 调用失败。error_code 为平台错误码，如 INSUFFICIENT_BALANCE。"""

    def __init__(self, error_code: str, message: str, meta: dict | None = None) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.meta = meta or {}


class XmediClient:
    def __init__(self, api_key: str | None = None, base_url: str | None = None, timeout: int = 60) -> None:
        self.api_key = api_key if api_key is not None else os.environ.get("XMEDI_API_KEY", "")
        self.base_url = (base_url or os.environ.get("XMEDI_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self.timeout = timeout

    def post(self, path: str, body: dict) -> tuple[dict, dict]:
        """POST 调用数据接口，返回 (data, meta)。失败抛 XmediError。"""
        return self._request("POST", path, body)

    def get(self, path: str) -> tuple[dict, dict]:
        return self._request("GET", path, None)

    def _request(self, method: str, path: str, body: dict | None) -> tuple[dict, dict]:
        if not self.api_key:
            raise XmediError(
                "MISSING_API_KEY",
                "未设置 XMEDI_API_KEY。请到 https://www.xmedi.cn/console 创建 API Key",
            )
        url = self.base_url + path
        headers = {KEY_HEADER: self.api_key, "Accept": "application/json"}
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try:
                payload = json.loads(exc.read().decode("utf-8"))
            except Exception:
                raise XmediError(f"HTTP_{exc.code}", f"HTTP {exc.code} 且响应不是 JSON") from exc
        except urllib.error.URLError as exc:
            raise XmediError("NETWORK_ERROR", f"网络错误：{exc.reason}") from exc

        meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else {}
        code = payload.get("code", 0)
        if code not in (0, "0"):
            raise XmediError(
                str(payload.get("error_code") or "UNKNOWN_ERROR"),
                str(payload.get("message") or "调用失败"),
                meta,
            )
        return payload.get("data") or {}, meta

    # ---- 公众号接口 ----

    def search_accounts(self, keyword: str, page: int = 1) -> tuple[dict, dict]:
        """按关键词搜索公众号。接口：wechat.search.accounts"""
        return self.post("/wechat/search/accounts", {"keyword": keyword, "page": page})

    def account_posts(self, account_id: str = "", gh_id: str = "", page: int = 1) -> tuple[dict, dict]:
        """拉取公众号文章列表。account_id / gh_id 二选一。接口：wechat.accounts.posts"""
        body: dict = {"page": page}
        if gh_id:
            body["gh_id"] = gh_id
        elif account_id:
            body["account_id"] = account_id
        else:
            raise XmediError("VALIDATION_ERROR", "account_id / gh_id 必须提供一个")
        return self.post("/wechat/accounts/posts/list", body)

    def article_detail(self, url: str = "", article_id: str = "") -> tuple[dict, dict]:
        """公众号文章详情。接口：wechat.articles.detail"""
        return self.post("/wechat/articles/detail", _one_of(url=url, article_id=article_id))

    def article_metrics(self, url: str = "", article_id: str = "") -> tuple[dict, dict]:
        """公众号文章阅读/点赞等数据。接口：wechat.articles.metrics"""
        return self.post("/wechat/articles/metrics", _one_of(url=url, article_id=article_id))

    def balance(self) -> tuple[dict, dict]:
        """账户余额，不扣费。接口：account.balance"""
        return self.get("/account/balance")


def _one_of(**fields: str) -> dict:
    present = {k: v for k, v in fields.items() if v}
    if len(present) != 1:
        raise XmediError("VALIDATION_ERROR", f"{ '/'.join(fields) } 必须且只能提供一个")
    return present
