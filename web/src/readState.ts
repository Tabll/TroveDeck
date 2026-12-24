import { tr } from './i18n.ts'
import { onScopeDispose, reactive } from 'vue'

export interface ReadState {
  pending: boolean
  ready: boolean
  quiet: boolean
  error: string
}

export function useReadState() {
  const state = reactive<ReadState>({ pending: false, ready: false, quiet: false, error: '' })
  let generation = 0
  onScopeDispose(() => { generation++ })

  async function run<T>(read: () => Promise<T>, commit: (value: T) => void, quiet = false) {
    const current = ++generation
    state.pending = true
    state.quiet = quiet && state.ready && !state.error
    state.error = ''
    try {
      const value = await read()
      if (current !== generation) return false
      commit(value)
      state.ready = true
      return true
    } catch (error: unknown) {
      if (current !== generation) return false
      const message = error instanceof Error ? error.message : ''
      state.error = message === 'Failed to fetch'
        ? tr('网络未连接，请恢复连接后重试。')
        : message || tr('暂时无法读取数据，请稍后重试。')
      return false
    } finally {
      if (current === generation) state.pending = false
    }
  }
  return { state, run }
}
