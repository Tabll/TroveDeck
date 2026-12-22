import type { InjectionKey } from 'vue'

export const fieldKey: InjectionKey<{ labelId: string; controlId: string }> = Symbol('field')
export const popoverKey: InjectionKey<string[]> = Symbol('popover-chain')
