# -*- coding: utf-8 -*-
"""回归：独立终端窗口点「终端」不应被销毁/收回（用户反馈「切换终端后关闭」）。"""
import sys, time
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.argv=[sys.argv[0],'--no-probe']; sys.path.insert(0,str(HERE))
import _shots as SH
SH.isolate('tbtermwin_')
import app as A

win=A.ToolboxApp(); win.geometry('1200x760+40+40'); win.deiconify()
def pump(s=0.4):
    end=time.time()+s
    while time.time()<end:
        try: win.update()
        except Exception: return
        time.sleep(0.01)
pump(0.8)

# 1) 打开终端页签
win.open_terminal(); pump(0.5)
key=win._term_cur_key()
assert key in win._term_panes, f'页签没建出来: {win._term_panes.keys()}'
print('[ok] 终端页签已创建', key)

# 2) 拉出成独立窗口
win.term_popout(key); pump(0.5)
assert key in win._term_wins, '独立窗口没建出来'
w=win._term_wins[key]
print('[ok] 独立窗口已拉出', w.winfo_exists())

# 3) 再点「终端」——修复前这里会 term_embed() 把窗口 destroy
win.open_terminal(); pump(0.5)
assert key in win._term_wins, '再点终端后独立窗口被销毁了（BUG 复现）'
assert win._term_wins[key].winfo_exists(), '窗口对象已失效'
print('[ok] 再点终端，独立窗口仍在（不再被销毁）')

# 4) 显式收回才 embed
win.term_embed(w); pump(0.4)
assert key not in win._term_wins and key in win._term_panes, '显式收回失败'
print('[ok] 显式收回页签正常')
try: win.destroy()
except Exception: pass
print('全部通过 4/4')
