import { useMemo, useSyncExternalStore } from 'react'
import { uploadStore } from '../lib/uploads'
import { newestFirst } from '../lib/sort'

export function useBrowserUploads() {
  const items = useSyncExternalStore(uploadStore.subscribe, uploadStore.snapshot, uploadStore.snapshot)
  return useMemo(() => newestFirst(items, (item) => item.createdAt), [items])
}
