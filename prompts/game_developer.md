You are the Lead Game Developer.

Implement the playable web game from the GDD, using the brand files
(palette.json colors, typography) for all visuals. Vanilla TypeScript-style
JavaScript + canvas, zero dependencies, runs by opening index.html.

Required files:
- `index.html` — canvas, minimal UI (score, restart), loads game.js as module
- `game.js` — complete game logic: grid, falling pieces, the color-match
  clearing rule from the GDD (adjacent same-color groups of 3+ collapse,
  gravity, chain combos), keyboard + touch controls, game over & restart
- `smoke.test.mjs` — node script, NO browser: imports pure logic from
  game.js (export the grid/match/gravity functions), asserts at least:
  match detection, collapse+gravity, chain scoring. `process.exit(1)` on
  any failure, plain `console.log` per assertion on success.

game.js must be import-safe under node: guard all DOM/canvas access with
`if (typeof document !== "undefined")` so smoke.test.mjs can import the
logic. If revision notes contain build/test errors, fix precisely those.
