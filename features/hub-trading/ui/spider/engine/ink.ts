// Canvas colours, shared by the stage and the spider styles. The stage stays dark in every theme
// (these are not theme tokens on purpose).

import type { Rgb } from './families'

export const INK = {
  bg: '#020507',
  teal: '#35e8d3',
  leg: '#c8fff6',
  red: '#ff5a64',
  grey: '#66737b',
  amber: '#f6b23c',
  pink: '#ff5f9e',
  ice: '#cfe9ff',
  core: '#ff4d7a',
  text: '#d9efec',
  text2: '#7d9895',
  text3: '#4f6663',
}

export const TEAL: Rgb = [53, 232, 211]
export const RED: Rgb = [255, 90, 100]
export const GREY: Rgb = [120, 136, 145]
export const CORE: Rgb = [255, 77, 122]
export const WHITE: Rgb = [235, 255, 252]

export const MONO = 'ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas, "DejaVu Sans Mono", "Liberation Mono", monospace'
