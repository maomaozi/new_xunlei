import { describe, expect, it } from 'vitest'
import { newestFirst } from './sort'

describe('newestFirst', () => {
  it('merges loaded pages in time order without changing the cached pages', () => {
    const pages = [
      [{ id: 'old', time: '2026-11-01T00:00:00Z' }, { id: 'new', time: '2026-11-04T00:00:00Z' }],
      [{ id: 'middle', time: '2026-11-02T00:00:00Z' }],
    ]
    const items = pages.flat()
    expect(newestFirst(items, (item) => item.time).map((item) => item.id)).toEqual(['new', 'middle', 'old'])
    expect(items.map((item) => item.id)).toEqual(['old', 'new', 'middle'])
    expect(pages[0].map((item) => item.id)).toEqual(['old', 'new'])
  })

  it('compares actual instants across time zones and timestamp precision', () => {
    const times = ['2026-11-04T08:30:00+08:00', '2026-11-04T01:00:00Z', '2026-11-04T01:00:00.500Z']
    expect(newestFirst(times, (time) => time)).toEqual([times[2], times[1], times[0]])
  })

  it('puts missing and invalid times last and preserves the order of ties', () => {
    const times = ['', 'invalid', '2026-11-04T00:00:00Z', undefined, '2026-11-04T08:00:00+08:00']
    expect(newestFirst(times, (time) => time)).toEqual([times[2], times[4], '', 'invalid', undefined])
    expect(newestFirst([], () => '')).toEqual([])
  })

  it('orders browser upload creation times independently of queue order', () => {
    const uploads = [{ createdAt: 100 }, { createdAt: 300 }, { createdAt: 200 }]
    expect(newestFirst(uploads, (item) => item.createdAt)).toEqual([uploads[1], uploads[2], uploads[0]])
    expect(uploads[0].createdAt).toBe(100)
  })
})
