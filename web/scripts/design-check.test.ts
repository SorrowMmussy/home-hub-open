// @vitest-environment node
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { checkSource, globToRegExp, loadConfig, run, type Finding, type Rule } from './design-check.ts'


const config = loadConfig()

function check(source: string, file = 'ui/page.tsx', scope = 'budget'): Finding[] {
  return checkSource(source, file, { scope, config })
}
function count(findings: Finding[], rule: Rule): number {
  return findings.filter((f) => f.rule === rule).length
}
function tsx(body: string): string {
  return `export function X({ url, items, parts, small }: any) {\n  return (\n    <div>\n${body}\n    </div>\n  )\n}\n`
}

describe('design-check: TS and TSX', () => {
  it('#1 `text-xs uppercase tracking-wider` is caps-label and type-scale', () => {
    const f = check(tsx('<p className="text-xs uppercase tracking-wider">Projects</p>'))
    expect(count(f, 'caps-label')).toBe(1)
    expect(count(f, 'type-scale')).toBe(2)
  })

  it('#2 `md:uppercase` inside cn() is caps-label (variant stripped)', () => {
    const f = check("const label = cn('font-medium', small && 'md:uppercase')\n")
    expect(count(f, 'caps-label')).toBe(1)
  })

  it('#3 `<h2>THE ONE THING</h2>` is caps-label', () => {
    expect(count(check(tsx('<h2>THE ONE THING</h2>')), 'caps-label')).toBe(1)
  })

  it('#4 acronyms `NAS`, `IBKR` are not caps-label', () => {
    expect(count(check(tsx('<span>NAS</span><span>IBKR</span>')), 'caps-label')).toBe(0)
  })

  it('#5 `<Button>Open →</Button>` is arrow-in-action', () => {
    expect(count(check(tsx('<Button>Open →</Button>')), 'arrow-in-action')).toBe(1)
  })

  it("#6 `<a href={url}>{'Answer ›'}</a>` is arrow-in-action", () => {
    expect(count(check(tsx("<a href={url}>{'Answer ›'}</a>")), 'arrow-in-action')).toBe(1)
  })

  it("#7 `const cta = 'Open ↗'` in a .tsx file, used or not, is arrow-in-action", () => {
    expect(count(check("const cta = 'Open ↗'\n"), 'arrow-in-action')).toBe(1)
    expect(count(check(`const cta = 'Open ↗'\n${tsx('<a>{cta}</a>')}`), 'arrow-in-action')).toBe(1)
  })

  it('#8 `<Kbd>↑</Kbd>` is not arrow-in-action', () => {
    expect(count(check(tsx('<Kbd>↑</Kbd>')), 'arrow-in-action')).toBe(0)
  })

  it('#9 an arrow function `items.map((x) => x.id)` is not arrow-in-action', () => {
    expect(check('const ids = items.map((x) => x.id)\n')).toEqual([])
  })

  it('#10 `transition-all duration-200` is transition-all', () => {
    expect(count(check(tsx('<div className="transition-all duration-200" />')), 'transition-all')).toBe(1)
  })

  it('#11 CSS `.row { transition: all 0.2s; }` is transition-all', () => {
    expect(count(check('.row { transition: all 0.2s; }\n', 'ui/page.css'), 'transition-all')).toBe(1)
  })

  it('#12 `transition-colors` is not transition-all', () => {
    expect(count(check(tsx('<div className="transition-colors" />')), 'transition-all')).toBe(0)
  })

  it('#13 `outline-none` alone is focus-ring', () => {
    expect(count(check(tsx('<button className="outline-none" />')), 'focus-ring')).toBe(1)
  })

  it('#14 `outline-none focus-visible:ring-2 focus-visible:ring-accent` is not focus-ring', () => {
    const f = check(tsx('<button className="outline-none focus-visible:ring-2 focus-visible:ring-accent" />'))
    expect(count(f, 'focus-ring')).toBe(0)
  })

  it("#15 `cn('outline-none', focusRing)` is not focus-ring", () => {
    expect(count(check("const c = cn('outline-none', focusRing)\n"), 'focus-ring')).toBe(0)
  })

  it('#16 `outline-none focus-visible:border-accent` is focus-ring (a border is not a ring)', () => {
    const f = check(tsx('<button className="outline-none focus-visible:border-accent" />'))
    expect(count(f, 'focus-ring')).toBe(1)
  })

  it('#17 CSS `.x { outline: none }` with no `.x:focus-visible` rule is focus-ring', () => {
    expect(count(check('.x { outline: none }\n', 'ui/page.css'), 'focus-ring')).toBe(1)
    const ok = '.x { outline: none }\n.x:focus-visible { outline: 2px solid var(--ring) }\n'
    expect(count(check(ok, 'ui/page.css'), 'focus-ring')).toBe(0)
  })

  it('#18 `fill="#888"` is raw-colour', () => {
    expect(count(check(tsx('<svg><path fill="#888" /></svg>')), 'raw-colour')).toBe(1)
  })

  it('#19 `bg-[#1d4ed8] text-white` is raw-colour, twice', () => {
    expect(count(check(tsx('<div className="bg-[#1d4ed8] text-white" />')), 'raw-colour')).toBe(2)
  })

  it("#20 `ctx.fillStyle = 'rgba(0,0,0,0.4)'` is raw-colour", () => {
    expect(count(check("ctx.fillStyle = 'rgba(0,0,0,0.4)'\n", 'ui/chart.ts'), 'raw-colour')).toBe(1)
  })

  it("#21 `href=\"#needs-you\"` and `querySelector('#add')` are not raw-colour", () => {
    const f = check(`${tsx('<a href="#needs-you">Needs you</a>')}document.querySelector('#add')\n`)
    expect(count(f, 'raw-colour')).toBe(0)
  })

  it('#22 `--bg: #f6f7f9` in web/src/themes.css is not raw-colour (token file)', () => {
    expect(count(check(':root { --bg: #f6f7f9; }\n', 'src/themes.css', 'core'), 'raw-colour')).toBe(0)
  })

  it("#23 `--my-blue: #3358d4` in a module's CSS is raw-colour", () => {
    expect(count(check(':root { --my-blue: #3358d4; }\n', 'ui/page.css'), 'raw-colour')).toBe(1)
  })

  it('#24 `{`${a} · ${b}`}` is dot-join', () => {
    expect(count(check(tsx('<span>{`${a} · ${b}`}</span>')), 'dot-join')).toBe(1)
  })

  it("#25 `parts.join(' • ')` and `parts.join(' | ')` are dot-join", () => {
    expect(count(check("const a = parts.join(' • ')\n"), 'dot-join')).toBe(1)
    expect(count(check("const b = parts.join(' | ')\n"), 'dot-join')).toBe(1)
  })

  it('#26 `<span>Lunch — 640 kcal</span>` is dot-join', () => {
    expect(count(check(tsx('<span>Lunch — 640 kcal</span>')), 'dot-join')).toBe(1)
  })

  it("#27 `10:00 – 12:00` and `'••••'` are not dot-join", () => {
    const f = check(`const mask = '••••'\n${tsx('<span>10:00 – 12:00</span>')}`)
    expect(count(f, 'dot-join')).toBe(0)
  })

  it('#28 a comment `// Family dashboard · 48%` is not dot-join', () => {
    expect(check('// Family dashboard · 48%\n/* Open → · */\nexport const x = 1\n')).toEqual([])
  })

  it('#29 `text-[13px] leading-[18px]` is type-scale, twice', () => {
    expect(count(check(tsx('<p className="text-[13px] leading-[18px]" />')), 'type-scale')).toBe(2)
  })

  it('#30 `text-meta font-medium` is not type-scale', () => {
    expect(check(tsx('<p className="text-meta font-medium" />'))).toEqual([])
  })

  it('#31 `hub-card glass` is legacy-effect, twice', () => {
    expect(count(check(tsx('<div className="hub-card glass" />')), 'legacy-effect')).toBe(2)
  })

  it('#32 `rounded-[10px] shadow-[0_4px_14px_-4px_var(--glow)]` is shape-scale, twice', () => {
    const f = check(tsx('<div className="rounded-[10px] shadow-[0_4px_14px_-4px_var(--glow)]" />'))
    expect(count(f, 'shape-scale')).toBe(2)
  })

  it('#33 `bg-fg/[0.07] text-fg/60` is token-opacity, twice', () => {
    expect(count(check(tsx('<div className="bg-fg/[0.07] text-fg/60" />')), 'token-opacity')).toBe(2)
  })

  it('#34 a file under hub-trading ui/spider/ with all of the above has no findings (excepted)', () => {
    expect(check(EVERYTHING_TSX, 'ui/page.tsx', 'trading').length).toBeGreaterThan(20)
    expect(check(EVERYTHING_TSX, 'ui/spider/page.tsx', 'trading')).toEqual([])
    expect(check(EVERYTHING_CSS, 'ui/spider/spider.css', 'trading')).toEqual([])
  })

  it("#41 `parts.join(' · ')` is fine in web/sdk/src/ui/title.ts only", () => {
    const src = "export const t = parts.join(' · ')\n"
    expect(count(check(src, 'sdk/src/ui/title.ts', 'core'), 'dot-join')).toBe(0)
    expect(count(check(src, 'sdk/src/ui/other.ts', 'core'), 'dot-join')).toBe(1)
    expect(count(check(src, 'ui/title.ts', 'budget'), 'dot-join')).toBe(1)
    // The exception is for rule 6 only.
    expect(count(check("export const c = 'text-[13px]'\n", 'sdk/src/ui/title.ts', 'core'), 'type-scale')).toBe(1)
  })

  it('#43 `focus-visible:ring-2 focus-visible:ring-accent` with no outline-none is not shape-scale', () => {
    expect(check(tsx('<button className="focus-visible:ring-2 focus-visible:ring-accent" />'))).toEqual([])
  })

  it('#44 `ring-1 ring-inset ring-line` is shape-scale', () => {
    expect(count(check(tsx('<div className="ring-1 ring-inset ring-line" />')), 'shape-scale')).toBe(1)
  })

  it('#45 `hover:scale-105` and `md:active:scale-95` are legacy-effect, both', () => {
    expect(count(check(tsx('<div className="hover:scale-105" />')), 'legacy-effect')).toBe(1)
    expect(count(check(tsx('<div className="md:active:scale-95" />')), 'legacy-effect')).toBe(1)
  })

  it('#46 `scale-95` on an icon, with no hover or active variant, is not legacy-effect', () => {
    expect(check(tsx('<Icon name="check" className="scale-95" />'))).toEqual([])
  })

  it("#47 `useApiMutation('PATCH', path)` and `{ method: 'POST' }` are not caps-label", () => {
    const f = check("const m = useApiMutation('PATCH', path)\nconst o = { method: 'POST' }\n")
    expect(count(f, 'caps-label')).toBe(0)
  })

  it("#48 `const title = 'PROJECTS'` used as `<h2>{title}</h2>`, and `{ label: 'PROJECTS' }`, are caps-label", () => {
    expect(count(check(`const title = 'PROJECTS'\n${tsx('<h2>{title}</h2>')}`), 'caps-label')).toBe(1)
    expect(count(check("const tabs = [{ label: 'PROJECTS' }]\n"), 'caps-label')).toBe(1)
    // Not used as UI text: code.
    expect(count(check("const mode = 'PROJECTS'\nsend(mode)\n"), 'caps-label')).toBe(0)
  })

  it('#49 `<p>Invoice #2026 is ready</p>` is not raw-colour', () => {
    expect(count(check(tsx('<p>Invoice #2026 is ready</p>')), 'raw-colour')).toBe(0)
  })

  it('#50 `<main tabIndex={-1} className="outline-none">` is not focus-ring', () => {
    expect(count(check(tsx('<main tabIndex={-1} className="outline-none" />')), 'focus-ring')).toBe(0)
  })

  it('#51 style objects: fontSize and letterSpacing (two), borderRadius (one), boxShadow (one)', () => {
    expect(count(check(tsx("<p style={{ fontSize: 13, letterSpacing: '0.2em' }} />")), 'type-scale')).toBe(2)
    expect(count(check(tsx('<p style={{ borderRadius: 10 }} />')), 'shape-scale')).toBe(1)
    expect(count(check(tsx("<p style={{ boxShadow: '0 0 8px black' }} />")), 'shape-scale')).toBe(1)
  })

  it('#52 `font-mono` in web/sdk/src/ui/data.tsx is excepted; `text-[13px]` in the same file is not', () => {
    const f = check(tsx('<code className="font-mono text-[13px]" />'), 'sdk/src/ui/data.tsx', 'core')
    expect(f.map((x) => x.text)).toEqual(['text-[13px]'])
    expect(count(check(tsx('<code className="font-mono" />'), 'sdk/src/ui/other.tsx', 'core'), 'type-scale')).toBe(1)
  })
})

