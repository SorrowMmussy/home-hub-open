/**
 * Hub design check.
 *
 * Reads the UI source of core (`web/src`, `web/sdk/src`) and of every module checked out under
 * `features/` (`ui/**`), and reports the tells of the old look (ten rules). A scope with a
 * `design-check.baseline.json` is enforced against it; a scope without one is report-only.
 *
 * Run with plain `node` (type stripping): `node scripts/design-check.ts [--scope <name>] [--root <dir>]
 * [--json] [--update-baseline] [--init-baseline]`. TS and TSX are parsed with `typescript`; CSS with
 * the small tokenizer below.
 */
import { existsSync, readdirSync, readFileSync, statSync, writeFileSync } from 'node:fs'
import { dirname, isAbsolute, join, relative, resolve, sep } from 'node:path'
import { fileURLToPath } from 'node:url'
import ts from 'typescript'

// ---------------------------------------------------------------------------------------------
// Types and settings

export const RULES = [
  'caps-label',
  'arrow-in-action',
  'transition-all',
  'focus-ring',
  'raw-colour',
  'dot-join',
  'type-scale',
  'legacy-effect',
  'shape-scale',
  'token-opacity',
] as const

export type Rule = (typeof RULES)[number]

export type Finding = { rule: Rule; file: string; line: number; text: string }

export type Exception = {
  scope: string
  path: string
  rules: '*' | Rule[]
  match?: string
  reason: string
}

export type Config = { acronyms: string[]; exceptions: Exception[] }

export type Baseline = { version: 1; allowed: Record<string, Partial<Record<Rule, number>>> }

export type Stale = { file: string; rule: Rule; allowed: number; found: number }

export const HINTS: Record<Rule, string> = {
  'caps-label': 'use a SectionHeader or a plain label in sentence case',
  'arrow-in-action':
    'use the words alone; a chevron icon on a row that navigates; `external` on a link that leaves the Hub',
  'transition-all': 'name the properties: transition-colors, or opacity and transform',
  'focus-ring': 'leave the global :focus-visible ring alone, or add the kit\'s focusRing',
  'raw-colour': 'use a token (text-fg-3, var(--fg-3)); ask core when one is missing',
  'dot-join': 'use MetaList, or a sentence',
  'type-scale':
    'use a role: text-micro, text-meta, text-body, text-lead, text-heading, text-title, text-figure, text-display',
  'legacy-effect':
    'use Sheet, Card, Button, Skeleton, Spinner and flat token colours; no glass, blur, gradient, glow or lift',
  'shape-scale':
    'use rounded-sm to rounded-2xl or rounded-full, shadow-elev-1 to 3 on things that float, border border-line',
  'token-opacity':
    'use a named token (bg-hover, text-fg-3, bg-accent-soft, border-line-strong); ask core when one is missing',
}

const WEB_DIR = resolve(dirname(fileURLToPath(import.meta.url)), '..')

export function loadConfig(webDir: string = WEB_DIR): Config {
  const path = join(webDir, 'design-check.config.json')
  if (!existsSync(path)) return { acronyms: [], exceptions: [] }
  const raw = JSON.parse(readFileSync(path, 'utf8')) as Partial<Config>
  const exceptions = raw.exceptions ?? []
  for (const e of exceptions) {
    if (e.rules !== '*') {
      for (const r of e.rules) {
        if (!(RULES as readonly string[]).includes(r)) throw new Error(`design-check.config.json: unknown rule "${r}"`)
      }
    }
  }
  return { acronyms: raw.acronyms ?? [], exceptions }
}

let defaultConfig: Config | undefined
function getDefaultConfig(): Config {
  defaultConfig ??= loadConfig()
  return defaultConfig
}

// ---------------------------------------------------------------------------------------------
// Globs

const globCache = new Map<string, RegExp>()
export function globToRegExp(glob: string): RegExp {
  const cached = globCache.get(glob)
  if (cached) return cached
  let re = ''
  for (let i = 0; i < glob.length; i++) {
    const ch = glob[i] as string
    if (ch === '*' && glob[i + 1] === '*') {
      if (glob[i + 2] === '/') {
        re += '(?:.*/)?'
        i += 2
      } else {
        re += '.*'
        i += 1
      }
    } else if (ch === '*') re += '[^/]*'
    else if (ch === '?') re += '[^/]'
    else if (ch === '{') {
      const end = glob.indexOf('}', i)
      re += `(?:${glob.slice(i + 1, end).split(',').map(escapeRe).join('|')})`
      i = end
    } else re += escapeRe(ch)
  }
  // `ui/spider/**` also matches the folder itself.
  const out = new RegExp(`^${re.replace(/\/\.\*$/, '(?:/.*)?')}$`)
  globCache.set(glob, out)
  return out
}

