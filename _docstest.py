# -*- coding: utf-8 -*-
"""交付文档模板化：模板进仓库，打包时代入版本号生成。

为什么要有这个测试：`交接说明` 与 `deb构建说明` 当年是手工放进
`_release/<版本>/` 的，忘了放 -> `add_file()` 静默返回 False ->
`_deploy_share.py` 静默打印「跳过（本地没有）」。共享盘上那两份从
v1.0.6 一直卡到 v1.0.12，**七个版本**没人发现，因为每一环都在「正常返回」。

所以这里的断言重点不是「能不能生成」，而是**生成不出来的时候会不会叫**：
  · 占位符漏替换 -> 必须抛错（不能让 `{{VER}}` 印在交付文档上）
  · 交付清单缺文件 -> `required=True` 必须抛错、部署预检必须报全
  · 知识库里不许出现模板本体（否则两份「交接说明」并排，看的人会懵）

分段：
  1. 模板本体：存在、够长、占位符齐
  2. 渲染结果：文件名、无残留、版本号与日期正确
  3. _fill 规则：能替换、遇未知占位符抛错
  4. add_file 语义：required 缺失必须抛，可选缺失老实返回 False
  5. 部署清单：六项、版本号内联、空目录预检报全
  6. 知识库实测：真打一个包，验里面有两份成品、没有模板本体

不需要窗口，不需要联网。
"""
import os
import re
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ.setdefault("PYTHONIOENCODING", "utf-8")

PASS = FAIL = 0
FAILS: list[str] = []

import _deploy_share as DP  # noqa: E402
import _pack_release as PK  # noqa: E402


def chk(ok, name, extra=""):
    global PASS, FAIL
    if ok:
        PASS += 1
    else:
        FAIL += 1
        FAILS.append(f"{name} {extra}")
    print(("  ok   " if ok else "  FAIL ") + name
          + (f"  [{extra}]" if extra and not ok else ""))


def sec(t):
    print(f"\n-- {t}")


TPL_HAND = PK.DOC_TPL / "模板-项目交接说明.md"
# v1.0.35 起 deb 说明是**通用版**（docs/terminal-gui-toolbox-deb构建说明.md）：不带版本号、不走
# 模板渲染，版本号由执行者从 app.py 的 APP_VER 现读。
DEB = PK.DOC_TPL / "terminal-gui-toolbox-deb构建说明.md"
VER = PK.VER

# 判「还有没有没替换的占位符」只能按占位符的形状判：文档正文里出现花括号
# 本身是合法的（说明语法时会提到），但那不是漏替换。
PH = re.compile(r"\{\{[A-Za-z_]+\}\}")


# ---------------------------------------------------------------- 1
sec("1. 文档本体")
chk(TPL_HAND.is_file() and TPL_HAND.stat().st_size > 3000,
    f"交接模板存在且够长：{TPL_HAND.name}",
    f"{TPL_HAND.stat().st_size if TPL_HAND.is_file() else '缺失'} bytes")
chk(DEB.is_file() and DEB.stat().st_size > 3000,
    f"通用版 deb 说明存在且够长：{DEB.name}",
    f"{DEB.stat().st_size if DEB.is_file() else '缺失'} bytes")

h = TPL_HAND.read_text(encoding="utf-8")
chk("{{VER_V}}" in h, "交接模板用了 {{VER_V}} 占位符")
chk("{{DATE}}" in h, "交接模板用了 {{DATE}} 占位符")
chk("{{VER}}" in h, "交接模板用了 {{VER}} 占位符（文件名/命令示例）")

# 通用版 deb 说明的四条硬约束：不渲染、不写死版本、从源码读、覆盖面够
d = DEB.read_text(encoding="utf-8")
chk(PH.search(d) is None, "通用版 deb 说明里没有任何 {{占位符}}（不走渲染）",
    (PH.search(d).group(0) if PH.search(d) else ""))
chk("APP_VER" in d, "deb 说明要求从 app.py 的 APP_VER 取版本号")
chk("$VER" in d, "deb 说明通篇用 $VER 变量，不写死版本号")
for need in ("debian/control", "debian/rules", "debian/changelog",
             "TB_DATA_DIR", "dpkg-buildpackage", "dpkg-deb -I"):
    chk(need in d, f"通用版 deb 说明覆盖到：{need}")

chk("模板" in h.splitlines()[4] or "模板" in h[:600],
    "交接模板首段说明了「改模板别改产物」")


# ---------------------------------------------------------------- 2
sec("2. 渲染结果")
PK.OUT.mkdir(parents=True, exist_ok=True)
made = PK.render_docs()
chk(len(made) == 1, "render_docs 只产出交接说明（deb 说明改通用版）", str(len(made)))

names = [p.name for p in made]
chk("terminal-gui-toolbox项目交接说明.md" in names, "交接说明文件名固定")
chk(not any("deb构建说明" in n for n in names),
    "不再渲染带版本号的 deb 说明", str(names))

for p in made:
    txt = p.read_text(encoding="utf-8")
    chk(PH.search(txt) is None, f"无占位符残留：{p.name}",
        (PH.search(txt).group(0) if PH.search(txt) else ""))
    chk(VER in txt, f"含当前版本号：{p.name}")

