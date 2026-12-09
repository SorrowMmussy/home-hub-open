// Test config for the UI. This repo has no node_modules of its own: the SDK source and every
// shared package (react, react-query, testing-library, ...) resolve from the core checkout.
// Override the location with HOMEHUB_CORE (default: ../.. next to this repo).
import { fileURLToPath } from 'node:url'
import path from 'node:path'

const here = path.dirname(fileURLToPath(import.meta.url))
const core = path.resolve(here, process.env.HOMEHUB_CORE ?? '../..')
const web = path.join(core, 'web')
const modules = path.join(web, 'node_modules')

const shared = [
  'react',
  'react-dom',
  'react-router-dom',
  '@tanstack/react-query',
  'lucide-react',
  '@testing-library/react',
  '@testing-library/jest-dom',
  '@testing-library/user-event',
  'vitest',
]

export default {
  // Allow files outside this repo (the SDK) and keep a single copy of React.
  resolve: {
    alias: [
      { find: /^@homehub\/sdk$/, replacement: path.join(web, 'sdk/src/index.ts') },
      ...shared.map((pkg) => ({
        find: new RegExp(`^${pkg.replace('/', '\\/')}(\\/.*)?$`),
        replacement: path.join(modules, pkg) + '$1',
      })),
    ],
  },
  server: { fs: { allow: [here, core] } },
  test: {
    environment: 'jsdom',
    setupFiles: ['./ui/vitest.setup.ts'],
    include: ['ui/**/*.test.{ts,tsx}'],
    css: false,
  },
}
