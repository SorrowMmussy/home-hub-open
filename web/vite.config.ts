/// <reference types="vitest/config" />
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'

const here = (p: string) => fileURLToPath(new URL(p, import.meta.url))

// Feature UIs live outside web/ (../features/<name>/ui), so bare imports from them cannot walk up
// to web/node_modules. Point the shared packages at the one copy here (also avoids two Reacts).
const shared = [
  'react',
  'react-dom',
  'react-router-dom',
  '@tanstack/react-query',
  'lucide-react',
]

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: [
      { find: /^@homehub\/sdk$/, replacement: here('./sdk/src/index.ts') },
      ...shared.map((pkg) => ({
        find: new RegExp(`^${pkg.replace('/', '\\/')}(\\/.*)?$`),
        replacement: here(`./node_modules/${pkg}`) + '$1',
      })),
    ],
  },
  server: {
    port: 5173,
    // HUB_API points the dev server at another backend, for example a throwaway test stack.
    proxy: { '/api': process.env.HUB_API ?? 'http://127.0.0.1:8100' },
    fs: { allow: [here('..')] },
  },
  build: { outDir: 'dist', emptyOutDir: true, sourcemap: false },
  test: {
    environment: 'jsdom',
    setupFiles: ['./vitest.setup.ts'],
    include: ['src/**/*.test.{ts,tsx}', 'sdk/src/**/*.test.{ts,tsx}', 'scripts/**/*.test.ts'],
    css: false,
  },
})
