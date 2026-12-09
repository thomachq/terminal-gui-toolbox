import { contextBridge, ipcRenderer } from 'electron'

type Config = { ok: boolean; port: number; token: string; error?: string }

contextBridge.exposeInMainWorld('ttb', {
  config: (): Promise<Config> => ipcRenderer.invoke('ttb:config'),
  openClassic: (page?: string): Promise<{ ok: boolean; error?: string }> =>
    ipcRenderer.invoke('ttb:open-classic', page),
  uiState: (): Promise<{ ui?: string; page?: string; active_sid?: string }> =>
    ipcRenderer.invoke('ttb:ui-state'),
  savePage: (page: string): Promise<void> => ipcRenderer.invoke('ttb:save-page', page),
  trayState: (state: string): Promise<void> => ipcRenderer.invoke('ttb:tray-state', state),
  settingsGet: (): Promise<{ startup_ui: string }> => ipcRenderer.invoke('ttb:settings-get'),
  settingsSet: (patch: { startup_ui: string }): Promise<{ ok: boolean; startup_ui?: string; error?: string }> =>
    ipcRenderer.invoke('ttb:settings-set', patch),
  onMenu: (fn: (action: string) => void): void => {
    ipcRenderer.on('ttb:menu', (_e, action) => fn(String(action)))
  }
})