hand_txt = (PK.OUT / "terminal-gui-toolbox项目交接说明.md").read_text(encoding="utf-8")
chk(f"版本：**v{VER}**" in hand_txt, "交接说明头部版本行渲染正确")
from datetime import date as _d  # noqa: E402
chk(_d.today().isoformat() in hand_txt, "交接说明含今天日期")


# ---------------------------------------------------------------- 3
sec("3. _fill 规则")
ctx = {"VER": "9.9.9", "VER_V": "v9.9.9", "DATE": "2030-01-01",
       "DATE_RFC2822": "Tue, 01 Jan 2030 00:00:00 +0800"}
chk(PK._fill("{{VER}}|{{VER_V}}", ctx) == "9.9.9|v9.9.9",
    "_fill 区分 VER 与 VER_V（前缀不能互相吃掉）")
chk(PK._fill("版本 {{VER_V}} 于 {{DATE}}", ctx) == "版本 v9.9.9 于 2030-01-01",
    "_fill 正常替换多个占位符")
chk(PK._fill("无关内容", ctx) == "无关内容", "_fill 无占位符时原样返回")

try:
    PK._fill("漏了 {{BOGUS}} 这个", ctx, "测试.md")
except ValueError as e:
    chk("BOGUS" in str(e), "_fill 遇未知占位符抛 ValueError 并点名")
else:
    chk(False, "_fill 遇未知占位符抛 ValueError 并点名", "没抛")

try:
    PK._fill("{{VER}} 和 {{NOPE}}", ctx, "X.md")
except ValueError:
    chk(True, "_fill 部分替换后仍能查出剩余占位符")
else:
    chk(False, "_fill 部分替换后仍能查出剩余占位符", "没抛")


# ---------------------------------------------------------------- 4
sec("4. add_file 语义")
ghost = PK.OUT / "_不存在的文件_用于测试.txt"
ghost.unlink(missing_ok=True)

with zipfile.ZipFile(PK.OUT / "_addfile_测试.zip", "w") as zf:
    chk(PK.add_file(zf, ghost, "x.txt") is False,
        "可选文件缺失 -> 返回 False 不抛")
    try:
        PK.add_file(zf, ghost, "x.txt", required=True)
    except FileNotFoundError:
        chk(True, "required 文件缺失 -> 抛 FileNotFoundError")
    else:
        chk(False, "required 文件缺失 -> 抛 FileNotFoundError", "没抛")
    tpl_ok = PK.add_file(zf, TPL_HAND, "t.md", required=True)
    chk(tpl_ok is True and "t.md" in zf.namelist(),
        "required 文件存在 -> 写入成功")
(PK.OUT / "_addfile_测试.zip").unlink(missing_ok=True)


# ---------------------------------------------------------------- 5
sec("5. 部署清单与预检")
lst = DP.files("1.0.99")
chk(len(lst) == 6, "交付清单六项（Electron 包 v1.0.41 起纳入；deb 说明转常驻文档）", str(lst))
chk(any("1.0.99" in n for n in lst), "源码包项内联了版本号")
chk(any("-Electron-" in n for n in lst), "Electron 包在清单里")
chk(any(".zip" in n for n in lst) and sum(".zip" in n for n in lst) == 5,
    "五个 zip 包都在清单里（portable / Electron / kit / kb / github）")
chk(not any("deb构建说明" in n for n in lst),
    "清单里不再有版本化的 deb 说明", str(lst))

empty = PK.OUT / "_空目录_预检测试"
empty.mkdir(exist_ok=True)
miss = DP.missing("1.0.99", empty)
chk(len(miss) == 6, "空目录预检报全六项", str(len(miss)))
miss2 = DP.missing("1.0.99", PK.HERE / "docs")   # 有别的文件但没这些包
chk(len(miss2) == 6, "错目录预检同样报全（不会因为有文件就放行）")
empty.rmdir()


# ---------------------------------------------------------------- 6
sec("6. 知识库实测")
kb = PK.make_kb()
with zipfile.ZipFile(kb) as zf:
    nl = zf.namelist()
    base = [n.split("/")[-1] for n in nl]
    chk("terminal-gui-toolbox项目交接说明.md" in nl, "知识库含交接说明成品")
    chk("docs/terminal-gui-toolbox-deb构建说明.md" in nl, "知识库含通用版 deb 说明")
    # 2026-11-22 起：需求及问题管理三件套必须进知识库（问责台账 + 批次 + 欠账）
    for _n in ("需求及问题处理清单.md", "任务清单.md", "未完成待办.md"):
        chk(_n in nl, f"知识库含 {_n}")
    chk(not [n for n in base if n.startswith("模板-")],
        "知识库不含模板本体", str([n for n in base if n.startswith("模板-")][:3]))
    chk(not [n for n in nl if n.endswith("/query") or n == "query"],
        "知识库不含 query 垃圾文件")
    body = zf.read("terminal-gui-toolbox项目交接说明.md").decode("utf-8")
    chk(f"v{VER}" in body.splitlines()[2], "包内交接说明头部版本正确",
        body.splitlines()[2])
    chk(PH.search(body) is None, "包内交接说明无占位符残留")