function escapeRe(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

export function isExcepted(f: Finding, scope: string, config: Config): boolean {
  return config.exceptions.some(
    (e) =>
      e.scope === scope &&
      globToRegExp(e.path).test(f.file) &&
      (e.rules === '*' || e.rules.includes(f.rule)) &&
      (e.match === undefined || f.text.includes(e.match)),
  )
}

// ---------------------------------------------------------------------------------------------
// Shared patterns

const ARROWS = /[→←↑↓↗↘↖↙⇒⇐➜➔➝›‹»«]/
const DOTS = /[·•∙‧⋅・]/
/** `••••`, `•••• 5678`, `t•••@g•••.com`: three or more bullets in a row hide something; that is a mask. */
const MASK_RUN = /[·•∙‧⋅・●*]{3,}/g
const hasDots = (s: string) => DOTS.test(s.replace(MASK_RUN, ''))
const SPACED_SEP = /\s\|\s|\s—\s/
const HEX = /(?<![0-9A-Za-z#&])#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4})(?![\w-])/g
const HEX_ONE = new RegExp(HEX.source)
const COLOUR_FN = /\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\(((?:[^()]|\([^()]*\))*)\)/g
const COLOR_MIX = /color-mix\(/
const GRADIENT = /(?:repeating-)?(?:linear|radial|conic)-gradient\(/

const NAMED_COLOURS = new Set(
  (
    'aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue blueviolet brown ' +
    'burlywood cadetblue chartreuse chocolate coral cornflowerblue cornsilk crimson cyan darkblue darkcyan ' +
    'darkgoldenrod darkgray darkgreen darkgrey darkkhaki darkmagenta darkolivegreen darkorange darkorchid ' +
    'darkred darksalmon darkseagreen darkslateblue darkslategray darkslategrey darkturquoise darkviolet ' +
    'deeppink deepskyblue dimgray dimgrey dodgerblue firebrick floralwhite forestgreen fuchsia gainsboro ' +
    'ghostwhite gold goldenrod gray green greenyellow grey honeydew hotpink indianred indigo ivory khaki ' +
    'lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan lightgoldenrodyellow ' +
    'lightgray lightgreen lightgrey lightpink lightsalmon lightseagreen lightskyblue lightslategray ' +
    'lightslategrey lightsteelblue lightyellow lime limegreen linen magenta maroon mediumaquamarine ' +
    'mediumblue mediumorchid mediumpurple mediumseagreen mediumslateblue mediumspringgreen ' +
    'mediumturquoise mediumvioletred midnightblue mintcream mistyrose moccasin navajowhite navy oldlace ' +
    'olive olivedrab orange orangered orchid palegoldenrod palegreen paleturquoise palevioletred ' +
    'papayawhip peachpuff peru pink plum powderblue purple rebeccapurple red rosybrown royalblue ' +
    'saddlebrown salmon sandybrown seagreen seashell sienna silver skyblue slateblue slategray slategrey ' +
    'snow springgreen steelblue tan teal thistle tomato turquoise violet wheat white whitesmoke yellow ' +
    'yellowgreen'
  ).split(' '),
)

const V3_CLASSES = new Set([
  'hub-card',
  'hub-card-interactive',
  'glass',
  'btn-primary-glow',
  'accent-text',
  'shimmer',
  'rise',
  'pulse-dot',
  'grow-x',
  'grow-y',
])
const V3_SELECTOR =
  /\.(?:hub-card-interactive|hub-card|glass|btn-primary-glow|accent-text|shimmer|rise|pulse-dot|grow-x|grow-y)(?![\w-])/

const PALETTE =
  'slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose|mauve|olive|mist|taupe'
const COLOUR_PREFIX =
  'bg|text|border(?:-[xytrblse])?|ring|ring-offset|outline|fill|stroke|from|via|to|divide|decoration|shadow|inset-shadow|inset-ring|drop-shadow|caret|accent|placeholder'
const PALETTE_CLASS = new RegExp(
  `^(?:${COLOUR_PREFIX})-(?:(?:${PALETTE})-(?:50|[1-9]00|950)|white|black)(?:/.+)?$`,
)
const TOKEN_OPACITY_CLASS = new RegExp(
  `^(?:${COLOUR_PREFIX})-([a-z][a-z0-9-]*)/(?:\\d+(?:\\.\\d+)?|\\[[^\\]]+\\]|\\([^)]+\\))$`,
)
const TEXT_ROLES =
  /^(?:micro|meta|body|field|lead|heading|title|figure|display|xs|sm|base|lg|xl|\dxl|left|right|center|justify|start|end)$/
const TEXT_TW_SIZE = /^text-(?:xs|sm|base|lg|xl|[2-9]xl)(?:\/.+)?$/
const TEXT_ARBITRARY = /^text-\[(.+)\](?:\/.+)?$/
const SIZE_VALUE =
  /^(?:length:.*|-?[\d.]+(?:px|rem|em|%|vw|vh|vmin|vmax|ch|ex|pt|cqw|cqi|cqh)?|(?:clamp|calc|min|max)\(.*)$/

// ---------------------------------------------------------------------------------------------
// Class names

export type ClassToken = { raw: string; base: string; variants: string[] }

export function parseClass(raw: string): ClassToken {
  const parts: string[] = []
  let depth = 0
  let cur = ''
  for (const ch of raw) {
    if (ch === '[' || ch === '(') depth++
    else if ((ch === ']' || ch === ')') && depth > 0) depth--
    if (ch === ':' && depth === 0) {
      parts.push(cur)
      cur = ''
      continue
    }
    cur += ch
  }
  const base = cur.replace(/^!/, '').replace(/!$/, '')
  return { raw, base, variants: parts.map((v) => v.replace(/^!/, '')) }
}

const LIFT_VARIANT = /^(?:hover|active|group-hover|group-active|peer-hover)(?:\/.*)?$/
const FOCUS_VARIANT = /^(?:focus|focus-visible|focus-within|group-focus|group-focus-visible|peer-focus|peer-focus-visible)(?:\/.*)?$/

/** Findings of one class on its own (rules that need the whole class list are in classListFindings). */
export function classRules(tok: ClassToken): Rule[] {
  const b = tok.base
  const out: Rule[] = []
  if (!b || b.length > 200) return out
  // 1
  if (b === 'uppercase' || /^\[(?:text-transform:uppercase|font-variant(?:-caps)?:[^\]]*small-caps[^\]]*)\]$/.test(b))
    out.push('caps-label')
  // 3
  if (b === 'transition-all' || b === 'transition-[all]') out.push('transition-all')
  // 5
  const bracket = /\[(.*)\]/.exec(b)
  const bracketHasColour =
    bracket !== null && (HEX_ONE.test(bracket[1] ?? '') || colourFnLiteral(bracket[1] ?? '').length > 0)
  if (PALETTE_CLASS.test(b) || bracketHasColour) out.push('raw-colour')
  // 7
  const arb = TEXT_ARBITRARY.exec(b)
  if (
    TEXT_TW_SIZE.test(b) ||
    (arb && SIZE_VALUE.test(arb[1] ?? '')) ||
    /^leading-/.test(b) ||
    /^tracking-/.test(b) ||
    /^font-(?:thin|extralight|light|bold|extrabold|black|\[.+\])$/.test(b) ||
    b === 'font-mono'
  )
    out.push('type-scale')
  // 8
  const lift =
    ((/^-?scale-/.test(b) && !/^scale-(?:100|none)$/.test(b)) || /^-translate-y-/.test(b)) &&
    tok.variants.some((v) => LIFT_VARIANT.test(v))
  if (
    V3_CLASSES.has(b) ||
    /^backdrop-(?:blur|filter|brightness|contrast|grayscale|hue-rotate|invert|opacity|saturate|sepia)/.test(b) ||
    /^blur(?:-|$)/.test(b) ||
    /^bg-(?:gradient-to-|linear-|radial|conic)/.test(b) ||
    /^(?:from|via|to)-(?:\[.+\]|[a-z]+(?:-[a-z0-9]+)*(?:\/.+)?|\d+%)$/.test(b) ||
    /^animate-(?:pulse|bounce|ping|spin)$/.test(b) ||
    lift ||
    /^drop-shadow(?:-|$)/.test(b)
  )
    out.push('legacy-effect')
  // 9
  if (
    /^rounded(?:-(?:t|r|b|l|s|e|tl|tr|br|bl|ss|se|es|ee))?-(?:\[.+\]|3xl|4xl)$/.test(b) ||
    /^shadow(?:-(?:\[.+\]|2xs|xs|sm|md|lg|xl|2xl|inner))?$/.test(b)
  )
    out.push('shape-scale')
  // 10
  const op = TOKEN_OPACITY_CLASS.exec(b)
  if (op && !PALETTE_CLASS.test(b) && !(b.startsWith('text-') && TEXT_ROLES.test(op[1] ?? ''))) out.push('token-opacity')
  if (/^\w[\w-]*-\[.*color-mix\(/.test(b)) out.push('token-opacity')
  return out
}

const OUTLINE_OFF = new Set(['outline-none', 'outline-hidden', 'outline-0'])
const RING_WIDTH = /^ring(?:-[1-9]\d*|-\[[^\]]+\])?$/

type ListContext = { hasFocusRing: boolean; tabIndexMinusOne: boolean }

/** Rules 4 and 9 (ring as border) read the whole class list. */
export function classListFindings(
  toks: ClassToken[],
  ctx: ListContext,
): { rule: Rule; tok: ClassToken; text: string }[] {
  const out: { rule: Rule; tok: ClassToken; text: string }[] = []
  const replaced =
    ctx.hasFocusRing ||
    toks.some(
      (t) =>
        t.variants.includes('focus-visible') &&
        ((/^outline(?:-|$)/.test(t.base) && !OUTLINE_OFF.has(t.base)) || (/^ring(?:-|$)/.test(t.base) && t.base !== 'ring-0')),
    )
  if (!replaced && !ctx.tabIndexMinusOne) {
    for (const t of toks) if (OUTLINE_OFF.has(t.base)) out.push({ rule: 'focus-ring', tok: t, text: t.raw })
  }
  const unfocused = (t: ClassToken) => !t.variants.some((v) => FOCUS_VARIANT.test(v))
  const width = toks.find((t) => RING_WIDTH.test(t.base) && unfocused(t))
  if (width) {
    const all = toks.filter((t) => /^ring(?:-|$)/.test(t.base) && unfocused(t)).map((t) => t.raw)
    out.push({ rule: 'shape-scale', tok: width, text: [...new Set(all)].join(' ') })
  }
  return out
}

function colourFnLiteral(s: string): string[] {
  const out: string[] = []
  for (const m of s.matchAll(COLOUR_FN)) if (!/var\(/.test(m[1] ?? '')) out.push(m[0])
  return out
}

function onlyVars(value: string): boolean {
  return value.split(',').every((part) => /^\s*var\([^)]*\)\s*$/.test(part))
}

function namedColoursIn(value: string): string[] {
  const v = value.replace(/var\([^)]*\)/g, ' ').replace(/url\([^)]*\)/g, ' ').replace(/(['"]).*?\1/g, ' ')
  return (v.match(/[a-zA-Z]+/g) ?? []).filter((w) => NAMED_COLOURS.has(w.toLowerCase()))
}

function capsWords(text: string, acronyms: Set<string>): string[] {
  return (text.replace(/[\p{L}\d]*_[\p{L}\d_]*/gu, ' ').match(/\p{L}+/gu) ?? []).filter(
    (w) => w.length >= 4 && w === w.toUpperCase() && w !== w.toLowerCase() && !acronyms.has(w),
  )
}

function short(s: string): string {
  const one = s.replace(/\s+/g, ' ').trim()
  return one.length > 100 ? `${one.slice(0, 99)}…` : one
}

// ---------------------------------------------------------------------------------------------
// TS and TSX

const UI_PROPS = new Set([
  'label',
  'aria-label',
  'title',
  'placeholder',
  'alt',
  'description',
  'hint',
  'error',
  'aside',
  'subtitle',
  'caption',
  'note',
  'body',
])
const NO_COLOUR_ATTRS = new Set([
  'href',
  'to',
  'id',
  'htmlFor',
  'aria-controls',
  'aria-labelledby',
  'aria-describedby',
  'aria-owns',
  'aria-activedescendant',
  'key',
  'name',
  'form',
  'list',
  'xlinkHref',
  'xlink:href',
])
const SELECTOR_CALLS = new Set(['querySelector', 'querySelectorAll', 'closest', 'matches', 'getElementById'])
/** Calls whose arguments are class lists. */
const CLASS_CALLS = new Set(['cn', 'cva', 'clsx', 'cx', 'classNames', 'twMerge', 'twJoin'])
/** A prop or key that holds a class list: `className`, `class`, `contentClassName`. */
const isClassProp = (name: string) => name === 'className' || name === 'class' || name.endsWith('ClassName')

const CLASS_TOKEN = /^[\w!@*&>~.:/%#=,'"+()[\]{}$…-]+$/
/**
 * A string outside a class position is still read as classes when it can only be a class list: no
 * capitals, nothing but class characters, and one token with a `-`, `:`, `/` or `[` (a `swatch="bg-accent/35"`
 * prop). A sentence, or one plain word ("ring", "a light shadow"), never is.
 */
function looksLikeClasses(text: string): boolean {
  const tokens = text.trim().split(/\s+/)
  return tokens[0] !== '' && tokens.every((t) => CLASS_TOKEN.test(t) && t === t.toLowerCase()) && tokens.some((t) => /[-:/[]/.test(t))
}
const COLOUR_ATTRS = new Set(['fill', 'stroke', 'color', 'stopColor', 'floodColor', 'lightingColor'])
const STYLE_COLOUR_KEY =
  /^(?:color|fill|stroke|background|outline|boxShadow|textShadow|border(?:Top|Right|Bottom|Left|Inline|Block)?(?:Start|End)?|\w*Color)$/
const STYLE_KEYS = new Set([
  'fontSize',
  'lineHeight',
  'letterSpacing',
  'fontWeight',
  'fontFamily',
  'wordSpacing',
  'boxShadow',
  'textTransform',
  'fontVariant',
  'fontVariantCaps',
  'transition',
  'transitionProperty',
  'filter',
  'backdropFilter',
  'WebkitBackdropFilter',
  'textShadow',
])
const TYPE_STYLE_KEYS = new Set(['fontSize', 'lineHeight', 'letterSpacing', 'fontWeight', 'fontFamily', 'wordSpacing'])

const ENTITIES: Record<string, string> = {
  rarr: '→',
  larr: '←',
  uarr: '↑',
  darr: '↓',
  rArr: '⇒',
  lArr: '⇐',
  raquo: '»',
  laquo: '«',
  rsaquo: '›',
  lsaquo: '‹',
  middot: '·',
  bull: '•',
  mdash: '—',
  ndash: '–',
  nbsp: ' ',
  amp: '&',
  lt: '<',
  gt: '>',
  quot: '"',
  apos: "'",
  hellip: '…',
}

function decodeEntities(s: string): string {
  return s.replace(/&(#x[0-9a-fA-F]+|#\d+|[a-zA-Z]+);/g, (m, e: string) => {
    if (e.startsWith('#x')) return String.fromCodePoint(parseInt(e.slice(2), 16))
    if (e.startsWith('#')) return String.fromCodePoint(parseInt(e.slice(1), 10))
    return ENTITIES[e] ?? m
  })
}

function nameOf(n: ts.Node | undefined): string {
  if (!n) return ''
  if (ts.isIdentifier(n) || ts.isStringLiteral(n) || ts.isNoSubstitutionTemplateLiteral(n) || ts.isPrivateIdentifier(n))
    return n.text
  if (ts.isJsxNamespacedName(n)) return `${n.namespace.text}:${n.name.text}`
  return ''
}

function isToastCallee(e: ts.Expression): boolean {
  return (
    (ts.isIdentifier(e) && e.text === 'toast') ||
    (ts.isPropertyAccessExpression(e) && ts.isIdentifier(e.expression) && e.expression.text === 'toast')
  )
}

/** True when the expression `n` sits in a UI-text position. */
function isUIPosition(n: ts.Node): boolean {
  let cur = n
  for (;;) {
    const p = cur.parent
    if (!p) return false
    if (
      ts.isParenthesizedExpression(p) ||
      ts.isAsExpression(p) ||
      ts.isNonNullExpression(p) ||
      ts.isSatisfiesExpression(p)
    ) {
      cur = p
      continue
    }
    if (ts.isConditionalExpression(p)) {
      if (p.condition === cur) return false
      cur = p
      continue
    }
    if (ts.isBinaryExpression(p)) {
      const k = p.operatorToken.kind
      if (k === ts.SyntaxKind.AmpersandAmpersandToken && p.right === cur) {
        cur = p
        continue
      }
      if (k === ts.SyntaxKind.BarBarToken || k === ts.SyntaxKind.QuestionQuestionToken) {
        cur = p
        continue
      }
      return false
    }
    if (ts.isTemplateSpan(p)) {
      cur = p.parent
      continue
    }
    if (ts.isJsxExpression(p)) {
      const g = p.parent
      if (ts.isJsxElement(g) || ts.isJsxFragment(g)) return true
      if (ts.isJsxAttribute(g)) return UI_PROPS.has(nameOf(g.name))
      return false
    }
    if (ts.isJsxAttribute(p)) return UI_PROPS.has(nameOf(p.name))
    if (ts.isPropertyAssignment(p)) return p.initializer === cur && UI_PROPS.has(nameOf(p.name))
    if (ts.isShorthandPropertyAssignment(p)) return UI_PROPS.has(p.name.text)
    if (ts.isCallExpression(p)) return p.arguments.some((a) => a === cur) && isToastCallee(p.expression)
    return false
  }
}

const GROUP_PARENTS = new Set<ts.SyntaxKind>([
  ts.SyntaxKind.CallExpression,
  ts.SyntaxKind.BinaryExpression,
  ts.SyntaxKind.ConditionalExpression,
  ts.SyntaxKind.ParenthesizedExpression,
  ts.SyntaxKind.ArrayLiteralExpression,
  ts.SyntaxKind.ObjectLiteralExpression,
  ts.SyntaxKind.PropertyAssignment,
  ts.SyntaxKind.ShorthandPropertyAssignment,
  ts.SyntaxKind.SpreadAssignment,
  ts.SyntaxKind.SpreadElement,
  ts.SyntaxKind.TemplateExpression,
  ts.SyntaxKind.TemplateSpan,
  ts.SyntaxKind.AsExpression,
  ts.SyntaxKind.SatisfiesExpression,
  ts.SyntaxKind.NonNullExpression,
])

/** The class list a string belongs to: its JSX attribute, or the whole expression it is part of. */
function groupRoot(node: ts.Node): ts.Node {
  let cur = node
  for (;;) {
    const p = cur.parent
    if (!p) return cur
    if (ts.isJsxAttribute(p)) return p
    if (ts.isJsxExpression(p)) return ts.isJsxAttribute(p.parent) ? p.parent : p
    if (GROUP_PARENTS.has(p.kind)) {
      cur = p
      continue
    }
    return cur
  }
}

type Piece = { text: string; pos: number }
type StrEntry = {
  node: ts.Node
  text: string
  pieces: Piece[]
  ui: boolean
  kbd: boolean
  code: boolean
  noColour: boolean
  joinArg: boolean
  classScan: boolean
  styleKey: string
}

function hasAncestorTag(n: ts.Node, tags: Set<string>): boolean {
  for (let p = n.parent; p; p = p.parent) {
    if (ts.isJsxElement(p)) {
      const tag = p.openingElement.tagName.getText()
      if (tags.has(tag.replace(/^.*\./, ''))) return true
    }
  }
  return false
}
const KBD_TAGS = new Set(['Kbd', 'kbd'])
const CODE_TAGS = new Set(['Kbd', 'kbd', 'Code', 'code', 'pre', 'samp'])

function literalStyleValue(e: ts.Expression, allowZero: boolean): string | null {
  if (ts.isNumericLiteral(e)) return allowZero && Number(e.text) === 0 ? null : e.text
  if (ts.isPrefixUnaryExpression(e) && ts.isNumericLiteral(e.operand)) return e.getText()
  if (ts.isStringLiteral(e) || ts.isNoSubstitutionTemplateLiteral(e)) {
    const v = e.text.trim()
    if (/var\(/.test(v) || /^(?:inherit|initial|unset|revert|revert-layer)$/.test(v)) return null
    if (allowZero && /^(?:0(?:px)?|none)$/.test(v)) return null
    return v
  }
  return null
}

export function checkTs(source: string, file: string, config: Config): Finding[] {
  const kind = file.endsWith('.tsx') ? ts.ScriptKind.TSX : ts.ScriptKind.TS
  const sf = ts.createSourceFile(file, source, ts.ScriptTarget.Latest, true, kind)
  const acronyms = new Set(config.acronyms)
  const findings: Finding[] = []
  const lineOf = (pos: number) => sf.getLineAndCharacterOfPosition(pos).line + 1
  const add = (rule: Rule, line: number, text: string) => findings.push({ rule, file, line, text: short(text) })

  // Pass 1: const declarations, for "one step back".
  const consts = new Map<string, ts.Expression>()
  const identifiers: ts.Identifier[] = []
  const visitDecl = (n: ts.Node) => {
    if (
      ts.isVariableDeclaration(n) &&
      ts.isIdentifier(n.name) &&
      n.initializer &&
      ts.isVariableDeclarationList(n.parent) &&
      (n.parent.flags & ts.NodeFlags.Const) !== 0
    )
      consts.set(n.name.text, n.initializer)
    if (ts.isIdentifier(n)) identifiers.push(n)
    ts.forEachChild(n, visitDecl)
  }
  visitDecl(sf)
  const uiNodes = new Set<ts.Node>()
  const markUI = (e: ts.Node) => {
    let x = e
    while (ts.isParenthesizedExpression(x) || ts.isAsExpression(x) || ts.isSatisfiesExpression(x)) x = x.expression
    if (ts.isStringLiteral(x) || ts.isNoSubstitutionTemplateLiteral(x) || ts.isTemplateExpression(x)) uiNodes.add(x)
    else if (ts.isArrayLiteralExpression(x)) x.elements.forEach(markUI)
    else if (ts.isObjectLiteralExpression(x)) {
      for (const p of x.properties) if (ts.isPropertyAssignment(p)) markUI(p.initializer)
    } else if (ts.isConditionalExpression(x)) {
      markUI(x.whenTrue)
      markUI(x.whenFalse)
    }
  }
  for (const id of identifiers) {
    const init = consts.get(id.text)
    if (!init) continue
    const p = id.parent
    if (ts.isVariableDeclaration(p) && p.name === id) continue
    if ((ts.isPropertyAccessExpression(p) && p.name === id) || (ts.isPropertyAssignment(p) && p.name === id)) continue
    let e: ts.Node = id
    while (
      e.parent &&
      ((ts.isPropertyAccessExpression(e.parent) && e.parent.expression === e) ||
        (ts.isElementAccessExpression(e.parent) && e.parent.expression === e))
    )
      e = e.parent
    if (isUIPosition(e)) markUI(init)
  }

  // Class-name positions. The class rules read these, so a plain word in other text ("a light shadow",
  // "prices rise") is never taken for a class: `className` and props ending in `ClassName`, the arguments
  // of `cn()`, `cva()`, `clsx()` and the like, and one step back, the `const` or function of this file
  // that such a position names (a `cva` table, a helper). An exported `const` that is a string or a table
  // is a shared class list (`focusRing`, `SOFT`) and is read too, wherever it is used. Any other string is
  // read only when it can be nothing but a class list (`looksLikeClasses`).
  const classRoots = new Set<ts.Node>()
  const functions = new Map<string, ts.Node>()
  const isTable = (e: ts.Expression): boolean => {
    while (ts.isAsExpression(e) || ts.isSatisfiesExpression(e) || ts.isParenthesizedExpression(e)) e = e.expression
    return ts.isStringLiteral(e) || ts.isNoSubstitutionTemplateLiteral(e) || ts.isTemplateExpression(e) || ts.isObjectLiteralExpression(e) || ts.isArrayLiteralExpression(e)
  }
  const findRoots = (n: ts.Node): void => {
    if (ts.isJsxAttribute(n) && isClassProp(nameOf(n.name)) && n.initializer) classRoots.add(n.initializer)
    else if (ts.isPropertyAssignment(n) && isClassProp(nameOf(n.name))) classRoots.add(n.initializer)
    else if (ts.isCallExpression(n) && ts.isIdentifier(n.expression) && CLASS_CALLS.has(n.expression.text)) {
      for (const a of n.arguments) classRoots.add(a)
    } else if (
      ts.isVariableStatement(n) &&
      n.modifiers?.some((m) => m.kind === ts.SyntaxKind.ExportKeyword) &&
      (n.declarationList.flags & ts.NodeFlags.Const) !== 0
    ) {
      for (const d of n.declarationList.declarations) if (d.initializer && isTable(d.initializer)) classRoots.add(d.initializer)
    }
    if (ts.isFunctionDeclaration(n) && n.name && n.body) functions.set(n.name.text, n.body)
    ts.forEachChild(n, findRoots)
  }
  findRoots(sf)
  const inClassRoot = (n: ts.Node): boolean => {
    for (let p: ts.Node | undefined = n; p; p = p.parent) if (classRoots.has(p)) return true
    return false
  }
  // One step back, until nothing new is found (a table that names another table).
  for (let grew = true; grew; ) {
    grew = false
    for (const id of identifiers) {
      const target = consts.get(id.text) ?? functions.get(id.text)
      if (!target || classRoots.has(target)) continue
      const p = id.parent
      if (ts.isVariableDeclaration(p) && p.name === id) continue
      if ((ts.isPropertyAccessExpression(p) && p.name === id) || (ts.isPropertyAssignment(p) && p.name === id)) continue
      if (inClassRoot(id)) {
        classRoots.add(target)
        grew = true
      }
    }
  }

  // Pass 2: strings, style objects and JSX attributes.
  const entries: StrEntry[] = []
  const groups = new Map<ts.Node, StrEntry[]>()

  const register = (node: ts.StringLiteral | ts.NoSubstitutionTemplateLiteral | ts.TemplateExpression | ts.JsxText) => {
    const p = node.parent
    // Code that is never class names, colours or text.
    if (ts.isImportDeclaration(p) || ts.isExportDeclaration(p) || ts.isExternalModuleReference(p)) return
    if (ts.isLiteralTypeNode(p) || ts.isImportTypeNode(p)) return
    if ((ts.isPropertyAssignment(p) || ts.isPropertyDeclaration(p) || ts.isPropertySignature(p) || ts.isMethodDeclaration(p)) && p.name === node)
      return
    if (ts.isElementAccessExpression(p) && p.argumentExpression === node) return
    if (ts.isCallExpression(p) && ts.isIdentifier(p.expression) && p.expression.text === 'require') return

    let pieces: Piece[]
    let text: string
    if (ts.isJsxText(node)) {
      if (!node.text.trim()) return
      text = decodeEntities(node.text)
      pieces = [{ text, pos: node.getStart() }]
    } else if (ts.isTemplateExpression(node)) {
      pieces = [{ text: node.head.text, pos: node.head.getStart() + 1 }]
      text = node.head.text
      for (const span of node.templateSpans) {
        pieces.push({ text: span.literal.text, pos: span.literal.getStart() + 1 })
        text += `\${…}${span.literal.text}`
      }
    } else {
      const jsxAttr = ts.isJsxAttribute(p) && ts.isStringLiteral(node)
      text = jsxAttr ? decodeEntities(node.text) : node.text
      pieces = [{ text, pos: node.getStart() + 1 }]
    }

    const ui = ts.isJsxText(node) || uiNodes.has(node) || isUIPosition(node)
    let noColour = false
    let joinArg = false
    let styleKey = ''
    // Climb through wrappers to the owner of the value.
    let cur: ts.Node = node
    while (
      cur.parent &&
      (ts.isParenthesizedExpression(cur.parent) ||
        ts.isConditionalExpression(cur.parent) ||
        ts.isAsExpression(cur.parent) ||
        (ts.isBinaryExpression(cur.parent) && cur.parent.operatorToken.kind !== ts.SyntaxKind.PlusToken) ||
        ts.isJsxExpression(cur.parent))
    )
      cur = cur.parent
    const owner = cur.parent
    if (owner) {
      if (ts.isJsxAttribute(owner) && NO_COLOUR_ATTRS.has(nameOf(owner.name))) noColour = true
      if (ts.isPropertyAssignment(owner) && NO_COLOUR_ATTRS.has(nameOf(owner.name))) noColour = true
      if (ts.isPropertyAssignment(owner) && STYLE_KEYS.has(nameOf(owner.name))) styleKey = nameOf(owner.name)
      if (ts.isCallExpression(owner) && ts.isPropertyAccessExpression(owner.expression)) {
        const m = owner.expression.name.text
        if (SELECTOR_CALLS.has(m)) noColour = true
        if (m === 'join' && owner.arguments[0] === cur) joinArg = true
      }
    }
    const entry: StrEntry = {
      node,
      text,
      pieces,
      ui,
      kbd: hasAncestorTag(node, KBD_TAGS),
      code: hasAncestorTag(node, CODE_TAGS),
      noColour,
      joinArg,
      classScan: !ui && !ts.isJsxText(node) && !styleKey && (inClassRoot(node) || looksLikeClasses(text)),
      styleKey,
    }
    entries.push(entry)
    if (entry.classScan) {
      const root = groupRoot(node)
      const list = groups.get(root)
      if (list) list.push(entry)
      else groups.set(root, [entry])
    }
  }

  const checkStyleProp = (p: ts.PropertyAssignment) => {
    const key = nameOf(p.name)
    const v = p.initializer
    const line = lineOf(p.getStart())
    const str = ts.isStringLiteral(v) || ts.isNoSubstitutionTemplateLiteral(v) ? v.text : null
    if (TYPE_STYLE_KEYS.has(key) && literalStyleValue(v, false) !== null) add('type-scale', line, p.getText())
    if (/Radius$/.test(key) && literalStyleValue(v, true) !== null) add('shape-scale', line, p.getText())
    if (key === 'boxShadow' && (str === null ? literalStyleValue(v, true) !== null : !onlyVars(str) && str.trim() !== 'none'))
      add('shape-scale', line, p.getText())
    if (str === null) return
    if (key === 'textTransform' && /uppercase/.test(str)) add('caps-label', line, p.getText())
    if ((key === 'fontVariant' || key === 'fontVariantCaps') && /small-caps/.test(str)) add('caps-label', line, p.getText())
    if ((key === 'transition' || key === 'transitionProperty') && /(?:^|,)\s*all(?:\s|,|$)/.test(str))
      add('transition-all', line, p.getText())
    if (key === 'filter' && /blur\(/.test(str)) add('legacy-effect', line, p.getText())
    if ((key === 'backdropFilter' || key === 'WebkitBackdropFilter' || key === 'textShadow') && str.trim() !== 'none')
      add('legacy-effect', line, p.getText())
    if (STYLE_COLOUR_KEY.test(key) && namedColoursIn(str).length) add('raw-colour', line, p.getText())
  }

  const visit = (n: ts.Node): void => {
    if (ts.isStringLiteral(n) || ts.isNoSubstitutionTemplateLiteral(n) || ts.isJsxText(n)) {
      register(n)
      return
    }
    if (ts.isTemplateExpression(n)) {
      register(n)
      for (const span of n.templateSpans) visit(span.expression)
      return
    }
    if (ts.isPropertyAssignment(n)) checkStyleProp(n)
    if (ts.isJsxAttribute(n) && COLOUR_ATTRS.has(nameOf(n.name)) && n.initializer && ts.isStringLiteral(n.initializer)) {
      if (namedColoursIn(n.initializer.text).length) add('raw-colour', lineOf(n.getStart()), n.getText())
    }
    ts.forEachChild(n, visit)
  }
  visit(sf)

  // Per string: text rules and single-class rules.
  for (const e of entries) {
    const startLine = lineOf(e.node.getStart())
    const display = ts.isJsxText(e.node) ? e.text : e.node.getText()
    const lineOfMatch = (re: RegExp): number => {
      for (const piece of e.pieces) {
        const m = re.exec(piece.text)
        if (m) return lineOf(piece.pos) + (piece.text.slice(0, m.index).match(/\n/g)?.length ?? 0)
      }
      return startLine
    }
    const textLine = ts.isJsxText(e.node) ? lineOfMatch(/\S/) : startLine
    // 1: typed capitals in UI text.
    if (e.ui && !e.code && capsWords(e.text, acronyms).length) add('caps-label', textLine, display)
    // 2: arrow characters anywhere (not in Kbd); -> and => in UI text.
    if (!e.kbd && ARROWS.test(e.text)) add('arrow-in-action', lineOfMatch(ARROWS), display)
    else if (e.ui && /->|=>/.test(e.text)) add('arrow-in-action', textLine, display)
    // 6: dots anywhere (a mask of bullets is fine); spaced pipe and em dash in UI text or a join.
    if (hasDots(e.text)) add('dot-join', lineOfMatch(DOTS), display)
    else if ((e.ui || e.joinArg) && SPACED_SEP.test(e.text)) add('dot-join', textLine, display)
    if (e.ui) continue

    // Classes, then colours and effects written as CSS inside strings.
    let rest = e.text
    if (e.classScan) {
      for (const piece of e.pieces) {
        for (const m of piece.text.matchAll(/\S+/g)) {
          const tok = parseClass(m[0])
          const rules = classRules(tok)
          if (!rules.length) continue
          const line = lineOf(piece.pos) + (piece.text.slice(0, m.index).match(/\n/g)?.length ?? 0)
          for (const r of rules) add(r, line, m[0])
          if (rules.includes('raw-colour') || rules.includes('token-opacity')) rest = rest.split(m[0]).join(' ')
        }
      }
    }
    if (!e.noColour) {
      for (const h of rest.match(HEX) ?? []) add('raw-colour', lineOfMatch(new RegExp(escapeRe(h))), h)
      for (const fn of colourFnLiteral(rest)) add('raw-colour', lineOfMatch(/\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\(/), fn)
    }
    if (COLOR_MIX.test(rest)) add('token-opacity', lineOfMatch(COLOR_MIX), display)
    if (GRADIENT.test(e.text)) add('legacy-effect', lineOfMatch(GRADIENT), display)
  }

  // Per class list: rules 4 and 9 (ring as border).
  for (const [root, list] of groups) {
    const toks: { tok: ClassToken; line: number }[] = []
    for (const e of list) {
      for (const piece of e.pieces) {
        for (const m of piece.text.matchAll(/\S+/g)) {
          toks.push({
            tok: parseClass(m[0]),
            line: lineOf(piece.pos) + (piece.text.slice(0, m.index).match(/\n/g)?.length ?? 0),
          })
        }
      }
    }
    let hasFocusRing = false
    const findRing = (n: ts.Node): void => {
      if (hasFocusRing) return
      if (ts.isIdentifier(n) && n.text === 'focusRing') hasFocusRing = true
      else ts.forEachChild(n, findRing)
    }
    findRing(root)
    let tabIndexMinusOne = false
    if (ts.isJsxAttribute(root) && ts.isJsxAttributes(root.parent)) {
      for (const a of root.parent.properties) {
        if (ts.isJsxAttribute(a) && nameOf(a.name) === 'tabIndex' && a.initializer) {
          const t = a.initializer.getText().replace(/[{}\s'"]/g, '')
          if (t === '-1' || /(?:^|[?:])-1(?:$|[?:])/.test(t)) tabIndexMinusOne = true
        }
      }
    }
    const res = classListFindings(
      toks.map((t) => t.tok),
      { hasFocusRing, tabIndexMinusOne },
    )
    for (const r of res) {
      const at = toks.find((t) => t.tok === r.tok)
      add(r.rule, at?.line ?? lineOf(root.getStart()), r.text)
    }
  }
  return findings
}

// ---------------------------------------------------------------------------------------------
// CSS

type CssFrame = { at: string; selector: string; line: number; decls: { prop: string; value: string }[] }

export function checkCss(source: string, file: string, scope: string): Finding[] {
  const findings: Finding[] = []
  const add = (rule: Rule, line: number, text: string) => findings.push({ rule, file, line, text: short(text) })
  const src = source.replace(/\/\*[\s\S]*?\*\//g, (m) => m.replace(/[^\n]/g, ' '))
  const lineStarts = [0]
  for (let i = 0; i < src.length; i++) if (src[i] === '\n') lineStarts.push(i + 1)
  const lineOf = (pos: number) => {
    let lo = 0
    let hi = lineStarts.length - 1
    while (lo < hi) {
      const mid = (lo + hi + 1) >> 1
      if ((lineStarts[mid] ?? 0) <= pos) lo = mid
      else hi = mid - 1
    }
    return lo + 1
  }
  const stack: CssFrame[] = []
  const rules: CssFrame[] = []
  const pendingOutline: { selector: string; line: number; text: string }[] = []
  const currentSelector = () => {
    for (let k = stack.length - 1; k >= 0; k--) {
      const f = stack[k] as CssFrame
      if (!f.at) return f.selector
    }
    return ''
  }

  const statement = (raw: string, startPos: number) => {
    const lead = raw.length - raw.trimStart().length
    const text = raw.trim()
    if (!text) return
    const line = lineOf(startPos + lead)
    if (text.startsWith('@')) {
      if (/^@apply\s/.test(text)) {
        const toks = text.slice(6).trim().split(/\s+/).map(parseClass)
        for (const t of toks) for (const r of classRules(t)) add(r, line, t.raw)
        for (const r of classListFindings(toks, { hasFocusRing: false, tabIndexMinusOne: false }))
          add(r.rule, line, r.text)
      }
      return
    }
    const colon = text.indexOf(':')
    if (colon < 0) return
    const prop = text.slice(0, colon).trim().toLowerCase()
    const value = text.slice(colon + 1).trim()
    const decl = `${prop}: ${value}`
    const selector = currentSelector()
    const frame = stack[stack.length - 1]
    if (frame) frame.decls.push({ prop, value })
    const isLiteral = (allowZero: boolean) =>
      !/var\(/.test(value) &&
      !/^(?:inherit|initial|unset|revert|revert-layer)$/.test(value) &&
      !(allowZero && /^(?:0(?:px)?|none)$/.test(value))
    const inFocusVisible = selector.includes(':focus-visible')

    // 1
    if (prop === 'text-transform' && /uppercase/.test(value)) add('caps-label', line, decl)
    if (prop === 'font-variant-caps' && value !== 'normal') add('caps-label', line, decl)
    if (prop === 'font-variant' && /small-caps/.test(value)) add('caps-label', line, decl)
    // 3
    if ((prop === 'transition' || prop === 'transition-property') && /(?:^|,)\s*all(?:\s|,|$)/.test(value))
      add('transition-all', line, decl)
    // 4
    if (
      (prop === 'outline' && /^(?:none|0(?:px)?)(?:\s|$)/.test(value)) ||
      (prop === 'outline-width' && /^0(?:px)?$/.test(value)) ||
      (prop === 'outline-style' && value === 'none')
    )
      pendingOutline.push({ selector, line, text: decl })
    // 5
    const plain = value.replace(/url\([^)]*\)/g, ' ')
    if (HEX_ONE.test(plain)) add('raw-colour', line, decl)
    if (colourFnLiteral(plain).length) add('raw-colour', line, decl)
    if (
      /^(?:color|fill|stroke|stop-color|flood-color|lighting-color|caret-color|accent-color|background|outline|border(?:-[a-z]+)*|box-shadow|text-shadow|[a-z-]*-color|--[\w-]+)$/.test(
        prop,
      ) &&
      namedColoursIn(value).length
    )
      add('raw-colour', line, decl)
    // 2 and 6: characters inside CSS strings (`content`).
    const strings = (value.match(/(['"])(?:\\.|(?!\1).)*\1/g) ?? []).join(' ')
    if (strings) {
      if (ARROWS.test(strings)) add('arrow-in-action', line, decl)
      if (hasDots(strings)) add('dot-join', line, decl)
    }
    // 7
    if (/^(?:font-size|font-family|font-weight|line-height|letter-spacing|word-spacing)$/.test(prop) && isLiteral(false))
      add('type-scale', line, decl)
    // 8
    if ((prop === 'backdrop-filter' || prop === '-webkit-backdrop-filter') && value !== 'none') add('legacy-effect', line, decl)
    if (prop === 'filter' && /blur\(/.test(value)) add('legacy-effect', line, decl)
    if (GRADIENT.test(value)) add('legacy-effect', line, decl)
    if (prop === 'text-shadow' && value !== 'none') add('legacy-effect', line, decl)
    // 9
    if (/^border(?:-[a-z]+)*-radius$/.test(prop) && isLiteral(true)) add('shape-scale', line, decl)
    if (prop === 'box-shadow' && !inFocusVisible && value !== 'none') {
      if (!onlyVars(value)) add('shape-scale', line, decl)
    }
    // 10
    if (COLOR_MIX.test(value)) add('token-opacity', line, decl)
  }

  let start = 0
  let depth = 0
  for (let i = 0; i < src.length; i++) {
    const ch = src[i]
    if (ch === '"' || ch === "'") {
      for (i++; i < src.length && src[i] !== ch; i++) if (src[i] === '\\') i++
      continue
    }
    if (ch === '(') depth++
    else if (ch === ')') depth = Math.max(0, depth - 1)
    else if (depth > 0) continue
    else if (ch === '{') {
      const raw = src.slice(start, i)
      const prelude = raw.trim()
      const line = lineOf(start + (raw.length - raw.trimStart().length))
      if (prelude.startsWith('@')) {
        const at = (prelude.split(/\s+/)[0] ?? '@').toLowerCase()
        if (/^@(?:-webkit-)?keyframes$/.test(at) && scope !== 'core') add('legacy-effect', line, prelude)
        stack.push({ at, selector: '', line, decls: [] })
      } else {
        const parent = currentSelector()
        const selector = parent
          ? prelude
              .split(',')
              .map((part) => (part.includes('&') ? part.replace(/&/g, parent) : `${parent} ${part.trim()}`))
              .join(',')
          : prelude
        if (V3_SELECTOR.test(selector)) add('legacy-effect', line, prelude)
        const frame: CssFrame = { at: '', selector, line, decls: [] }
        stack.push(frame)
        rules.push(frame)
      }
      start = i + 1
    } else if (ch === ';') {
      statement(src.slice(start, i), start)
      start = i + 1
    } else if (ch === '}') {
      statement(src.slice(start, i), start)
      stack.pop()
      start = i + 1
    }
  }
  statement(src.slice(start), start)

  // Rule 4 in CSS: the same selector needs a :focus-visible rule that sets outline or box-shadow.
  const key = (sel: string) =>
    sel
      .replace(/:not\(:focus-visible\)/g, '')
      .replace(/:focus(?:-visible|-within)?/g, '')
      .replace(/\s+/g, ' ')
      .trim()
  const ringed = new Set<string>()
  for (const r of rules) {
    const sets = r.decls.some(
      (d) =>
        (d.prop === 'outline' && !/^(?:none|0(?:px)?)(?:\s|$)/.test(d.value)) ||
        (d.prop === 'outline-width' && !/^0(?:px)?$/.test(d.value)) ||
        (d.prop === 'box-shadow' && d.value !== 'none'),
    )
    if (!sets) continue
    for (const part of r.selector.split(',')) if (part.includes(':focus-visible')) ringed.add(key(part))
  }
  for (const p of pendingOutline) {
    const parts = p.selector.split(',').map(key)
    if (!parts.length || !parts.every((k) => ringed.has(k))) add('focus-ring', p.line, p.text)
  }
  return findings
}

// ---------------------------------------------------------------------------------------------
// One file

/** Checks one file's text. `file` is the path relative to the scope's root (`src/x.tsx`, `ui/x.tsx`). */
export function checkSource(
  source: string,
  file: string,
  opts: { scope: string; config?: Config },
): Finding[] {
  const config = opts.config ?? getDefaultConfig()
  const raw = file.endsWith('.css')
    ? checkCss(source, file, opts.scope)
    : checkTs(source, file, config)
  const seen = new Set<string>()
  const out: Finding[] = []
  for (const f of raw) {
    const k = `${f.rule}\u0000${f.line}\u0000${f.text}`
    if (seen.has(k) || isExcepted(f, opts.scope, config)) continue
    seen.add(k)
    out.push(f)
  }
  return out.sort((a, b) => a.line - b.line || RULES.indexOf(a.rule) - RULES.indexOf(b.rule))
}

// ---------------------------------------------------------------------------------------------
// Scopes and files

export type ScopeSpec = { name: string; root: string; dirs: string[]; baseline: string }

const SKIP_FILES = [
  '**/*.test.ts',
  '**/*.test.tsx',
  '**/*.spec.ts',
  '**/*.spec.tsx',
  '**/*.d.ts',
  '**/fixtures/**',
  '**/fixtures.{ts,tsx}',
  '**/__mocks__/**',
  '**/vitest.setup.ts',
  '**/test-utils.{ts,tsx}',
  '**/testing.{ts,tsx}',
].map(globToRegExp)
const SKIP_CORE = ['src/features.generated.ts', 'sdk/src/testing.ts']

export function listFiles(spec: ScopeSpec): string[] {
  const out: string[] = []
  const walk = (abs: string) => {
    for (const name of readdirSync(abs)) {
      if (name === 'node_modules' || name === 'dist' || name.startsWith('.')) continue
      const p = join(abs, name)
      if (statSync(p).isDirectory()) walk(p)
      else if (/\.(?:ts|tsx|css)$/.test(name)) {
        const rel = relative(spec.root, p).split(sep).join('/')
        if (SKIP_FILES.some((re) => re.test(rel))) continue
        if (spec.name === 'core' && SKIP_CORE.includes(rel)) continue
        out.push(rel)
      }
    }
  }
  for (const d of spec.dirs) if (existsSync(join(spec.root, d))) walk(join(spec.root, d))
  return out.sort()
}

export function checkScope(spec: ScopeSpec, config: Config): Finding[] {
  const out: Finding[] = []
  for (const file of listFiles(spec)) {
    out.push(...checkSource(readFileSync(join(spec.root, file), 'utf8'), file, { scope: spec.name, config }))
  }
  return out
}

function moduleDir(featuresDir: string, name: string): string {
  const prefixed = join(featuresDir, `hub-${name}`)
  return existsSync(prefixed) ? prefixed : join(featuresDir, name)
}

export function scopeSpec(name: string, webDir: string, featuresDir: string, root?: string): ScopeSpec {
  if (name === 'core') {
    const r = root ?? webDir
    return { name, root: r, dirs: ['src', 'sdk/src'], baseline: join(r, 'design-check.baseline.json') }
  }
  const r = root ?? moduleDir(featuresDir, name)
  return { name, root: r, dirs: ['ui'], baseline: join(r, 'design-check.baseline.json') }
}

export function allScopes(webDir: string, featuresDir: string): ScopeSpec[] {
  const out = [scopeSpec('core', webDir, featuresDir)]
  if (!existsSync(featuresDir)) return out
  for (const d of readdirSync(featuresDir).sort()) {
    const dir = join(featuresDir, d)
    if (!existsSync(join(dir, 'ui')) || !statSync(join(dir, 'ui')).isDirectory()) continue
    const name = d.replace(/^hub-/, '')
    out.push({ name, root: dir, dirs: ['ui'], baseline: join(dir, 'design-check.baseline.json') })
  }
  return out
}

// ---------------------------------------------------------------------------------------------
// Baselines

export function readBaseline(path: string): Baseline | null {
  if (!existsSync(path)) return null
  const raw = JSON.parse(readFileSync(path, 'utf8')) as Partial<Baseline>
  if (raw.version !== 1 || typeof raw.allowed !== 'object' || raw.allowed === null)
    throw new Error(`${path}: expected { "version": 1, "allowed": { … } }`)
  return { version: 1, allowed: raw.allowed }
}

export function countFindings(findings: Finding[]): Record<string, Partial<Record<Rule, number>>> {
  const out: Record<string, Partial<Record<Rule, number>>> = {}
  for (const f of findings) {
    const byRule = (out[f.file] ??= {})
    byRule[f.rule] = (byRule[f.rule] ?? 0) + 1
  }
  return out
}

export type Evaluation = { enforced: boolean; failing: Finding[]; stale: Stale[]; ok: boolean }

export function evaluate(findings: Finding[], baseline: Baseline | null): Evaluation {
  if (!baseline) return { enforced: false, failing: [], stale: [], ok: true }
  const counts = countFindings(findings)
  const over = new Set<string>()
  for (const [file, byRule] of Object.entries(counts)) {
    for (const [rule, n] of Object.entries(byRule)) {
      if ((n ?? 0) > (baseline.allowed[file]?.[rule as Rule] ?? 0)) over.add(`${file}\u0000${rule}`)
    }
  }
  const failing = findings.filter((f) => over.has(`${f.file}\u0000${f.rule}`))
  const stale: Stale[] = []
  for (const [file, byRule] of Object.entries(baseline.allowed)) {
    for (const [rule, allowed] of Object.entries(byRule)) {
      const found = counts[file]?.[rule as Rule] ?? 0
      if (found < (allowed ?? 0)) stale.push({ file, rule: rule as Rule, allowed: allowed ?? 0, found })
    }
  }
  return { enforced: true, failing, stale, ok: failing.length === 0 && stale.length === 0 }
}

/** Lowers a baseline to today's counts. Never raises a number and never adds a file. */
export function lowerBaseline(baseline: Baseline, findings: Finding[]): Baseline {
  const counts = countFindings(findings)
  const allowed: Baseline['allowed'] = {}
  for (const file of Object.keys(baseline.allowed).sort()) {
    const byRule = baseline.allowed[file] ?? {}
    const next: Partial<Record<Rule, number>> = {}
    for (const rule of RULES) {
      const a = byRule[rule]
      if (a === undefined) continue
      const n = Math.min(a, counts[file]?.[rule] ?? 0)
      if (n > 0) next[rule] = n
    }
    if (Object.keys(next).length) allowed[file] = next
  }
  return { version: 1, allowed }
}

function baselineFrom(findings: Finding[]): Baseline {
  const counts = countFindings(findings)
  const allowed: Baseline['allowed'] = {}
  for (const file of Object.keys(counts).sort()) {
    const next: Partial<Record<Rule, number>> = {}
    for (const rule of RULES) {
      const n = counts[file]?.[rule]
      if (n) next[rule] = n
    }
    allowed[file] = next
  }
  return { version: 1, allowed }
}

function writeBaseline(path: string, b: Baseline): void {
  writeFileSync(path, `${JSON.stringify(b, null, 2)}\n`)
}

// ---------------------------------------------------------------------------------------------
// Command line

export type RunIO = { webDir?: string; featuresDir?: string; out?: (line: string) => void }

type Args = { json: boolean; scope?: string; root?: string; update: boolean; init: boolean }

function parseArgs(argv: string[]): Args | string {
  const a: Args = { json: false, update: false, init: false }
  for (let i = 0; i < argv.length; i++) {
    const x = argv[i]
    if (x === '--json') a.json = true
    else if (x === '--update-baseline') a.update = true
    else if (x === '--init-baseline') a.init = true
    else if (x === '--scope' || x === '--root') {
      const v = argv[++i]
      if (!v || v.startsWith('--')) return `${x} needs a value`
      if (x === '--scope') a.scope = v
      else a.root = v
    } else if (x?.startsWith('--scope=')) a.scope = x.slice(8)
    else if (x?.startsWith('--root=')) a.root = x.slice(7)
    else return `unknown option ${x}`
  }
  if (a.root && !a.scope) return '--root needs --scope'
  if (a.init && !a.scope) return '--init-baseline needs --scope <name>'
  if (a.init && a.update) return 'use --init-baseline or --update-baseline, not both'
  return a
}

/** Runs the check like the command line does and returns the exit code (0 ok, 1 fail, 2 usage). */
export function run(argv: string[], io: RunIO = {}): number {
  const webDir = io.webDir ?? WEB_DIR
  const featuresDir = io.featuresDir ?? resolve(webDir, '..', 'features')
  const out = io.out ?? ((line: string) => console.log(line))
  const repo = resolve(webDir, '..')
  const show = (p: string) => {
    const r = relative(repo, p)
    return r && !r.startsWith('..') && !isAbsolute(r) ? r.split(sep).join('/') : p
  }

  const args = parseArgs(argv)
  if (typeof args === 'string') {
    out(`design-check: ${args}`)
    out('usage: design-check [--scope <name> [--root <dir>]] [--json] [--update-baseline | --init-baseline]')
    return 2
  }
  let config: Config
  try {
    config = loadConfig(webDir)
  } catch (err) {
    out(`design-check: ${(err as Error).message}`)
    return 2
  }

  let specs: ScopeSpec[]
  if (args.scope) {
    const spec = scopeSpec(args.scope, webDir, featuresDir, args.root ? resolve(args.root) : undefined)
    if (!spec.dirs.some((d) => existsSync(join(spec.root, d)))) {
      out(`design-check: scope "${args.scope}" has no UI folder under ${spec.root}`)
      return 2
    }
    specs = [spec]
  } else specs = allScopes(webDir, featuresDir)

  if (args.init) {
    const spec = specs[0] as ScopeSpec
    if (existsSync(spec.baseline)) {
      out(`design-check  ${spec.name}  refused: ${show(spec.baseline)} already exists (use --update-baseline to lower it)`)
      return 1
    }
    const findings = checkScope(spec, config)
    writeBaseline(spec.baseline, baselineFrom(findings))
    out(`design-check  ${spec.name}  wrote ${show(spec.baseline)}: ${findings.length} findings in ${new Set(findings.map((f) => f.file)).size} files`)
    return 0
  }

  let code = 0
  const json: { name: string; enforced: boolean; ok: boolean; findings: Finding[]; stale: Stale[] }[] = []
  for (const spec of specs) {
    let baseline: Baseline | null
    try {
      baseline = readBaseline(spec.baseline)
    } catch (err) {
      out(`design-check: ${(err as Error).message}`)
      return 2
    }
    const findings = checkScope(spec, config)
    const ev = evaluate(findings, baseline)

    if (args.update) {
      if (!baseline) {
        if (args.scope) out(`design-check  ${spec.name}  (no baseline: nothing to lower)`)
        continue
      }
      out(`design-check  ${spec.name}  (baseline: ${show(spec.baseline)})`)
      if (ev.failing.length) {
        printFindings(ev.failing, out)
        out(`  refused: ${ev.failing.length} findings are over the baseline; numbers never go up. Fix them first.`)
        code = 1
        continue
      }
      writeBaseline(spec.baseline, lowerBaseline(baseline, findings))
      out(`  baseline lowered (${ev.stale.length} entries changed). OK`)
      continue
    }

    if (!ev.ok) code = 1
    const files = (list: Finding[]) => new Set(list.map((f) => f.file)).size
    if (args.json) {
      json.push({ name: spec.name, enforced: ev.enforced, ok: ev.ok, findings: ev.enforced ? ev.failing : findings, stale: ev.stale })
      continue
    }
    if (!ev.enforced) {
      out(`design-check  ${spec.name}  (no baseline: report only)`)
      if (args.scope) {
        printFindings(findings, out)
        out(`${findings.length} findings in ${files(findings)} files. Report only`)
      } else {
        const counts = RULES.map((r) => [r, findings.filter((f) => f.rule === r).length] as const)
          .filter(([, n]) => n > 0)
          .map(([r, n]) => `${r} ${n}`)
          .join('  ')
        out(`  ${counts ? `${counts}   ` : ''}${findings.length} findings in ${files(findings)} files`)
      }
      continue
    }
    out(`design-check  ${spec.name}  (baseline: ${show(spec.baseline)})`)
    printFindings(ev.failing, out)
    for (const s of ev.stale) {
      out(`  baseline is stale  ${s.file}  ${s.rule}: allowed ${s.allowed}, found ${s.found}`)
    }
    if (ev.stale.length) out('                 run `pnpm design-check --update-baseline` to lower it')
    if (ev.ok) out(`${findings.length} findings, all in the baseline. OK`)
    else if (ev.failing.length)
      out(`${ev.failing.length} findings in ${files(ev.failing)} files. FAIL${ev.stale.length ? ' (and the baseline is stale)' : ''}`)
    else out('baseline is stale. FAIL')
  }
  if (args.json && !args.update) out(JSON.stringify({ scopes: json }, null, 2))
  return code
}

function printFindings(list: Finding[], out: (line: string) => void): void {
  const width = Math.min(48, Math.max(0, ...list.map((f) => `${f.file}:${f.line}`.length)))
  for (const f of list) {
    out(`  ${f.rule.padEnd(14)} ${`${f.file}:${f.line}`.padEnd(width)}   ${f.text}`)
    out(`  ${' '.repeat(14)} ${HINTS[f.rule]}`)
  }
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  process.exitCode = run(process.argv.slice(2))
}