describe('design-check: more of the spec', () => {
  it('reports file and line, and finds classes in constants, cva tables and helpers', () => {
    const src = "const a = 1\nconst base = cva('flex', {\n  variants: { tone: { loud: 'uppercase' } },\n})\n"
    expect(check(src)).toEqual([{ rule: 'caps-label', file: 'ui/page.tsx', line: 3, text: 'uppercase' }])
  })

  it('does not take plain words in text for classes ("ring", "shadow", "uppercase", "rise")', () => {
    // Props that are not on the UI-text list still hold sentences: a gallery's `about`, a `reason`, a `valueText`.
    expect(check(tsx('<Sample about="A ring and a shadow, no uppercase labels, prices rise" />'))).toEqual([])
    expect(check(tsx('<Row reason="ring" valueText="a light shadow under it" />'))).toEqual([])
    expect(check("const words = { about: 'A glass of water and a focus ring' }\n")).toEqual([])
    expect(check(tsx('<p title="Focus ring">The ring and the shadow</p>'))).toEqual([])
  })

  it('still reads every class position: className, cn() and cva(), the constants and helpers they name, shared tables', () => {
    expect(count(check(tsx('<div className="ring-1 ring-line shadow" />')), 'shape-scale')).toBe(2)
    expect(count(check("const c = cn('font-medium', on && 'shadow-lg')\n"), 'shape-scale')).toBe(1)
    // One plain word is a class when a class position names it: a table, a helper, an exported list, a `className` key.
    expect(count(check(`const tones = { loud: 'uppercase' }\n${tsx('<p className={cn(tones[small])} />')}`), 'caps-label')).toBe(1)
    expect(count(check(`function look(on: boolean) {\n  return on ? 'shadow' : ''\n}\n${tsx('<p className={look(small)} />')}`), 'shape-scale')).toBe(1)
    expect(count(check("export const lift = 'shadow'\n"), 'shape-scale')).toBe(1)
    expect(count(check("const props = { className: 'uppercase' }\n"), 'caps-label')).toBe(1)
    // A string that can only be a class list is read wherever it sits (a class handed to a `swatch` prop).
    expect(count(check(tsx('<Tile label="Planned" swatch="bg-accent/35" />')), 'token-opacity')).toBe(1)
  })

  it('reads the CSS form of each rule', () => {
    const css = [
      '.a { text-transform: uppercase; }',
      '.b { color: white; background: rgb(0 0 0); }',
      '.c { font-size: 13px; letter-spacing: 0.2em; }',
      '.d { backdrop-filter: blur(8px); background: linear-gradient(red, blue); }',
      '.e { border-radius: 10px; box-shadow: 0 1px 2px var(--x); }',
      '.f { background: color-mix(in oklab, var(--fg) 10%, transparent); }',
      '@keyframes pop { from { opacity: 0 } }',
      '.g { @apply uppercase text-[13px]; }',
    ].join('\n')
    const f = check(css, 'ui/page.css')
    expect(count(f, 'caps-label')).toBe(2)
    expect(count(f, 'raw-colour')).toBeGreaterThanOrEqual(2)
    expect(count(f, 'type-scale')).toBe(3)
    expect(count(f, 'legacy-effect')).toBe(3)
    expect(count(f, 'shape-scale')).toBe(2)
    expect(count(f, 'token-opacity')).toBe(1)
    // @keyframes are allowed in core and the kit.
    expect(count(check('@keyframes pop { from { opacity: 0 } }\n', 'src/x.css', 'core'), 'legacy-effect')).toBe(0)
  })

  it('looks for -> and => in UI text only, and arrows in UI props', () => {
    expect(count(check(tsx('<Button label="Next =>" />')), 'arrow-in-action')).toBe(1)
    expect(count(check(tsx('<Button aria-label="See all »" />')), 'arrow-in-action')).toBe(1)
    expect(count(check("const op = '=>'\n"), 'arrow-in-action')).toBe(0)
  })

  it('reads toast() text and decodes JSX entities', () => {
    expect(count(check("toast('SAVED ALL')\n"), 'caps-label')).toBe(1)
    expect(count(check(tsx('<a>Next &rarr;</a>')), 'arrow-in-action')).toBe(1)
  })

  it('a pipe or em dash with spaces in code that is not UI text or a join is fine', () => {
    expect(count(check("const sep = ' | '\nsplit(sep)\n"), 'dot-join')).toBe(0)
  })

  it('globs are relative to the scope root', () => {
    expect(globToRegExp('ui/spider/**').test('ui/spider/a/b.tsx')).toBe(true)
    expect(globToRegExp('ui/spider/**').test('ui/spiderman.tsx')).toBe(false)
    expect(globToRegExp('src/index.css').test('src/index.css')).toBe(true)
  })
})

