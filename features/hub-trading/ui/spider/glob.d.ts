// `import.meta.glob` is Vite's (the page is built by the core's Vite, the tests run in Vitest). This
// repo type-checks without Vite's own types, so the one form in use is declared here.
interface ImportMeta {
  glob<T = unknown>(pattern: string, options: { eager: true }): Record<string, T>
}
