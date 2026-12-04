# -*- coding: utf-8 -*-
"""档案 / 凭证 / 脚本 / 代理 / 审计 的通用 CRUD 桥。

与 `corebridge` 的分工：
  · corebridge 暴露**纯函数**（解析、校验、拼命令）
  · storebridge 暴露**持久化实体**（增改删查）

五个 store 全部复用 `app.py` 里同一批类，密文文件格式不变，与经典版共用同一份 data/。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import crypto_store
from core.audit import AuditStore
from core.creds import CredStore
from core.mcp import MCPStore
from core.proxies import ProxyStore
from core.scripts import ScriptStore
from profiles import ProfileStore

ENTITIES = ("hosts", "creds", "scripts", "proxies", "audit", "mcp", "ai")

# 哪些字段回给前端（口令/密钥**绝不**在 list 里回传）
PUBLIC_FIELDS: dict[str, tuple[str, ...]] = {
    "hosts": ("name", "host", "port", "user", "auth", "proto", "note", "group",
              "tags", "cred_id", "proxy_id", "remember", "sudo", "elevate",
              "shell", "ostype", "os_name", "key_path", "com_port", "device_id",
              "created", "last_used",
              # 串口 / 调试桥参数：经典版存了但以前白名单漏掉，
              # 新版编辑表单打开就是空的（用户报「经典版数据没同步」）。
              "baud", "databits", "parity", "stopbits", "flow", "tool_src"),
    "creds": ("id", "name", "kind", "user", "note", "created"),
    "scripts": ("id", "name", "kind", "desc", "tags", "builtin", "created", "body"),
    "proxies": ("id", "name", "kind", "host", "port", "user", "cred_id",
                "parent_id", "note", "created"),
}


class StoreBridge:
    def __init__(self, data_dir: Path):
        data_dir = Path(data_dir)
        crypto_store.set_key_dir(data_dir)
        self.hosts = ProfileStore(data_dir / "profiles.dat")
        self.creds = CredStore(data_dir / "creds.dat")
        self.scripts = ScriptStore(data_dir / "scripts.json")
        self.proxies = ProxyStore(data_dir / "proxies.dat")
        self.audit = AuditStore(data_dir / "logs")
        self.mcp = MCPStore(data_dir / "mcp.json")
        self._ai_path = data_dir / "ai.json"

    def store(self, entity: str):
        if entity not in ENTITIES:
            raise KeyError(f"未知实体：{entity}（可用：{', '.join(ENTITIES)}）")
        if entity == "ai":
            return None          # ai.json 没 store 类，用 AIConfig 直接读写
        return getattr(self, entity)

    def list(self, entity: str) -> list[dict]:
        s = self.store(entity)
        if entity == "hosts":
            rows = s.profiles
        elif entity == "creds":
            rows = s.creds
        elif entity == "scripts":
            rows = s.all()
        elif entity == "proxies":
            rows = s.proxies
        elif entity == "mcp":
            rows = s.data.get("servers", [])
        elif entity == "ai":
            from core.aiops import AIConfig
            cfg = AIConfig(self._ai_path)
            d = dict(cfg.data)
            d.pop("key_enc", None)          # 密钥密文也不回传
            d["configured"] = bool(d.pop("key", ""))
            return [d]
        else:
            return s.load()
        keys = PUBLIC_FIELDS.get(entity, ())
        out = [{k: r.get(k) for k in keys if k in r} for r in rows]
        if entity == "hosts":
            # 只回「有没有存过」，绝不回口令明文 —— 编辑表单的「保存」勾据此预选。
            for dst, src in zip(out, rows):
                for flag, field in (("has_key_passphrase", "key_passphrase"),
                                    ("has_password", "password"),
                                    ("has_sudo_pass", "sudo_password")):
                    dst[flag] = bool(str(src.get(field) or ""))
        return out

    def get(self, entity: str, key: str) -> dict:
        s = self.store(entity)
        if entity == "audit":
            raise ValueError("审计记录用 list(limit=) 读取，不支持按 id 取")
        if entity == "ai":
            return self.list("ai")[0]
        row = (s.get(key) if entity in ("hosts", "creds", "proxies", "mcp")
               else s.get(key))
        if row is None:
            raise KeyError(f"找不到 {entity} / {key}")
        keys = PUBLIC_FIELDS.get(entity, ())
        out = {k: row.get(k) for k in keys if k in row}
        if entity == "hosts":
            for flag, field in (("has_key_passphrase", "key_passphrase"),
                                ("has_password", "password"),
                                ("has_sudo_pass", "sudo_password")):
                out[flag] = bool(str(row.get(field) or ""))
        return out

    def upsert(self, entity: str, rec: dict) -> dict:
        if entity == "audit":
            raise ValueError("审计记录只读追加，不能改")
        if entity == "ai":
            from core.aiops import AIConfig
            cfg = AIConfig(self._ai_path)
            for k, v in rec.items():
                if k in ("key", "key_enc", "configured"):
                    continue
                cfg.data[k] = v
            cfg.save()
            return {"ok": True, "entity": "ai", "key": "ai"}
        s = self.store(entity)
        # 经典版「口令三态」：secret/password/key_passphrase 留空 = 保留旧值
        key = (rec.get("name") if entity == "hosts" else
               rec.get("id") or rec.get("name") or "")
        if key:
            old = s.get(key)
            if isinstance(old, dict):
                for k in ("password", "key_passphrase", "sudo_password", "secret"):
                    if not rec.get(k):
                        rec[k] = old.get(k, "")
        s.upsert(dict(rec))
        s.save()
        return {"ok": True, "entity": entity, "key": key}

    def remove(self, entity: str, key: str) -> dict:
        if entity == "audit":
            raise ValueError("审计记录不能删")
        s = self.store(entity)
        ok = s.remove(key)
        if ok:
            s.save()
        return {"ok": bool(ok), "entity": entity, "key": key}

    def tail(self, n: int = 50) -> list[dict]:
        return self.audit.tail(n)
