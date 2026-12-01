import { contextBridge, ipcRenderer } from 'electron'

type Config = { ok: boolean; port: number; token: string; error?: string }

contextBridge.exposeInMainWorld('ttb', {
  config: (): Promise<Config> => ipcRenderer.invoke('ttb:config'),
  openClassic: (page?: string): Promise<{ ok: boolean; error?: string }> =>
    ipcRenderer.invoke('ttb:open-classic', page),
  uiState: (): Promise<{ ui?: string; page?: string }> =>
    ipcRenderer.invoke('ttb:ui-state'),
  onMenu: (fn: (action: string) => void): void => {
    ipcRenderer.on('ttb:menu', (_e, action) => fn(String(action)))
  }
})
