# -*- coding: utf-8 -*-
"""五端仓库同步（2026-12-02 新发布链，见 docs/发布链说明.md §13）。

顺序：
  1) 本地 → GitCode + Forgejo（只这两端从本地上行）
  2) 从 GitCode clone --mirror 到临时目录 → push --mirror 到 CNB / Gitee / GitHub
  3) 五端 ls-remote 对账 main / tag SHA

令牌只进 shell 变量，所有输出经脱敏；绝不写进日志/文档/仓库。
用法：python _sync_repos.py [版本号] [--no-verify]
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[2]                              # L:\AI-Workspace
TOKFILE = WORKSPACE / "仓库同步令牌.txt"                  # 四端令牌
CNB_TOKFILE = WORKSPACE / "CNB仓库同步令牌.txt"            # CNB 专用，纯令牌值
REPO = "thomachq/terminal-gui-toolbox"
MASK = re.compile(r"(https://[^:/]+:)[^@]+@")


def mask(s: str) -> str:
    return MASK.sub(r"\1<masked>@", s or "")


def token(key: str, path: Path = TOKFILE) -> str:
    """读令牌：CNB 文件是纯值；其它文件是「xxx仓库同步令牌：<值>」全角冒号。"""
    if not path.is_file():
        raise RuntimeError(f"令牌文件不存在：{path}")
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip().lstrip("\ufeff")
        if not line:
            continue
        if key.lower() in ("cnb",):
            return line
        if line.startswith(key):
            return line.split("：", 1)[-1].split(":", 1)[-1].strip()
    raise RuntimeError(f"令牌文件里没有 {key} 行：{path.name}")


def run(cmd: list[str], *, cwd: Path | None = None, timeout: int = 180) -> tuple[int, str]:
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    env.setdefault("GIT_CONFIG_COUNT", "0")
    try:
        r = subprocess.run(cmd, cwd=cwd or HERE, env=env, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=timeout)
        out = mask(r.stdout + r.stderr)
        return r.returncode, out
    except subprocess.TimeoutExpired:
        return 124, "TIMEOUT"


def url(key: str, tok: str) -> str:
    if key == "github":
        return f"https://x-access-token:{tok}@github.com/{REPO}.git"
    if key == "gitcode":
        return f"https://thomachq:{tok}@gitcode.com/{REPO}.git"
    if key == "gitee":
        return f"https://thomachq:{tok}@gitee.com/{REPO}.git"
    if key == "forgejo":
        return f"https://thomachq:{tok}@chromas.synology.me:32443/{REPO}.git"
    if key == "cnb":
        return f"https://cnb:{tok}@cnb.cool/{REPO}.git"
    raise KeyError(key)


def no_credential(cmd: list[str]) -> list[str]:
    """避免 git credential helper 卡交互（实测 Gitee/Forgejo 会卡）。"""
    return ["git", "-c", "credential.helper=", "-c", "core.askPass=true"] + cmd[1:] \
        if cmd and cmd[0] == "git" else cmd


def main() -> int:
    ver = sys.argv[1].lstrip("v") if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else ""
    no_verify = "--no-verify" in sys.argv
    if not ver:
        m = re.search(r'APP_VER\s*=\s*"([\d.]+)"', (HERE / "app.py").read_text(encoding="utf-8"))
        ver = m.group(1) if m else ""
    if not ver:
        print("[error] 拿不到版本号"); return 2

    toks = {k: token(k) for k in ("gitcode", "forgejo", "gitee", "github", "cnb")}
    print(f"[info] 版本 {ver}；令牌 {len(toks)} 份已读入内存（不外显）")

    primary = ["gitcode", "forgejo"]
    secondary = ["cnb", "gitee", "github"]
    tag_ref = f"refs/tags/v{ver}:refs/tags/v{ver}"

    # ---- ① 本地 → GitCode + Forgejo
    print("\n=== phase 1: 本地 → GitCode + Forgejo ===")
    for key in primary:
        u = url(key, toks[key])
        cmd = ["git", "push"]
        if key == "forgejo":
            cmd = ["git", "-c", "http.sslVerify=false", "push"]
        rc, out = run(no_credential(cmd + [u, "main", "+" + tag_ref]))
        print(f"[{key}] rc={rc} {out.strip()[-200:]}")
        if rc != 0:
            print(f"[error] {key} 主推失败，中止（后续镜像无来源）"); return 1

    # ---- ② GitCode → 临时镜像 → CNB / Gitee / GitHub
    print("\n=== phase 2: GitCode → 临时镜像 → CNB / Gitee / GitHub ===")
    tmp_root = Path(tempfile.mkdtemp(prefix="ttb_sync_", dir=str(HERE / "_release")))
    mirror = tmp_root / "gitcode.git"
    try:
        rc, out = run(["git", "clone", "--mirror", url("gitcode", toks["gitcode"]), str(mirror)])
        print(f"[gitcode mirror] rc={rc} {out.strip()[-200:]}")
        if rc != 0:
            print("[error] GitCode 镜像克隆失败"); return 1
        for key in secondary:
            rc, out = run(no_credential(["git", "push", "--mirror", url(key, toks[key])]), cwd=mirror, timeout=300)
            print(f"[{key}] rc={rc} {out.strip()[-200:]}")
            if rc != 0:
                print(f"[warn] {key} 镜像推送失败，需单独重试")
    finally:
        # 临时镜像清理：能删就删，删不掉就留在 _release/_sync_tmp_archive/
        try:
            shutil.rmtree(mirror, ignore_errors=True)
            tmp_root.rmdir()
        except OSError:
            pass

    # ---- ③ 对账
    if no_verify:
        print("\n[info] --no-verify，跳过对账"); return 0
    print("\n=== phase 3: 五端对账 main/tag SHA ===")
    local_main = run(["git", "rev-parse", "HEAD"])[1].strip()
    # ls-remote 列 annotated tag 时给的是 tag 对象 SHA（不是 commit），
    # 所以本地也取 tag 对象 SHA 来比；否则会误报 DIFF。
    local_tag = run(["git", "rev-parse", f"v{ver}"])[1].strip()
    ok = True
    for key in primary + secondary:
        u = url(key, toks[key])
        rc, out = run(no_credential(["git", "ls-remote", u,
                                     "refs/heads/main", f"refs/tags/v{ver}"]))
        lines = [l for l in out.splitlines() if l.strip()]
        m_sha = next((l.split()[0] for l in lines if "refs/heads/main" in l), "")
        t_sha = next((l.split()[0] for l in lines if f"refs/tags/v{ver}" in l and "^{" not in l), "")
        good = (m_sha == local_main and t_sha == local_tag)
        ok &= good
        print(f"[{key}] main={m_sha[:7]} tag={t_sha[:7]} "
              f"{'OK' if good else 'DIFF (local main=' + local_main[:7] + ' tag=' + local_tag[:7] + ')'}")
    print("\n[result] " + ("五端一致" if ok else "存在不一致，请按上面 DIFF 处理"))
    return 0 if ok else 3


if __name__ == "__main__":
    sys.exit(main())