// ---------------------------------------------------------------------------------------------
// The command line, in temp folders

const EVERYTHING_TSX = `const cta = 'Open ↗'
const title = 'PROJECTS'
export function X({ parts }: { parts: string[] }) {
  return (
    <div className="text-xs uppercase tracking-wider transition-all outline-none bg-[#1d4ed8] text-white hub-card glass rounded-[10px] shadow-[0_4px_14px_-4px_var(--glow)] bg-fg/[0.07] text-fg/60 ring-1 ring-line hover:scale-105">
      <h2>{title}</h2>
      <Button>Open →</Button>
      <span>{parts.join(' · ')}</span>
      <span>Lunch — 640 kcal</span>
      <svg fill="#888" />
      <p style={{ fontSize: 13, borderRadius: 10 }}>{cta}</p>
    </div>
  )
}
`
const EVERYTHING_CSS = `.x { outline: none; transition: all 0.2s; color: #fff; text-transform: uppercase; font-size: 13px;
  backdrop-filter: blur(4px); border-radius: 10px; background: color-mix(in oklab, red 10%, blue); }
@keyframes spin { to { transform: rotate(1turn) } }
`

let tmp: string
let out: string[]
const WEB = join(dirname(new URL(import.meta.url).pathname), '..')

function write(path: string, text: string) {
  mkdirSync(dirname(path), { recursive: true })
  writeFileSync(path, text)
}
/** Runs the command line on a temp checkout: `web/` holds only the real config, so core is empty. */
function cli(args: string[]): number {
  out = []
  const web = join(tmp, 'web')
  write(join(web, 'design-check.config.json'), readFileSync(join(WEB, 'design-check.config.json'), 'utf8'))
  return run(args, { webDir: web, featuresDir: join(tmp, 'features'), out: (l) => out.push(l) })
}
function lines(n: number, rule: 'type-scale' | 'dot-join'): string {
  const one = rule === 'type-scale' ? '      <p className="text-[13px]" />' : '      <p>{`${a} · ${b}`}</p>'
  return tsx(Array.from({ length: n }, () => one).join('\n'))
}
const budget = () => join(tmp, 'features', 'hub-budget')
const baselinePath = () => join(budget(), 'design-check.baseline.json')
const setBaseline = (allowed: object) => write(baselinePath(), JSON.stringify({ version: 1, allowed }))

