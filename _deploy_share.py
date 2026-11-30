# -*- coding: utf-8 -*-
"""把当前版本的交付物推到医院共享目录。

用法：python _deploy_share.py [1.0.6] [--verify-hash]
不给版本号就用 _pack_release.py 里的 VER。
默认「大小相同就跳过」（SMB 读几十 MB 算哈希慢）；`--verify-hash` 改成比
SHA-256，用来识破「大小相同但内容不同」—— 2026-11-22 真踩过这个坑。

共享盘是 SMB，`os.replace`（MoveFileEx + REPLACE_EXISTING）在这台 NAS 上
会被拒（WinError 5：拒绝访问），但 `shutil.move` 走 copy+unlink 能成。
所以归档按三级降级：rename → move → copy 留档（原文件删不掉就留着）。

原则：**留档是 bonus，覆盖才是目的**。旧文件挪不动也必须把新文件写进去，
不能像 v1.0.6 那轮一样 `continue` 掉——那次工具包和知识库的旧文件没挪动，
结果两个包整轮都没更新（虽然内容是旧的同版本，但逻辑上就是漏了）。
"""
import hashlib
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DST = Path(r"\\192.168.3.12\Public\软件\AI生成的应用\terminal-gui-toolbox")
OLD = DST / "old"

# 常驻文档（不带版本号、内容随版本演进、同名覆盖）：(仓库内相对路径, 共享目录里的名字)
# 2026-11-22 起把需求及问题管理三件套也纳入 —— 它们回答「用户要什么 / 做到什么
# 程度 / 还欠什么」，和交接说明一样是接手的人必读，不能只活在 git 里。
STAY_DOCS = [
    ("docs/发布链说明.md", "发布链说明.md"),
    ("docs/terminal-gui-toolbox-deb构建说明.md", "terminal-gui-toolbox-deb构建说明.md"),
    ("需求及问题处理清单.md", "需求及问题处理清单.md"),
    ("任务清单.md", "任务清单.md"),
    ("未完成待办.md", "未完成待办.md"),
]


def stay_missing() -> list[str]:
    """常驻文档里仓库侧缺了哪些源文件。

    以前常驻文档缺失只打一行「跳过（本地没有）」，混在几十行输出里没人看见
    （交接说明与 deb 说明因此在共享盘上卡了七个版本）。现在缺一份就整轮拒绝。
    """
    return [name for rel, name in STAY_DOCS if not (ROOT / rel).is_file()]


def ver() -> str:
    if len(sys.argv) > 1:
        return sys.argv[1].lstrip("v")
    src = (ROOT / "_pack_release.py").read_text(encoding="utf-8")
    # _pack_release 的 VER 现在是从 app.py 的 APP_VER 算出来的（v1.0.30 起
    # 不再手抄），两处都试：先认字面量，认不到就从 app.py 直接拿。
    m = re.search(r'^VER\s*=\s*"([^"]+)"', src, re.M)
    if m:
        return m.group(1)
    m = re.search(r'APP_VER\s*=\s*"([\d.]+)"',
                  (ROOT / "app.py").read_text(encoding="utf-8"))
    return m.group(1) if m else ""


def files(v: str) -> list[str]:
    return [
        f"Terminal-GUI-Toolbox-{v}-windows-x64-portable.zip",
        f"Terminal-GUI-Toolbox-Electron-{v}-windows-x64.zip",  # v1.0.41 起正式发版
        "terminal-gui-toolbox工具包.zip",
        "terminal-gui-toolbox项目知识库.zip",
        f"terminal-gui-toolbox-{v}(github).zip",
        "terminal-gui-toolbox项目交接说明.md",
        # deb 构建说明与发布链说明都是通用版（不带版本号），走常驻文档那一段
    ]


def missing(v: str, src_dir: Path) -> list[str]:
    """六个交付件里缺了哪些（抽成函数是为了能脱离网络单测）。

    这些是**交付清单**，不是「有就带上」的附件：少一个就说明这一版没打全，
    此时部署只会把共享盘刷成半新半旧的状态。
    """
    return [n for n in files(v) if not (src_dir / n).is_file()]


def archive(p: Path, name: str) -> None:
    """把旧文件挪进 old/。挪不动不算错，最多少一份留档。

    这个 SMB 共享**不允许删除或覆盖已存在的文件**（unlink / MoveFileEx
    REPLACE_EXISTING 都返回「拒绝访问」），只允许**新建**和**改名到不冲突的名字**。
    所以目标名绝不能撞车：`name` → `name.prev` → `name.r2` → `name.r3` …
    撞了顺延，而不是覆盖 —— v1.0.6 第二轮就是栽在这里（.prev 已存在 → 整个文件写不进去）。
    """
    if not p.is_file():
        return
    cands = [name, name + ".prev"] + [f"{name}.r{i}" for i in range(2, 100)]
    tgt = next((OLD / c for c in cands if not (OLD / c).exists()), None)
    if tgt is None:
        print("  old/ 里同名留档太多，跳过归档")
        return
    for how, fn in (("rename", lambda: p.replace(tgt)),
                    ("move", lambda: shutil.move(str(p), str(tgt)))):
        try:
            fn()
            print(f"  归档 → {tgt.name} ({how})")
            return
        except OSError:
            pass
    try:
        shutil.copyfile(p, tgt)
        print(f"  留档 → {tgt.name}（原文件删不掉，两边都在）")
    except OSError as e:
        print("  留档也失败（不影响交付）:", e)


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def put(src: Path, name: str, verify: bool = False) -> bool:
    """把 src 写到共享目录的 name。

    默认按 size 判「同一份就跳过」（SMB 上读几十 MB 的哈希慢，不值得每次付）。
    `--verify-hash` 时改比 SHA-256 —— 2026-11-22 真踩到：`任务清单.md` 内容改了
    但字节数恰好相同，默认策略把新文件判成「一样」直接跳过，共享盘上留下旧内容。
    那条正是交接说明 §7-7 预警过的坑，现在有开关可以显式规避。
    """
    dst = DST / name
    if dst.is_file() and dst.stat().st_size == src.stat().st_size:
        if not verify:
            print("尺寸一致，跳过覆盖", name)
            return True
        if sha256(dst) == sha256(src):
            print("哈希一致，跳过覆盖", name)
            return True
        print("  尺寸相同但内容不同，强制覆盖", name)
    if dst.is_file():
        archive(dst, name)
        if dst.is_file():
            # 归档没把它挪走 → 现在写进去一定被拒（共享盘不允许覆盖）
            print("  !! 旧文件挪不走，无法写入：", name)
            return False
    try:
        shutil.copyfile(src, dst)
    except PermissionError:
        print("  !! 写入被拒（共享盘不允许覆盖已存在文件）：", name)
        return False
    print("  已写 %-52s %7.1f KB" % (name, dst.stat().st_size / 1024))
    return True


