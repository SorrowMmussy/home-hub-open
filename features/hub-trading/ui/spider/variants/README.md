# Spider styles

A style is the creature that crawls over the map on the Spider page. Each folder here with an
`index.ts` is one style and is found by itself (`index.ts` in this folder). There is one today:
`globe`. `plain.ts` is a bare dot for tests and the smallest example.

Everything else (the galaxy, the camera, the pace, labels, chips) lives in `../engine` and is the
same for every style.

## Add a style

`<id>/index.ts`, default export:

```ts
const style: SpiderVariant = {
  id: 'my-id', // = the folder name: lower case letters, digits, dashes
  name: 'Short name', // 24 characters at most
  description: 'One sentence: what is special about it.', // 120 characters at most
  createSpider: (ctx) => new MyCreature(ctx),
}
export default style
```

The style with the lowest `order` (default 100) is the page's default. With two or more styles the
page shows a switcher and each gets an address, `?style=<id>`.

## The contract

The types and their comments are in `types.ts`; `contract.test.ts` runs every style through whole
sweeps. In short:

- `update(dt, show)` runs once a frame. `dt` is seconds of show time (the speed control is already
  in it); it varies and may be 0, so the motion must not depend on the frame rate.
- `show.events` says what to do: `place` (be there at once), `depart`, `arrive`, `touch` (reach for
  a bubble, then call `ctx.touched(source)`), `read`, `release`, `rest`.
- `draw(g, camera)` draws in world space. With `camera.still` (reduced motion) nothing pulses.
  Make sprites once with `camera.makeCanvas`, never per frame.
- `x`, `y`, `size`, `reach` and `bounds()` must match what is drawn: the camera and the labels
  use them.
- The same show gives the same motion: use the seeded numbers of `../engine/rng.ts`, no
  `Math.random` and no clock.
- Budget: 4 ms a frame for update and draw together on a desktop.
