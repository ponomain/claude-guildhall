// `loop` is the subagent's id, '' in the main conversation.
export type Ask = { tool: string; reason: string; command: string; file: string; about: string; loop: string }
export type Pending = Record<string, Ask>
export type Lang = 'en' | 'ru'

declare module 'claude-code' {
  interface PluginState {
    'danger-band': { pending: Pending; lang: Lang }
  }
}
