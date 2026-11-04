import { describe, expect, it } from 'vitest'
import type { DriveFile } from './api'
import { fileType, playable, sortFiles } from './files'

const file = (name: string, mime = '', kind = 'drive#file') => ({ name, mime_type: mime, kind }) as DriveFile

describe('file types', () => {
  it('detects types by extension, then mime type', () => {
    expect(fileType(file('a.MKV'))).toBe('video')
    expect(fileType(file('x', 'image/png'))).toBe('image')
    expect(fileType(file('dir', '', 'drive#folder'))).toBe('folder')
    expect(fileType(file('seed.torrent'))).toBe('torrent')
  })

  it('only offers in-browser playback for common containers', () => {
    expect(playable(file('movie.mp4'))).toBe('video')
    expect(playable(file('movie.mkv'))).toBeNull()
    expect(playable(file('song.flac'))).toBe('audio')
  })
})

describe('file sorting', () => {
  const files = [
    { ...file('folder', '', 'drive#folder'), size: 0, modified_time: '2026-11-01T00:00:00Z', created_time: '2026-11-01T00:00:00Z' },
    { ...file('file2.txt'), size: 20, modified_time: '2026-11-04T00:00:00Z', created_time: '2026-11-02T00:00:00Z' },
    { ...file('file10.txt'), size: 10, modified_time: '2026-11-03T00:00:00Z', created_time: '2026-11-03T00:00:00Z' },
  ]

  it('defaults to latest modifications first across files and folders', () => {
    expect(sortFiles(files).map((item) => item.name)).toEqual(['file2.txt', 'file10.txt', 'folder'])
    expect(files[0].name).toBe('folder')
  })

  it('keeps manual creation-time sorting and folder priority available', () => {
    const options = { sort_by: 'created_time', sort_order: 'desc', folders_first: true } as const
    expect(sortFiles(files, options).map((item) => item.name)).toEqual(['folder', 'file10.txt', 'file2.txt'])
  })

  it('keeps manual name, size and ascending time sorting available', () => {
    expect(sortFiles(files, { sort_by: 'name', sort_order: 'asc', folders_first: false }).map((item) => item.name))
      .toEqual(['file2.txt', 'file10.txt', 'folder'])
    expect(sortFiles(files, { sort_by: 'size', sort_order: 'desc', folders_first: false }).map((item) => item.size))
      .toEqual([20, 10, 0])
    expect(sortFiles(files, { sort_by: 'modified_time', sort_order: 'asc', folders_first: false }).map((item) => item.name))
      .toEqual(['folder', 'file10.txt', 'file2.txt'])
  })
})
