#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""公众号文章监控主程序。

用法：
    python monitor.py              # 持续运行，按配置间隔轮询
    python monitor.py --once       # 只跑一轮（适合 cron / 计划任务）
    python monitor.py --resolve    # 交互式：按名称搜索公众号，辅助填写配置
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path

import yaml

from notify import format_article_text, notify
from storage import Storage
from xmedi_client import XmediClient, XmediError

log = logging.getLogger("monitor")


def load_config(path: str) -> dict:
    cfg = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(cfg, dict) or not cfg.get("accounts"):
        raise SystemExit("配置文件缺少 accounts 列表，请参考 config.example.yaml")
    return cfg


def resolve_accounts(client: XmediClient, keyword: str) -> None:
    """按名称搜索公众号，打印候选账号的 gh_id，方便复制进配置文件。"""
    data, meta = client.search_accounts(keyword)
    items = data.get("items") or []
    if not items:
        print(f"没有找到与「{keyword}」相关的公众号")
        return
    print(f"「{keyword}」候选公众号（cost_fen={meta.get('cost_fen')}）：")
    for it in items[:10]:
        gh = it.get("gh_id") or it.get("account_id") or ""
        name = it.get("nickname") or it.get("name") or ""
        intro = (it.get("intro") or it.get("signature") or "")[:40]
        print(f"  gh_id={gh}  名称={name}  简介={intro}")
    print("把目标账号的 gh_id 填入 config.yaml 的 accounts 列表即可。")


# 每轮补阅读数的上限：限制单轮额外调用量， backlog 会分摊到后续轮次
MAX_METRICS_PER_ROUND = 30


def check_account(client: XmediClient, storage: Storage, account: dict, cfg: dict) -> dict:
    """检查单个公众号，返回 {new: 新文章数, cost: 本轮费用(分)}。余额不足时抛 XmediError 中断。

    处理顺序：先落库 → 再补阅读数 → 最后通知。
    阅读数补查覆盖所有 want_metrics=1 且尚未拿到的文章（含本轮新入库的和历史补查失败的），
    单次失败的文章不会永久缺失，下一轮会自动重试。"""
    key = account.get("gh_id") or account.get("account_id")
    name = account.get("name") or key
    data, meta = client.account_posts(
        account_id=account.get("account_id", ""), gh_id=account.get("gh_id", ""), page=1
    )
    cost = meta.get("cost_fen") or 0
    items = data.get("items") or []
    seen = storage.seen_keys(key)
    new_items = [it for it in items if storage.article_key(it) and storage.article_key(it) not in seen]

    fetch_metrics = cfg.get("fetch_metrics", False)
    notify_cfg = cfg.get("notify") or {}

    # 第一步：新文章先落库。此后任何环节出问题，文章都已在库里，不会丢。
    inserted_items = []
    for item in new_items:
        if storage.insert_article(key, item, want_metrics=fetch_metrics):
            inserted_items.append(item)

    if new_items:
        log.info("「%s」发现 %d 篇新文章", name, len(new_items))
    else:
        log.info("「%s」无新文章（检查 %d 篇）", name, len(items))

    # 第二步：补阅读数。pending 含本轮新文章和历史补查失败的文章，失败的下轮再来。
    metrics_map: dict[str, dict] = {}
    if fetch_metrics:
        for article_key, url in storage.pending_metrics(key, limit=MAX_METRICS_PER_ROUND):
            try:
                metrics, m2 = client.article_metrics(url=url)
                cost += m2.get("cost_fen") or 0
                storage.update_metrics(key, article_key, metrics)
                metrics_map[article_key] = metrics
            except XmediError as exc:
                if exc.error_code == "INSUFFICIENT_BALANCE":
                    raise
                log.warning("获取文章数据失败（%s），下轮自动补查：%s", exc.error_code, exc.message)

    # 第三步：通知。文章已落库，通知失败只影响提醒，不影响归档。
    for item in inserted_items:
        article_key = storage.article_key(item)
        metrics = metrics_map.get(article_key)
        title = f"公众号更新：{item.get('title') or '(无标题)'}"
        text = format_article_text(name, item, metrics)
        print("\n" + text + "\n")
        if notify_cfg:
            # notified=1 表示通知流程已执行；notify 内部失败只记日志不报错，不代表送达
            notify(notify_cfg, title, text)
            storage.mark_notified(key, article_key)
    return {"new": len(inserted_items), "cost": cost}


def run_once(client: XmediClient, storage: Storage, cfg: dict) -> dict:
    total = {"new": 0, "cost": 0, "errors": 0}
    for account in cfg["accounts"]:
        try:
            result = check_account(client, storage, account, cfg)
            total["new"] += result["new"]
            total["cost"] += result["cost"]
        except XmediError as exc:
            if exc.error_code == "INSUFFICIENT_BALANCE":
                log.error("余额不足，监控停止。请到 https://www.xmedi.cn/console 充值")
                raise SystemExit(2)
            total["errors"] += 1
            log.warning("「%s」检查失败（%s）：%s", account.get("name") or account.get("gh_id"), exc.error_code, exc.message)
        except Exception as exc:  # noqa: BLE001 - 单账号失败不影响其他账号
            total["errors"] += 1
            log.exception("「%s」检查异常：%s", account.get("name") or account.get("gh_id"), exc)
    return total


def main() -> None:
    parser = argparse.ArgumentParser(description="公众号文章监控（基于极媒数据 API）")
    parser.add_argument("--config", default="config.yaml", help="配置文件路径")
    parser.add_argument("--once", action="store_true", help="只跑一轮，适合 cron/计划任务")
    parser.add_argument("--resolve", metavar="关键词", help="按名称搜索公众号，辅助填写配置")
    parser.add_argument("--db", default="monitor.db", help="SQLite 数据库路径")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    client = XmediClient()
    if args.resolve:
        try:
            resolve_accounts(client, args.resolve)
        except XmediError as exc:
            sys.exit(f"搜索失败（{exc.error_code}）：{exc.message}")
        return

    cfg = load_config(args.config)
    storage = Storage(args.db)
    interval = int(cfg.get("interval_minutes", 30)) * 60

    data, _ = client.balance()
    log.info("账户余额：%s 分", data.get("balance_fen", "未知"))

    if args.once:
        total = run_once(client, storage, cfg)
        log.info("本轮完成：新文章 %d 篇，费用 %s 分，错误 %d 个", total["new"], total["cost"], total["errors"])
        return

    log.info("开始持续监控 %d 个公众号，每 %d 分钟一轮", len(cfg["accounts"]), interval // 60)
    while True:
        total = run_once(client, storage, cfg)
        log.info("本轮完成：新文章 %d 篇，费用 %s 分，错误 %d 个", total["new"], total["cost"], total["errors"])
        time.sleep(interval)


if __name__ == "__main__":
    main()
