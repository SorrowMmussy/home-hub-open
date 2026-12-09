// UI tests for the module. Nothing is installed in this repo: the SDK source and every npm package
// come from the core checkout next to it (../../web). See "Develop" in the README.
// No imports on purpose: `vite`/`vitest` are not resolvable from here, only from the core.
const core = new URL('../../web/', import.meta.url).pathname
const sdk = `${core}sdk/src/index.ts`

// Packages the module's UI (and its tests) import. Pointing them at the core's single copy also
// avoids two Reacts, the same trick the core's vite.config.ts uses for feature code.
const shared = [
  'react',
  'react-dom',
  'react-router-dom',
  '@tanstack/react-query',
  'lucide-react',
  '@testing-library/react',
  '@testing-library/user-event',
  '@testing-library/jest-dom',
  '@testing-library/dom',
]

export default {
  resolve: {
    alias: [
      { find: /^@homehub\/sdk$/, replacement: sdk },
      ...shared.map((pkg) => ({
        find: new RegExp(`^${pkg.replace('/', '\\/')}(\\/.*)?$`),
        replacement: `${core}node_modules/${pkg}$1`,
      })),
    ],
  },
  server: { fs: { allow: ['.', core, `${core}../`] } },
  esbuild: { jsx: 'automatic' },
  test: {
    environment: 'jsdom',
    setupFiles: ['./vitest.setup.ts'],
    include: ['ui/**/*.test.{ts,tsx}'],
    css: false,
  },
}
