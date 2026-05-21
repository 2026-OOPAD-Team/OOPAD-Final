# static/js — frontend assets

Vanilla JS, hand-written ES5/ES2019 — no build pipeline by default. Most
templates link these files directly via `{% static ... %}`.

## Exception: `planner-app.jsx` → `planner-app.js`

`planner-app.jsx` (source) holds the React components used by UC-3 / UC-4
(`PlannerApp`, `CompareApp`). The browser cannot execute JSX directly, so we
pre-compile it once and commit the output `planner-app.js` alongside.

The old setup loaded Babel-standalone (~3 MB) and compiled JSX in the browser
on every page load, adding 10-15 s before the React tree mounted. The
pre-compiled `.js` ships ~20 kB and parses immediately.

To rebuild `planner-app.js` when `planner-app.jsx` changes:

    npx esbuild static/js/planner-app.jsx \
        --loader:.jsx=jsx \
        --jsx=transform \
        --target=es2019 \
        --outfile=static/js/planner-app.js

After rebuilding, verify with:

    node --check static/js/planner-app.js

Then commit both the `.jsx` and the regenerated `.js` together.

The templates that load the compiled file:

- `templates/planner/planner.html` (UC-3, desktop)
- `templates/planner/compare.html` (UC-4, desktop)

The mobile planner template (`planner_m.html`) does NOT use React — it ships
inline vanilla JS only.
