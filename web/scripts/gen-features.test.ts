import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { generate, parseFeatureNames } from './gen-features.ts'

let dir: string

function makeFeature(name: string, withUi: boolean) {
  mkdirSync(join(dir, name), { recursive: true })
  if (withUi) {
    mkdirSync(join(dir, name, 'ui'))
    writeFileSync(join(dir, name, 'ui', 'index.tsx'), 'export default {}')
  }
}

beforeEach(() => {
  dir = mkdtempSync(join(tmpdir(), 'hh-features-'))
})
afterEach(() => rmSync(dir, { recursive: true, force: true }))

describe('parseFeatureNames', () => {
  it('splits on any whitespace and drops duplicates', () => {
    expect(parseFeatureNames(' a  b\tc a\n')).toEqual(['a', 'b', 'c'])
  })

  it('treats unset and empty as no features', () => {
    expect(parseFeatureNames(undefined)).toEqual([])
    expect(parseFeatureNames('')).toEqual([])
  })

  it.each(['../x', 'a/b', "x';rm", '..', '-lead'])('rejects %s', (bad) => {
    expect(() => parseFeatureNames(bad)).toThrow(/invalid feature name/)
  })
})

describe('generate', () => {
  it('builds an empty registry for a core-only build', () => {
    const result = generate({ featuresEnv: '', featuresDir: dir })
    expect(result.included).toEqual([])
    expect(result.source).toContain('export const features: FeatureModule[] = []')
  })

  it('imports the ui entry of each listed feature in order', () => {
    makeFeature('hub-budget', true)
    makeFeature('hub-tasks', true)
    const { source, included } = generate({ featuresEnv: 'hub-tasks hub-budget', featuresDir: dir })
    expect(included).toEqual(['hub-tasks', 'hub-budget'])
    expect(source).toContain("import feature0 from '../../features/hub-tasks/ui/index.tsx'")
    expect(source).toContain("import feature1 from '../../features/hub-budget/ui/index.tsx'")
    expect(source).toContain('[feature0, feature1]')
  })

  it('skips features without a ui folder, and unknown folders', () => {
    makeFeature('hub-status', false)
    makeFeature('hub-budget', true)
    const result = generate({ featuresEnv: 'hub-status hub-budget missing', featuresDir: dir })
    expect(result.included).toEqual(['hub-budget'])
    expect(result.skipped).toEqual(['hub-status', 'missing'])
    expect(result.source).not.toContain('hub-status')
  })
})