def main() -> int:
    v = ver()
    if not v:
        print("拿不到版本号")
        return 2
    src_dir = ROOT / "_release" / f"v{v}"
    if not src_dir.is_dir():
        print("本地没有这个版本的产物目录：", src_dir)
        return 2
    if not DST.is_dir():
        print("共享目录不可达：", DST)
        return 2

    # 预检：六个交付件一个都不能少。以前是「缺了就跳过」，于是交接说明与 deb
    # 说明在共享盘上从 v1.0.6 卡到 v1.0.12 —— 那行「跳过（本地没有）」混在
    # 几十行输出里，谁也没看见。现在缺一个就整轮拒绝：**半套交付比不交付更糟**，
    # 用户拿到一份旧文档，会以为那就是当前版本的说明。
    miss = missing(v, src_dir)
    if miss:
        print(f"!! 交付不完整（v{v}），缺 {len(miss)} 个文件，拒绝部署：")
        for m in miss:
            print("   -", m)
        print("   先跑 python _pack_release.py 补齐，再来分发。")
        return 2

    smiss = stay_missing()
    if smiss:
        print(f"!! 常驻文档缺 {len(smiss)} 份源文件，拒绝部署：")
        for m in smiss:
            print("   -", m)
        return 2

    OLD.mkdir(exist_ok=True)
    verify = "--verify-hash" in sys.argv

    print(f"→ {DST}   (v{v})" + ("   [--verify-hash]" if verify else ""))
    for name in files(v):
        src = src_dir / name
        if not src.is_file():          # 预检已保证不会走到这
            print("!! 预检漏了，运行时才发现缺文件：", name)
            return 1
        put(src, name, verify)

    # 常驻文档：不代表具体版本，但每次发版都要给最新的一份。
    # 它们不在 _release/v<ver>/ 里（不随版本变化），所以单独从仓库拷。
    for rel, doc in STAY_DOCS:
        src = ROOT / rel
        if not src.is_file():
            print("  !! 缺常驻文档（预检已保证不会走到这）：", doc)
            continue
        put(src, doc, verify)

    # v1.0.35 起源码包名带上版本号；共享盘上那份老的无版本号包已经没用了，
    # 但和它同一目录并存会让人分不清该下哪个 —— 挪进 old/ 归档（共享盘
    # 不允许删除，所以只改名，不 unlink）。
    legacy = DST / "terminal-gui-toolbox(github).zip"
    if legacy.is_file():
        print("  旧命名的源码包，挪进 old/ 归档")
        archive(legacy, legacy.name)

    # deb 说明从 v1.0.35 起改成通用版（deb构建说明.md）。共享盘上同一版本
    # 那份带版本号的副本已经多余，挪进 old/ —— 两份并存会让读者不知道该信哪份。
    legacy_deb = DST / f"terminal-gui-toolbox-deb构建说明-{v}.md"
    if legacy_deb.is_file():
        print("  旧命名的 deb 说明，挪进 old/ 归档")
        archive(legacy_deb, legacy_deb.name)

    # 通用版最初叫 `deb构建说明.md`，用户要求文件名带项目名前缀，统一成
    # `terminal-gui-toolbox-deb构建说明.md`（仍不带版本号）。
    legacy_deb2 = DST / "deb构建说明.md"
    if legacy_deb2.is_file():
        print("  旧命名的通用版 deb 说明，挪进 old/ 归档")
        archive(legacy_deb2, legacy_deb2.name)

    # 复核：逐个比大小，别把「复制了」当成「复制对了」
    bad = [n for n in files(v)
           if not (DST / n).is_file()
           or (DST / n).stat().st_size != (src_dir / n).stat().st_size]
    if bad:
        print("!! 大小不符（这几个没真正落地）：", bad)
        return 1
    if verify:
        # --verify-hash 时连常驻文档一起按 SHA-256 复核：同大小不同内容正是
        # 默认策略的盲区，既然付了哈希的代价，就别只验一半。
        hbad = [name for src, name in
                [(src_dir / n, n) for n in files(v)] +
                [(ROOT / rel, doc) for rel, doc in STAY_DOCS]
                if not (DST / name).is_file() or sha256(DST / name) != sha256(src)]
        if hbad:
            print("!! 哈希不符（这几个内容不对）：", hbad)
            return 1
        print("全部就位（大小 + SHA-256 逐个核对过）")
        return 0
    print("全部就位（大小逐个核对过）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
