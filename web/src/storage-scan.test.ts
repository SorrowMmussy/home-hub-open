// Browser storage is shared by everyone who uses this device, so modules must use the SDK's
// `userStorage()` (keys carry the person's id). This scan finds raw `localStorage`,
// `sessionStorage` and `indexedDB` in every module UI and in the core web code. Each hit's file
// must be in web/storage-allowlist.json; an entry whose file has no hit fails too, so the list only
// ever shrinks. A module folder that is not checked out is skipped.
import { existsSync, readFileSync, readdirSync, statSync } from 'node:fs'
import { join, relative, sep } from 'node:path'
import { describe, expect, it } from 'vitest'

const web = process.cwd()
const repo = join(web, '..')
const PATTERN = /\b(localStorage|sessionStorage|indexedDB)\b/

type Entry = { file: string; reason: string }
const allowlist = JSON.parse(readFileSync(join(web, 'storage-allowlist.json'), 'utf8')) as {
  stays: Entry[]
  to_remove: Entry[]
}
const entries = [...allowlist.stays, ...allowlist.to_remove]

function skipped(path: string): boolean {
  const name = path.split(sep).at(-1)!
  return /\.test\./.test(name) || name === 'vitest.setup.ts' || path.split(sep).includes('demo') || path.split(sep).includes('node_modules')
}

function walk(dir: string, out: string[] = []): string[] {
  if (!existsSync(dir)) return out
  for (const name of readdirSync(dir)) {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) {
      if (name !== 'node_modules' && name !== 'demo') walk(path, out)
    } else if (/\.(ts|tsx)$/.test(name) && !skipped(path)) {
      out.push(path)
    }
  }
  return out
}

/** Lines that are not comments and name a browser store. */
function hits(path: string): number[] {
  const lines = readFileSync(path, 'utf8').split('\n')
  return lines.flatMap((line, i) => {
    const code = line.trim()
    if (code.startsWith('//') || code.startsWith('/*') || code.startsWith('*')) return []
    return PATTERN.test(code) ? [i + 1] : []
  })
}

const featuresDir = join(repo, 'features')
const moduleUis = existsSync(featuresDir)
  ? readdirSync(featuresDir)
      .map((name) => join(featuresDir, name, 'ui'))
      .filter((dir) => existsSync(dir))
  : []
const files = [...moduleUis, join(web, 'src'), join(web, 'sdk', 'src')].flatMap((dir) => walk(dir))
const found = new Map(
  files.flatMap((path) => {
    const lines = hits(path)
    return lines.length ? [[relative(repo, path).split(sep).join('/'), lines] as const] : []
  }),
)

/** An entry counts only when its folder is here (a module that is not checked out is skipped). */
const checkedOut = (file: string) => {
  const parts = file.split('/')
  return parts[0] !== 'features' || existsSync(join(repo, 'features', parts[1]!, 'ui'))
}

describe('storage scan', () => {
  it('finds files to check', () => {
    expect(files.length).toBeGreaterThan(10)
  })

  it('every raw browser storage use is in the allow-list', () => {
    const allowed = new Set(entries.map((e) => e.file))
    const unlisted = [...found].filter(([file]) => !allowed.has(file)).map(([file, lines]) => `${file}:${lines.join(',')}`)
    expect(unlisted, 'Use userStorage() from @homehub/sdk instead').toEqual([])
  })

  it('every allow-list entry still has a hit (remove entries that are fixed)', () => {
    const stale = entries.filter((e) => checkedOut(e.file) && !found.has(e.file)).map((e) => e.file)
    expect(stale).toEqual([])
  })

  it('every entry has a reason and appears once', () => {
    for (const e of entries) expect(e.reason.trim(), e.file).not.toBe('')
    expect(new Set(entries.map((e) => e.file)).size).toBe(entries.length)
  })
})
