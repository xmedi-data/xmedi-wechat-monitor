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
    metrics_json TEXT,               -- wechat.articles.metrics 原始返回（可选）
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
    ) -> bool:
        """归档新文章。已存在返回 False。"""
        import json

        key = self.article_key(item)
        if not key:
            return False
        try:
            self._conn.execute(
                """INSERT INTO articles
                   (account_key, article_key, title, url, digest, cover, publish_time, idx,
                    detail_json, metrics_json, first_seen_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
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
                    int(time.time()),
                ),
            )
            self._conn.commit()
            return True
        except sqlite3.IntegrityError:
            return False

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
