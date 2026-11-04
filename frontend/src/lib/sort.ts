type TimeValue = string | number | null | undefined

function timestamp(value: TimeValue): number {
  const parsed = typeof value === 'number' ? value : Date.parse(value ?? '')
  return Number.isFinite(parsed) ? parsed : Number.NEGATIVE_INFINITY
}

export function compareTime(a: TimeValue, b: TimeValue): number {
  const left = timestamp(a)
  const right = timestamp(b)
  return left === right ? 0 : left > right ? 1 : -1
}

/** Sort a copy so query caches and upload scheduling keep their original order. */
export function newestFirst<T>(items: readonly T[], time: (item: T) => TimeValue): T[] {
  return [...items].sort((a, b) => compareTime(time(b), time(a)))
}
