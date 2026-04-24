import { ref } from 'vue'

export type ConflictItem = { name: string; relative_path: string; kind: string }

export type ConflictChoice = 'overwrite' | 'cancel' | { renameTo: string }

const visible = ref(false)
const items = ref<ConflictItem[]>([])

let pendingResolve: ((c: ConflictChoice) => void) | null = null

export function useDbtConflictModalState() {
  return { visible, items }
}

/** Gọi từ modal khi user chọn xong */
export function finishConflictChoice(c: ConflictChoice) {
  visible.value = false
  pendingResolve?.(c)
  pendingResolve = null
}

export function requestConflictChoice(conflicts: ConflictItem[]): Promise<ConflictChoice> {
  items.value = conflicts
  visible.value = true
  return new Promise((resolve) => {
    pendingResolve = resolve
  })
}