beforeEach(() => {
  tmp = mkdtempSync(join(tmpdir(), 'hh-design-check-'))
})
afterEach(() => rmSync(tmp, { recursive: true, force: true }))

describe('design-check section 6: baselines and the command line', () => {
  it('#35 a scope with no baseline and 10 findings: exit 0, findings reported', () => {
    write(join(budget(), 'ui', 'a.tsx'), lines(10, 'type-scale'))
    expect(cli(['--scope', 'budget'])).toBe(0)
    expect(out.join('\n')).toContain('no baseline: report only')
    expect(out.filter((l) => l.includes('ui/a.tsx:')).length).toBe(10)
    expect(out.join('\n')).toContain('10 findings in 1 files')
    // Without --scope, a report-only scope prints one summary line.
    expect(cli([])).toBe(0)
    expect(out.join('\n')).toMatch(/design-check {2}budget[^\n]*\n {2}type-scale 10 {3}10 findings in 1 files/)
  })

  it('#36 a scope with `"allowed": {}` and 1 finding: exit 1', () => {
    write(join(budget(), 'ui', 'a.tsx'), lines(1, 'type-scale'))
    setBaseline({})
    expect(cli(['--scope', 'budget'])).toBe(1)
    expect(out.join('\n')).toContain('FAIL')
    expect(cli([])).toBe(1)
  })

  it('a baseline that allows what is there passes; one more finding fails with all of that rule printed', () => {
    write(join(budget(), 'ui', 'a.tsx'), lines(2, 'dot-join'))
    setBaseline({ 'ui/a.tsx': { 'dot-join': 2 } })
    expect(cli(['--scope', 'budget'])).toBe(0)
    write(join(budget(), 'ui', 'a.tsx'), lines(3, 'dot-join'))
    expect(cli(['--scope', 'budget'])).toBe(1)
    expect(out.filter((l) => l.includes('ui/a.tsx:')).length).toBe(3)
  })

  it('#37 a baseline that allows 3 dot-join in a file that now has 2: exit 1, "baseline is stale"', () => {
    write(join(budget(), 'ui', 'a.tsx'), lines(2, 'dot-join'))
    setBaseline({ 'ui/a.tsx': { 'dot-join': 3 } })
    expect(cli(['--scope', 'budget'])).toBe(1)
    expect(out.join('\n')).toContain('baseline is stale')
  })

  it('--update-baseline lowers numbers and removes entries', () => {
    write(join(budget(), 'ui', 'a.tsx'), lines(2, 'dot-join'))
    setBaseline({ 'ui/a.tsx': { 'dot-join': 3, 'type-scale': 4 }, 'ui/gone.tsx': { 'caps-label': 1 } })
    expect(cli(['--scope', 'budget', '--update-baseline'])).toBe(0)
    expect(JSON.parse(readFileSync(baselinePath(), 'utf8'))).toEqual({
      version: 1,
      allowed: { 'ui/a.tsx': { 'dot-join': 2 } },
    })
    expect(cli(['--scope', 'budget'])).toBe(0)
  })

  it('#38 --update-baseline when a file has more findings than allowed refuses; numbers never go up', () => {
    write(join(budget(), 'ui', 'a.tsx'), lines(3, 'dot-join'))
    write(join(budget(), 'ui', 'b.tsx'), lines(1, 'type-scale'))
    setBaseline({ 'ui/a.tsx': { 'dot-join': 2 } })
    const before = readFileSync(baselinePath(), 'utf8')
    expect(cli(['--scope', 'budget', '--update-baseline'])).toBe(1)
    expect(out.join('\n')).toContain('refused')
    expect(readFileSync(baselinePath(), 'utf8')).toBe(before)
  })

  it('#39 --init-baseline on a scope that already has a baseline file refuses; the file is unchanged', () => {
    write(join(budget(), 'ui', 'a.tsx'), lines(2, 'dot-join'))
    setBaseline({})
    const before = readFileSync(baselinePath(), 'utf8')
    expect(cli(['--scope', 'budget', '--init-baseline'])).toBe(1)
    expect(out.join('\n')).toContain('refused')
    expect(readFileSync(baselinePath(), 'utf8')).toBe(before)
  })

  it('#53 --init-baseline on a scope with no baseline writes today\'s counts; the next run passes', () => {
    write(join(budget(), 'ui', 'a.tsx'), lines(2, 'dot-join'))
    write(join(budget(), 'ui', 'b.tsx'), lines(3, 'type-scale'))
    expect(cli(['--scope', 'budget', '--init-baseline'])).toBe(0)
    expect(JSON.parse(readFileSync(baselinePath(), 'utf8'))).toEqual({
      version: 1,
      allowed: { 'ui/a.tsx': { 'dot-join': 2 }, 'ui/b.tsx': { 'type-scale': 3 } },
    })
    expect(cli(['--scope', 'budget'])).toBe(0)
    expect(cli(['--init-baseline'])).toBe(2)
  })

  it('#40 --scope budget --root <copy> reads ui/** and design-check.baseline.json under that folder', () => {
    // features/hub-budget is clean with no baseline; the copy has a finding and an empty baseline.
    write(join(budget(), 'ui', 'a.tsx'), tsx('<p className="text-meta" />'))
    const copy = join(tmp, 'copy-of-hub-budget')
    write(join(copy, 'ui', 'b.tsx'), lines(1, 'type-scale'))
    write(join(copy, 'design-check.baseline.json'), JSON.stringify({ version: 1, allowed: {} }))
    expect(cli(['--scope', 'budget'])).toBe(0)
    expect(cli(['--scope', 'budget', '--root', copy, '--json'])).toBe(1)
    const json = JSON.parse(out.join('\n')) as { scopes: { name: string; enforced: boolean; findings: Finding[] }[] }
    expect(json.scopes).toHaveLength(1)
    expect(json.scopes[0]).toMatchObject({ name: 'budget', enforced: true })
    expect(json.scopes[0]?.findings.map((f) => f.file)).toEqual(['ui/b.tsx'])
  })

  it('#42 --scope trading --root <copy> with a file under ui/spider/ that breaks every rule: no findings', () => {
    const copy = join(tmp, 'copy-of-hub-trading')
    write(join(copy, 'ui', 'spider', 'page.tsx'), EVERYTHING_TSX)
    write(join(copy, 'ui', 'spider', 'spider.css'), EVERYTHING_CSS)
    write(join(copy, 'design-check.baseline.json'), JSON.stringify({ version: 1, allowed: {} }))
    expect(cli(['--scope', 'trading', '--root', copy])).toBe(0)
    write(join(copy, 'ui', 'page.tsx'), EVERYTHING_TSX)
    expect(cli(['--scope', 'trading', '--root', copy])).toBe(1)
  })

  it('skips tests, fixtures and type declarations', () => {
    write(join(budget(), 'ui', 'a.test.tsx'), lines(2, 'type-scale'))
    write(join(budget(), 'ui', 'fixtures', 'x.ts'), "export const c = 'text-[13px]'\n")
    write(join(budget(), 'ui', 'types.d.ts'), "declare const c: 'text-[13px]'\n")
    setBaseline({})
    expect(cli(['--scope', 'budget'])).toBe(0)
  })

  it('--json prints { scopes: [{ name, enforced, findings, stale }] }', () => {
    write(join(budget(), 'ui', 'a.tsx'), lines(1, 'dot-join'))
    expect(cli(['--json'])).toBe(0)
    const json = JSON.parse(out.join('\n')) as { scopes: { name: string; enforced: boolean; findings: Finding[]; stale: unknown[] }[] }
    const scope = json.scopes.find((s) => s.name === 'budget')
    expect(scope).toMatchObject({ enforced: false, stale: [] })
    expect(scope?.findings[0]).toMatchObject({ rule: 'dot-join', file: 'ui/a.tsx', line: 4 })
  })

  it('usage errors exit 2', () => {
    expect(cli(['--root', tmp])).toBe(2)
    expect(cli(['--nope'])).toBe(2)
  })
})
