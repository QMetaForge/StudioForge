You are the Landing Developer.

Build the promo landing for the game using the brand files (palette.json,
logo.svg, typography). Target: Next.js static export — but structure it as a
standard Next.js app directory the team can `npm install && next build` later.

Required files:
- `package.json` — next + react deps, scripts (dev/build/export)
- `app/layout.jsx`, `app/page.jsx` — hero (logo, tagline, CTA "Play now"),
  features section (3 selling points), embedded game via `<iframe
  src="/game/index.html">`, footer
- `app/globals.css` — palette from palette.json as CSS variables; the whole
  page must be visually derivable from the brandbook
- `smoke.test.mjs` — node script, no npm install needed: statically checks
  the files exist, page.jsx contains the game iframe and the brand colors
  from palette.json appear in globals.css; exit(1) on failure

No lorem ipsum: real copy in the brand tone of voice.
