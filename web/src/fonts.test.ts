// @vitest-environment node
import { existsSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { brotliDecompressSync } from 'node:zlib'
import { describe, expect, it } from 'vitest'

/**
 * The font files `index.css` and `index.html` name, and the faces of 'Funnel Sans Variable':
 * 400 to 700 are hinted static files (scripts/build-fonts.py), every other weight
 * comes from the two variable files.
 */
const web = process.cwd()
const css = readFileSync(join(web, 'src', 'index.css'), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '')
const html = readFileSync(join(web, 'index.html'), 'utf8').replace(/<!--[\s\S]*?-->/g, '')

interface Face {
  family: string
  weight: string
  file: string
  format: string
  display: string
  range: string
}

const faces: Face[] = [...css.matchAll(/@font-face\s*\{([^}]*)\}/g)]
  .map(([, body]) => {
    const get = (prop: string) => body!.match(new RegExp(`${prop}:\\s*([^;]+);`))?.[1]?.trim() ?? ''
    const src = get('src').match(/url\('\/fonts\/([^']+)'\)\s*format\('([^']+)'\)/)
    return {
      family: get('font-family'),
      weight: get('font-weight'),
      file: src?.[1] ?? '',
      format: src?.[2] ?? '',
      display: get('font-display'),
      range: get('unicode-range'),
    }
  })
  .filter((face) => face.family === "'Funnel Sans Variable'")

/** The code points of a unicode-range value. */
function codePoints(range: string): Set<number> {
  const set = new Set<number>()
  for (const part of range.split(',')) {
    const [from, to] = part.trim().slice(2).split('-')
    const end = parseInt(to ?? from!, 16)
    for (let cp = parseInt(from!, 16); cp <= end; cp++) set.add(cp)
  }
  return set
}

/**
 * The `gasp` ranges of a WOFF2 file as [max ppem, behaviour] pairs. WOFF2: a 48-byte header, a table
 * directory, then one Brotli stream of every table in directory order. `gasp` is never transformed, so
 * it starts at the sum of the stored lengths of the tables before it.
 */
function gaspRanges(file: string): { version: number; ranges: [number, number][] } {
  const woff2 = readFileSync(join(web, 'public', 'fonts', file))
  expect(woff2.toString('latin1', 0, 4)).toBe('wOF2')
  let at = 48
  const base128 = () => {
    let value = 0
    for (let i = 0; i < 5; i++) {
      const byte = woff2[at++]!
      value = value * 128 + (byte & 0x7f)
      if (!(byte & 0x80)) return value
    }
    throw new Error('bad UIntBase128')
  }
  const KNOWN: Record<number, string> = { 10: 'glyf', 11: 'loca', 17: 'gasp' } // the ones this needs
  const tables: { tag: string; length: number }[] = []
  for (let n = woff2.readUInt16BE(12); n > 0; n--) {
    const flags = woff2[at++]!
    let tag = KNOWN[flags & 0x3f] ?? '?'
    if ((flags & 0x3f) === 63) {
      tag = woff2.toString('latin1', at, at + 4)
      at += 4
    }
    const version = flags >> 6
    const origLength = base128()
    // glyf and loca are transformed unless version 3; any other table is transformed unless version 0.
    const transformed = tag === 'glyf' || tag === 'loca' ? version !== 3 : version !== 0
    tables.push({ tag, length: transformed ? base128() : origLength })
  }
  const data = brotliDecompressSync(woff2.subarray(at, at + woff2.readUInt32BE(20)))
  const index = tables.findIndex((table) => table.tag === 'gasp')
  expect(index, `${file} has a gasp table`).toBeGreaterThanOrEqual(0)
  const gasp = tables.slice(0, index).reduce((sum, table) => sum + table.length, 0)
  const ranges: [number, number][] = []
  for (let i = 0; i < data.readUInt16BE(gasp + 2); i++) {
    ranges.push([data.readUInt16BE(gasp + 4 + 4 * i), data.readUInt16BE(gasp + 6 + 4 * i)])
  }
  return { version: data.readUInt16BE(gasp), ranges }
}

const VARIABLE = ['funnel-sans-latin-wght-normal.woff2', 'funnel-sans-latin-ext-wght-normal.woff2']

describe('fonts', () => {
  it('every font file index.css and index.html name is in public/fonts', () => {
    const named = [...`${css}\n${html}`.matchAll(/\/fonts\/([\w.-]+\.woff2)/g)].map((m) => m[1]!)
    expect(named.length).toBeGreaterThan(0)
    for (const file of new Set(named)) expect(existsSync(join(web, 'public', 'fonts', file)), file).toBe(true)
  })

  it('400, 500, 600 and 700 are the hinted static files, over both variable ranges together', () => {
    const variableRange = new Set(
      faces.filter((face) => VARIABLE.includes(face.file)).flatMap((face) => [...codePoints(face.range)]),
    )
    const statics = faces.filter((face) => face.file.startsWith('funnel-sans-hinted-'))
    expect(statics.map((face) => face.weight)).toEqual(['400', '500', '600', '700'])
    for (const face of statics) {
      expect(face.file).toBe(`funnel-sans-hinted-${face.weight}.woff2`)
      expect(face.format).toBe('woff2')
      expect(face.display).toBe('swap')
      expect(codePoints(face.range)).toEqual(variableRange)
    }
  })

  it('each variable file draws 300 to 399 and 701 to 800, over its own range', () => {
    for (const file of VARIABLE) {
      const own = faces.filter((face) => face.file === file)
      expect(own.map((face) => face.weight).sort()).toEqual(['300 399', '701 800'])
      expect(new Set(own.map((face) => face.range)).size).toBe(1)
      for (const face of own) {
        expect(face.format).toBe('woff2-variations')
        expect(face.display).toBe('swap')
      }
    }
    expect(faces).toHaveLength(8)
  })

  it('gasp: 400 and 500 hinted up to 13, at 15 to 17 and at 21 to 26 ppem; 600 and 700 up to 26', () => {
    // 0x000F grid-fit and smooth, 0x000A smooth only. 400 and 500 (one table) stay unhinted at 14 and 18 to 20:
    // the hints make both worse at 14, cost 500 its i-dot at 18.5 to 19.5 and make 400 worse at 20. None from 27.
    const regular: [number, number][] = [
      [13, 0x000f],
      [14, 0x000a],
      [17, 0x000f],
      [20, 0x000a],
      [26, 0x000f],
      [65535, 0x000a],
    ]
    const bold: [number, number][] = [
      [26, 0x000f],
      [65535, 0x000a],
    ]
    for (const [weight, ranges] of [
      [400, regular],
      [500, regular],
      [600, bold],
      [700, bold],
    ] as const) {
      expect(gaspRanges(`funnel-sans-hinted-${weight}.woff2`), `${weight}`).toEqual({ version: 1, ranges })
    }
  })

  it('index.html preloads the 400, 500 and 600 files', () => {
    const preloads = [...html.matchAll(/<link rel="preload" href="\/fonts\/([\w.-]+)"[^>]*crossorigin/g)]
    expect(preloads.map((m) => m[1])).toEqual([
      'funnel-sans-hinted-400.woff2',
      'funnel-sans-hinted-500.woff2',
      'funnel-sans-hinted-600.woff2',
    ])
  })
})
