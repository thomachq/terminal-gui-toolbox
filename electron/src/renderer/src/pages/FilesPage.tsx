import { useCallback, useEffect, useState } from 'react'
import { ArrowLeft, Download, Edit3, FileText, Folder, FolderPlus, RefreshCw, Trash2, Upload } from 'lucide-react'
import { api } from '../api'
import { DataTable, type Column } from '../components/DataTable'
import { Modal } from '../components/Modal'

type Entry = Record<string, unknown> & { name: string; path: string; is_dir?: boolean; size?: number }
type Props = { sid: string }

export function FilesPage({ sid }: Props) {
  const [path, setPath] = useState('')
  const [rows, setRows] = useState<Entry[]>([])
  const [err, setErr] = useState('')
  const [viewer, setViewer] = useState<{ name: string; text: string } | null>(null)
  const [edit, setEdit] = useState<{ path: string; text: string; newName?: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const qs = sid ? `&session=${sid}` : ''

  const load = useCallback(async (p = path) => {
    setErr('')
    try {
      const r = await api.call<Record<string, unknown>>('GET',
        `/v1/tools/files?path=${encodeURIComponent(p)}${sid ? `&session=${sid}` : ''}`)
      const entries = (r.entries || r.files || r.items || []) as Entry[]
      setRows(Array.isArray(entries) ? entries : [])
      setPath(String(r.path ?? p))
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)) }
  }, [path, sid])

  useEffect(() => { if (sid) load('') }, [sid])  // eslint-disable-line react-hooks/exhaustive-deps

  const enter = (r: Entry) => {
    const p = r.path || (path ? `${path}/${r.name}` : r.name)
    load(p)
  }
  const up = () => {
    const parts = path.split('/').filter(Boolean)
    parts.pop()
    load(parts.join('/'))
  }

  const read = async (r: Entry) => {
    const p = r.path || (path ? `${path}/${r.name}` : r.name)
    try {
      const result = await api.call<{ text?: string; content_b64?: string }>('GET',
        `/v1/tools/files/read?path=${encodeURIComponent(p)}${qs}`)
      setViewer({ name: r.name, text: result.text || (result.content_b64 ? '(二进制文件)' : '') })
    } catch (e) { setErr(String(e)) }
  }

  const remove = async (r: Entry) => {
    const p = r.path || (path ? `${path}/${r.name}` : r.name)
    if (!window.confirm(`删除 ${p}？`)) return
    try {
      await api.call('POST', '/v1/tools/files/remove', { path: p, dir: !!r.is_dir, session: sid })
      load()
    } catch (e) { setErr(String(e)) }
  }

  const saveFile = async () => {
    if (!edit) return
    setBusy(true)
    try {
      if (edit.newName) {
        await api.call('POST', '/v1/tools/files/rename', { path: edit.path, to: edit.newName, session: sid })
      } else {
        await api.call('POST', '/v1/tools/files/write', { path: edit.path, text: edit.text, session: sid })
      }
      setEdit(null); load()
    } catch (e) { setErr(String(e)) } finally { setBusy(false) }
  }

  const cols: Column<Entry>[] = [
    { key: 'name', title: '名称', render: (r) => (
      <span className="flex items-center gap-2 cursor-pointer" onClick={() => r.is_dir ? enter(r) : read(r)}>
        {r.is_dir ? <Folder size={15} style={{ color: 'var(--brand)' }} /> : <FileText size={15} style={{ color: 'var(--text-mute)' }} />}
        <span style={{ color: 'var(--text)' }}>{r.name}</span>
      </span>
    ) },
    { key: 'size', title: '大小', width: 100, render: (r) => r.is_dir ? '—' : `${Number(r.size || 0)} B` },
    { key: 'actions', title: '操作', width: 140, render: (r) => (
      <div className="flex gap-1">
        <button className="tt-btn tt-btn-ghost !px-2 !py-1" onClick={(e) => { e.stopPropagation(); read(r) }} title="查看"><FileText size={13} /></button>
        <button className="tt-btn tt-btn-ghost !px-2 !py-1" onClick={(e) => { e.stopPropagation(); setEdit({ path: r.path || `${path}/${r.name}`, text: '' }) }} title="编辑"><Edit3 size={13} /></button>
        <button className="tt-btn tt-btn-ghost !px-2 !py-1" onClick={(e) => { e.stopPropagation(); remove(r) }} title="删除"><Trash2 size={13} /></button>
      </div>
    ) }
  ]

  return (
    <div className="h-full overflow-auto p-7 space-y-4">
      <div className="flex items-center gap-3">
        <h1 className="text-xl font-semibold" style={{ color: 'var(--text)' }}>文件管理</h1>
        <code className="text-xs px-2 py-1 rounded" style={{ background: 'var(--alt)', color: 'var(--text-dim)' }}>{path || '/'}</code>
        <div className="ml-auto flex gap-2">
          <button className="tt-btn tt-btn-ghost" onClick={up}><ArrowLeft size={14} /> 上级</button>
          <button className="tt-btn tt-btn-ghost" onClick={() => setEdit({ path: `${path}/新目录`, text: '', newName: '' })}><FolderPlus size={14} /> 新建目录</button>
          <button className="tt-btn tt-btn-primary" onClick={() => setEdit({ path: `${path}/新文件`, text: '' })}><Edit3 size={14} /> 新建文件</button>
          <button className="tt-btn tt-btn-ghost" onClick={() => load()}><RefreshCw size={14} /></button>
        </div>
      </div>
      {err && <div className="rounded-xl px-4 py-2 text-sm" style={{ background: 'var(--err-soft)', color: 'var(--err)' }}>{err}</div>}
      <DataTable columns={cols} rows={rows} rowKey={(r) => r.path || r.name}
        searchKeys={['name', 'path']} height={520}
        toolbar={<span className="text-xs" style={{ color: 'var(--text-mute)' }}>SFTP 优先，不可达时命令兜底</span>} />

      {viewer && (
        <Modal title={`查看 · ${viewer.name}`} width={720} onClose={() => setViewer(null)}
          footer={<button className="tt-btn tt-btn-primary" onClick={() => setViewer(null)}>关闭</button>}>
          <pre className="text-xs whitespace-pre-wrap max-h-[50vh] overflow-auto"
            style={{ color: 'var(--text)' }}>{viewer.text}</pre>
        </Modal>
      )}
      {edit && (
        <Modal title={edit.newName !== undefined ? '新建目录' : '编辑文件'} onClose={() => setEdit(null)}
          footer={<>
            <button className="tt-btn tt-btn-ghost" onClick={() => setEdit(null)}>取消</button>
            <button className="tt-btn tt-btn-primary" onClick={saveFile} disabled={busy}>保存</button>
          </>}>
          <label className="block">
            <span className="text-xs" style={{ color: 'var(--text-dim)' }}>路径</span>
            <input value={edit.newName !== undefined ? (edit.newName || '') : edit.path}
              onChange={(e) => setEdit({ ...edit, path: e.target.value, newName: edit.newName !== undefined ? e.target.value : edit.newName })}
              className="tt-input mt-1 w-full" />
          </label>
          {edit.newName === undefined && (
            <label className="block mt-4">
              <span className="text-xs" style={{ color: 'var(--text-dim)' }}>内容</span>
              <textarea value={edit.text} onChange={(e) => setEdit({ ...edit, text: e.target.value })}
                rows={12} className="tt-input mt-1 w-full font-mono" />
            </label>
          )}
        </Modal>
      )}
    </div>
  )
}
