/** The brand mark: the house of the favicon on a flat square in the theme's accent. Decorative. */
export default function Logo({ size = 24 }: { size?: number }) {
  return (
    <span
      aria-hidden="true"
      className="inline-flex shrink-0 items-center justify-center rounded-md bg-accent text-accent-fg"
      style={{ width: size, height: size }}
    >
      <svg viewBox="0 0 32 32" width={size} height={size} fill="currentColor">
        <path d="M8 16.5 16 9l8 7.5V24h-5v-5h-6v5H8z" />
      </svg>
    </span>
  )
}