# ---------------------------------------------------------------- 7
sec("7. 常驻文档（2026-11-22 起五份）")
chk(len(DP.STAY_DOCS) == 5, "常驻文档五项（发布链 / deb 说明 / 三件套）",
    str(len(DP.STAY_DOCS)))
chk(DP.stay_missing() == [], "仓库侧常驻文档源文件齐全", str(DP.stay_missing()))
_rels = [rel for rel, _ in DP.STAY_DOCS]
chk(all((PK.HERE / r).is_file() for r in _rels), "STAY_DOCS 里的路径都真实存在",
    str([r for r in _rels if not (PK.HERE / r).is_file()]))

# 看板不许过期：正文改了没重跑 _issueboard.py，发版闸门会拦
import subprocess  # noqa: E402
_rc = subprocess.run([sys.executable, str(PK.HERE / "_issueboard.py"), "--check"],
                     capture_output=True, text=True,
                     encoding="utf-8", errors="replace").returncode
chk(_rc == 0, "需求清单看板未过期（_issueboard.py --check）", f"rc={_rc}")


# ---------------------------------------------------------------- 8
sec("8. put() 的同大小不同内容（R-008 / 交接说明 §7-7）")
import shutil as _sh  # noqa: E402
import tempfile as _tf  # noqa: E402

_tmp = Path(_tf.mkdtemp(prefix="_puttest_"))
_src = _tmp / "a.md"
_src.write_text("aaa", encoding="utf-8")
_dp = _tmp / "dp"
_dp.mkdir()
_old_dst, _old_old = DP.DST, DP.OLD
DP.DST, DP.OLD = _dp, _dp / "old"
DP.OLD.mkdir()
try:
    chk(DP.put(_src, "同.md") is True, "首次写入成功")
    chk(DP.put(_src, "同.md", verify=True) is True
        and not (DP.OLD / "同.md").exists(), "哈希一致 -> 跳过且不归档")

    _src2 = _tmp / "b.md"
    _src2.write_text("bbb", encoding="utf-8")      # 同长度、不同内容
    chk(_src.stat().st_size == _src2.stat().st_size, "构造出「同大小不同内容」")
    chk(DP.put(_src2, "同.md") is True
        and (_dp / "同.md").read_text(encoding="utf-8") == "aaa",
        "默认策略确实会漏（盲区可复现，不是猜的）")
    chk(DP.put(_src2, "同.md", verify=True) is True
        and (_dp / "同.md").read_text(encoding="utf-8") == "bbb",
        "--verify-hash 能识破并覆盖")
    chk((DP.OLD / "同.md").is_file(), "被替换的旧件进 old/ 归档")
finally:
    DP.DST, DP.OLD = _old_dst, _old_old
    _sh.rmtree(_tmp, ignore_errors=True)


# ---------------------------------------------------------------- 9
sec("9. 新增自测脚本都在位")
# 这些脚本是「能力判定 / 视觉通道 / 真机串口」的唯一回归手段，
# 被误删或改名都不会有人发现 —— 所以让文档闸门盯一眼。
for _name in ("_capstest.py", "_visiontest.py", "_visiontry.py",
              "_comrealcheck.py", "_modeltest.py", "_docktest.py"):
    chk((HERE / _name).is_file(), _name, "仓库根")

chk("core.vision" in (HERE / "toolbox.spec").read_text(encoding="utf-8"),
    "toolbox.spec 里登记了 core.vision（否则打包后视觉通道会 import 失败）")
chk("core.modelsync" in (HERE / "toolbox.spec").read_text(encoding="utf-8"),
    "toolbox.spec 里登记了 core.modelsync")
# R-006：死代码删掉了，活着的控件搬到了 ui/，spec 里不能还引用已删模块
_spec = (HERE / "toolbox.spec").read_text(encoding="utf-8")
chk(not (HERE / "pages" / "ai_page.py").exists(), "pages/ai_page.py 已删（AiPage 死代码）")
chk((HERE / "ui" / "skillwidgets.py").is_file(), "ui/skillwidgets.py 在位（SkillPanel/SkillDialog）")
chk("pages.ai_page" not in _spec, "toolbox.spec 不再引用已删模块")
chk("ui.skillwidgets" in _spec, "toolbox.spec 登记了 ui.skillwidgets")
chk("core.proxycheck" in _spec, "toolbox.spec 登记了 core.proxycheck（运行时 import）")
chk((HERE / "_runall.py").is_file(), "_runall.py 在（统一自测运行器）")
chk((HERE / "_proxychaintest.py").is_file(), "_proxychaintest.py 在（代理链验证）")
chk((HERE / "_vcomtest.py").is_file(), "_vcomtest.py 在（虚拟 console 设备）")


print(f"\n{'=' * 52}")
print(f"通过 {PASS}，失败 {FAIL}")
if FAILS:
    print("失败项：")
    for f in FAILS:
        print("  -", f)
sys.exit(1 if FAIL else 0)
