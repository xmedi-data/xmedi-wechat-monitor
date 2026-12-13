#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SQLite 归档存储：去重 + 文章存档。零配置，单文件数据库。"""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS articles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_key TEXT NOT NULL,       -- 监控配置里的账号标识（gh_id 或 account_id）
    article_key TEXT NOT NULL,       -- 文章唯一键：优先 app_msg_id+idx，否则 url
    title TEXT,
    url TEXT,
    digest TEXT,
    cover TEXT,
    publish_time TEXT,
    idx REAL,
    detail_json TEXT,                -- wechat.articles.detail 原始返回（可选）
    metrics_json TEXT,               -- wechat.articles.metrics 原始返回；NULL 且 want_metrics=1 表示待补查
    want_metrics INTEGER NOT NULL DEFAULT 0,  -- 入库时是否开启了 fetch_metrics（区分「不需要」与「补查失败」）
    first_seen_at INTEGER NOT NULL,  -- 首次发现时间戳
    notified INTEGER NOT NULL DEFAULT 0,
    UNIQUE(account_key, article_key)
);
CREATE INDEX IF NOT EXISTS idx_articles_account ON articles(account_key, first_seen_at);
"""


class Storage:
    def __init__(self, db_path: str | Path = "monitor.db") -> None:
        self.db_path = str(db_path)
        self._conn = sqlite3.connect(self.db_path)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(SCHEMA)
        # 旧库（无 want_metrics 列）原地升级
        cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(articles)").fetchall()}
        if "want_metrics" not in cols:
            self._conn.execute("ALTER TABLE articles ADD COLUMN want_metrics INTEGER NOT NULL DEFAULT 0")
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    @staticmethod
    def article_key(item: dict) -> str:
        """文章唯一键：优先 app_msg_id+idx（防同一文章多位置冲突），退化用 url。"""
        app_msg_id = item.get("app_msg_id") or ""
        if app_msg_id:
            return f"{app_msg_id}#{item.get('idx', 0)}"
        return item.get("url") or ""

    def seen_keys(self, account_key: str) -> set[str]:
        rows = self._conn.execute(
            "SELECT article_key FROM articles WHERE account_key = ?", (account_key,)
        ).fetchall()
        return {r["article_key"] for r in rows}

    def insert_article(
        self,
        account_key: str,
        item: dict,
        detail: dict | None = None,
        metrics: dict | None = None,
        want_metrics: bool = False,
    ) -> bool:
        """归档新文章。已存在返回 False。
        want_metrics 记录入库时是否开启了 fetch_metrics，为后续补查失败数据提供依据。"""
        import json

        key = self.article_key(item)
        if not key:
            return False
        try:
            self._conn.execute(
                """INSERT INTO articles
                   (account_key, article_key, title, url, digest, cover, publish_time, idx,
                    detail_json, metrics_json, want_metrics, first_seen_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    account_key,
                    key,
                    item.get("title") or "",
                    item.get("url") or "",
                    item.get("digest") or "",
                    item.get("cover_url") or item.get("cover") or "",
                    item.get("publish_time") or "",
                    item.get("idx") or 0,
                    json.dumps(detail, ensure_ascii=False) if detail else None,
                    json.dumps(metrics, ensure_ascii=False) if metrics else None,
                    1 if want_metrics else 0,
                    int(time.time()),
                ),
            )
            self._conn.commit()
            return True
        except sqlite3.IntegrityError:
            return False

    def pending_metrics(self, account_key: str, limit: int = 30) -> list[tuple[str, str]]:
        """该账号下「开了阅读数但没拿到」的文章 (article_key, url) 列表，用于下一轮补查。
        补查接口 wechat.articles.metrics 以 url 定位，所以没有 url 的旧数据不在此列。"""
        rows = self._conn.execute(
            """SELECT article_key, url FROM articles
               WHERE account_key = ? AND want_metrics = 1 AND metrics_json IS NULL AND url != ''
               ORDER BY first_seen_at LIMIT ?""",
            (account_key, limit),
        ).fetchall()
        return [(r["article_key"], r["url"]) for r in rows]

    def update_metrics(self, account_key: str, article_key: str, metrics: dict) -> bool:
        """补写阅读点赞在看数据。返回是否命中已归档的文章。"""
        import json

        cur = self._conn.execute(
            "UPDATE articles SET metrics_json = ? WHERE account_key = ? AND article_key = ?",
            (json.dumps(metrics, ensure_ascii=False), account_key, article_key),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def mark_notified(self, account_key: str, article_key: str) -> None:
        self._conn.execute(
            "UPDATE articles SET notified = 1 WHERE account_key = ? AND article_key = ?",
            (account_key, article_key),
        )
        self._conn.commit()

    def stats(self) -> dict:
        row = self._conn.execute(
            "SELECT COUNT(*) AS total, COUNT(DISTINCT account_key) AS accounts FROM articles"
        ).fetchone()
        return {"total_articles": row["total"], "accounts": row["accounts"]}
