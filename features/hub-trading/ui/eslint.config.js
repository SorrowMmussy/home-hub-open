// Lint config for the UI: the same rules as the core web app (web/eslint.config.js).
// The plugins resolve from the core checkout, like everything else here (override with HOMEHUB_CORE).
// Run from this folder: ../../../web/node_modules/.bin/eslint .
import { createRequire } from 'node:module'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const web = path.join(path.resolve(here, process.env.HOMEHUB_CORE || '../../..'), 'web')
const require = createRequire(path.join(web, 'package.json'))
const load = async (name) => (await import(pathToFileURL(require.resolve(name)).href)).default

const js = await load('@eslint/js')
const reactHooks = await load('eslint-plugin-react-hooks')
const globals = await load('globals')
const tseslint = await load('typescript-eslint')

export default tseslint.config(
  { ignores: ['node_modules', 'dist'] },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  reactHooks.configs.flat.recommended,
  {
    files: ['**/*.{ts,tsx,js,mjs}'],
    languageOptions: { globals: { ...globals.browser, ...globals.node } },
    rules: {
      '@typescript-eslint/consistent-type-imports': 'error',
    },
  },
)
