import { useCallback, useEffect, useState } from 'react'
import {
  ArrowLeft, Download, Edit3, FileText, Folder, FolderPlus, Pencil,
  RefreshCw, Trash2, Upload, X
} from 'lucide-react'
import { api } from '../api'
import { DataTable, type Column } from '../components/DataTable'
import { Modal } from '../components/Modal'

type Entry = Record<string, unknown> & {
  name: string; path: string; is_dir?: boolean; size?: number
  modified?: string; mode?: string
}
type Props = { sid: string }
type Pane = 'device' | 'local' | 'both'

/** 经典版 files_page：设备 / 本机 / 双栏 + 传输队列 + 名称/大小/修改时间/权限。 */
export function FilesPage({ sid }: Props) {
  const [pane, setPane] = useState<Pane>('device')
  const [devPath, setDevPath] = useState('')
  const [localPath, setLocalPath] = useState('')
  const [devRows, setDevRows] = useState<Entry[]>([])
  const [localRows, setLocalRows] = useState<Entry[]>([])
  const [err, setErr] = useState('')
  const [viewer, setViewer] = useState<{ name: string; text: string; session?: string } | null>(null)
  const [edit, setEdit] = useState<{ path: string; text: string; session?: string; newName?: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const [transfers, setTransfers] = useState<{ name: string; dir: 'up' | 'down'; pct: number }[]>([])
  const [newName, setNewName] = useState<{ local: boolean; dir: boolean } | null>(null)

  const loadPane = useCallback(async (which: 'dev' | 'local', p: string) => {
    setErr('')
    try {
      const session = which === 'dev' ? sid : ''
      const r = await api.call<Record<string, unknown>>('GET',
        `/v1/tools/files?path=${encodeURIComponent(p)}${session ? `&session=${session}` : ''}`)
      const entries = (r.entries || r.files || r.items || []) as Entry[]
      const list = Array.isArray(entries) ? entries : []
      if (which === 'dev') { setDevRows(list); setDevPath(String(r.path ?? p)) }
      else { setLocalRows(list); setLocalPath(String(r.path ?? p)) }
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)) }
  }, [sid])

  useEffect(() => {
    if (sid) loadPane('dev', '')
    loadPane('local', '').catch(() => {})
  }, [sid]) // eslint-disable-line react-hooks/exhaustive-deps

  const enter = (which: 'dev' | 'local', r: Entry) => {
    const base = which === 'dev' ? devPath : localPath
    loadPane(which, r.path || (base ? `${base}/${r.name}` : r.name))
  }
  const up = (which: 'dev' | 'local') => {
    const p = which === 'dev' ? devPath : localPath
    const parts = p.split('/').filter(Boolean); parts.pop()
    loadPane(which, parts.join('/'))
  }
  const read = async (which: 'dev' | 'local', r: Entry) => {
    const base = which === 'dev' ? devPath : localPath
    const p = r.path || (base ? `${base}/${r.name}` : r.name)
    const session = which === 'dev' ? sid : ''
    try {
      const result = await api.call<{ text?: string; content_b64?: string }>('GET',
        `/v1/tools/files/read?path=${encodeURIComponent(p)}${session ? `&session=${session}` : ''}`)
      setViewer({ name: r.name, session, text: result.text || (result.content_b64 ? '(二进制文件)' : '') })
    } catch (e) { setErr(String(e)) }
  }
  const remove = async (which: 'dev' | 'local', r: Entry) => {
    if (!window.confirm(`删除「${r.name}」？`)) return
    const base = which === 'dev' ? devPath : localPath
    const p = r.path || (base ? `${base}/${r.name}` : r.name)
    const session = which === 'dev' ? sid : ''
    try {
      await api.call('DELETE', `/v1/tools/files/remove?path=${encodeURIComponent(p)}${session ? `&session=${session}` : ''}`)
      loadPane(which, base)
    } catch (e) { setErr(String(e)) }
  }
  const transfer = async (name: string, dir: 'up' | 'down', from: string, session?: string) => {
    const rec = { name, dir, pct: 10 }
    setTransfers((ts) => [...ts, rec])
    try {
      await api.call('POST', '/v1/tools/files/transfer', dir === 'up'
        ? { from, to: `/tmp/${name}`, session: sid }
        : { from, to: `./${name}`, session })
      setTransfers((ts) => ts.map((t) => t === rec ? { ...t, pct: 100 } : t))
      setTimeout(() => setTransfers((ts) => ts.filter((t) => t !== rec)), 1500)
    } catch (e) {
      setErr(String(e))
      setTransfers((ts) => ts.filter((t) => t !== rec))
    }
  }
  const create = async () => {
    if (!newName) return
    const which = newName.local ? 'local' : 'dev'
    const base = which === 'local' ? localPath : devPath
    const p = base ? `${base}/${edit?.newName || 'new'}` : (edit?.newName || 'new')
    const session = which === 'dev' ? sid : ''
    try {
      if (newName.dir) await api.call('POST', '/v1/tools/files/mkdir', { path: p, session })
      else await api.call('POST', '/v1/tools/files/write', { path: p, text: '', session })
      setNewName(null); setEdit(null); loadPane(which, base)
    } catch (e) { setErr(String(e)) }
  }

  const cols = (which: 'dev' | 'local'): Column<Entry>[] => [
    { key: 'name', title: '名称', width: 220, render: (r) => (
      <span className="flex items-center gap-1 cursor-pointer" onClick={() => enter(which, r)}>
        {r.is_dir ? <Folder size={13} style={{ color: 'var(--brand)' }} /> : <FileText size={13} />}
        <span style={{ color: 'var(--text)' }}>{r.name}</span>
      </span>
    ) },
    { key: 'size', title: '大小', width: 90, render: (r) => String(r.size ?? '—') },
    { key: 'modified', title: '修改时间', width: 150, render: (r) => String(r.modified || '—') },
    { key: 'mode', title: '权限', width: 90, render: (r) => String(r.mode || '—') },
    { key: 'actions', title: '操作', width: 150, render: (r) => (
      <div className="flex gap-1">
        <button className="tt-btn tt-btn-ghost !px-1 !py-0.5" title="查看" onClick={() => read(which, r)}><FileText size={12} /></button>
        <button className="tt-btn tt-btn-ghost !px-1 !py-0.5" title="重命名" onClick={() => setEdit({ path: r.path, text: '', session: which === 'dev' ? sid : '', newName: r.name })}><Pencil size={12} /></button>
        <button className="tt-btn tt-btn-ghost !px-1 !py-0.5" title={which === 'dev' ? '下载' : '上传'} onClick={() => {
          const base = which === 'dev' ? devPath : localPath
          const p = r.path || `${base}/${r.name}`
          if (which === 'dev') transfer(r.name, 'down', p, sid)
          else transfer(r.name, 'up', p)
        }}>{which === 'dev' ? <Download size={12} /> : <Upload size={12} />}</button>
        <button className="tt-btn tt-btn-ghost !px-1 !py-0.5" title="删除" onClick={() => remove(which, r)}><Trash2 size={12} /></button>
      </div>
    ) }
  ]

  const paneView = (which: 'dev' | 'local') => {
    const p = which === 'dev' ? devPath : localPath
    const rows = which === 'dev' ? devRows : localRows
    return (
      <div className="tt-card p-3 flex-1 min-w-0">
        <div className="flex items-center gap-2 mb-2">
          <span className="text-xs font-semibold" style={{ color: 'var(--text)' }}>{which === 'dev' ? '设备（远程）' : '本机（本地）'}</span>
          <span className="text-[10px] px-1.5 py-0.5 rounded" style={{ background: which === 'dev' && sid ? 'var(--ok-soft)' : 'var(--alt)', color: which === 'dev' && sid ? 'var(--ok)' : 'var(--text-mute)' }}>
            {which === 'dev' ? (sid ? '已连接' : '未连接') : '本机'}
          </span>
        </div>
        <div className="flex items-center gap-1 mb-2">
          <button className="tt-btn tt-btn-ghost !px-1 !py-0.5" title="上级" onClick={() => up(which)}><ArrowLeft size={13} /></button>
          <input value={p} onChange={(e) => { if (which === 'dev') setDevPath(e.target.value); else setLocalPath(e.target.value) }}
            onKeyDown={(e) => { if (e.key === 'Enter') loadPane(which, (e.target as HTMLInputElement).value) }}
            className="tt-input !text-xs flex-1" placeholder="路径" />
          <button className="tt-btn tt-btn-ghost !px-1 !py-0.5" title="刷新" onClick={() => loadPane(which, p)}><RefreshCw size={13} /></button>
          <button className="tt-btn tt-btn-ghost !px-1 !py-0.5" title="新建目录" onClick={() => { setEdit({ path: '', text: '', newName: '' }); setNewName({ local: which === 'local', dir: true }) }}><FolderPlus size={13} /></button>
          <button className="tt-btn tt-btn-ghost !px-1 !py-0.5" title="新建文件" onClick={() => { setEdit({ path: '', text: '', newName: '' }); setNewName({ local: which === 'local', dir: false }) }}><FileText size={13} /></button>
        </div>
        <DataTable columns={cols(which)} rows={rows} rowKey={(r) => r.path || r.name} searchKeys={['name']} height={360} />
      </div>
    )
  }

  return (
    <div className="h-full overflow-auto p-6 space-y-4">
      <div className="flex items-center gap-2">
        <h1 className="text-xl font-semibold" style={{ color: 'var(--text)' }}>文件管理</h1>
        <div className="ml-auto flex gap-2">
          <button className="tt-btn tt-btn-ghost !text-xs" onClick={() => localPath && transfer(localPath.split('/').pop() || '', 'up', localPath)}><Upload size={13} /> 上传</button>
          <button className="tt-btn tt-btn-ghost !text-xs" onClick={() => devPath && transfer(devPath.split('/').pop() || '', 'down', devPath, sid)}><Download size={13} /> 下载</button>
          <button className="tt-btn tt-btn-secondary !text-xs" onClick={() => setErr('WinSCP 需在系统里安装后从外部打开；这里用内置传输。')}>WinSCP</button>
          <button className="tt-btn tt-btn-ghost !text-xs" onClick={() => setTransfers([])} disabled={!transfers.length}>取消</button>
        </div>
      </div>
      {err && <div className="rounded-xl px-4 py-2 text-sm" style={{ background: 'var(--err-soft)', color: 'var(--err)' }}>{err}</div>}
      {transfers.length > 0 && (
        <div className="tt-card p-3 space-y-1">
          {transfers.map((t, i) => (
            <div key={i} className="flex items-center gap-2 text-xs">
              <span>{t.dir === 'up' ? '上传' : '下载'}</span><span className="flex-1">{t.name}</span>
              <div className="w-32 h-1.5 rounded-full" style={{ background: 'var(--alt)' }}>
                <div className="h-1.5 rounded-full" style={{ width: `${t.pct}%`, background: 'var(--brand)' }} />
              </div>
              <button onClick={() => setTransfers((ts) => ts.filter((_, j) => j !== i))}><X size={12} /></button>
            </div>
          ))}
        </div>
      )}
      <div className="flex gap-1" style={{ borderBottom: '1px solid var(--border)' }}>
        {([['device', '设备'], ['local', '本机'], ['both', '双栏']] as [Pane, string][]).map(([k, label]) => (
          <button key={k} className="px-3 py-2 text-sm" onClick={() => setPane(k)}
            style={pane === k ? { color: 'var(--brand-deep)', borderBottom: '2px solid var(--brand)' } : { color: 'var(--text-dim)' }}>{label}</button>
        ))}
      </div>
      <div className={`flex gap-4 ${pane === 'both' ? '' : 'block'}`}>
        {(pane === 'device' || pane === 'both') && paneView('dev')}
        {(pane === 'local' || pane === 'both') && paneView('local')}
      </div>

      {viewer && <Modal title={viewer.name} width={760} onClose={() => setViewer(null)}
        footer={<button className="tt-btn tt-btn-ghost" onClick={() => setViewer(null)}>关闭</button>}>
        <pre className="text-xs whitespace-pre-wrap max-h-[420px] overflow-auto">{viewer.text}</pre>
      </Modal>}
      {edit && <Modal title="重命名 / 新建" width={480} onClose={() => { setEdit(null); setNewName(null) }}
        footer={<><button className="tt-btn tt-btn-ghost" onClick={() => { setEdit(null); setNewName(null) }}>取消</button>
          <button className="tt-btn tt-btn-primary" onClick={newName ? create : async () => {
            try {
              await api.call('POST', '/v1/tools/files/rename', { path: edit.path, name: edit.newName, session: edit.session })
              setEdit(null); loadPane(edit.session ? 'dev' : 'local', edit.session ? devPath : localPath)
            } catch (e) { setErr(String(e)) }
          }}>确定</button></>}>
        <input value={edit.newName || ''} onChange={(e) => setEdit({ ...edit, newName: e.target.value })} className="tt-input w-full !text-xs" placeholder="名称" />
      </Modal>}
    </div>
  )
}
