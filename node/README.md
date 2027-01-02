# Node.js

Node.js comes from mise and pnpm from corepack, at a pinned version.

## 7-day release-age window

Globals installed by hand get the same 7-day window as
[mise's tools](../mise/README.md): the `node` topic
sets npm's `min-release-age=7` (days, in `~/.npmrc`) and pnpm's
`minimum-release-age=10080` (minutes, in pnpm's global config), so
topgrade's `node` and `pnpm` steps stay on. pnpm's update also keeps
each package's range; `npm update -g` does not, and moves to the newest
release that passes the window, across majors. Prefer
`pnpm add -g <pkg>@^N` or `mise use -g npm:<pkg>@N` for a hand-picked
global. Side effect: both settings also apply to `npm install` /
`pnpm install` in every project on the machine, so a release younger
than 7 days does not resolve there either. A project that needs one
overrides it in its own config (`min-release-age=0` in its `.npmrc`,
or pnpm's `minimumReleaseAgeExclude` in `pnpm-workspace.yaml`).
