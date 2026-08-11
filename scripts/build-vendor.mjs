import { cp, mkdir } from "node:fs/promises";

const destination = "services/workspace_web/static/vendor";
await mkdir(destination, { recursive: true });
await Promise.all([
  cp("node_modules/htmx.org/dist/htmx.min.js", `${destination}/htmx.min.js`),
  cp("node_modules/alpinejs/dist/cdn.min.js", `${destination}/alpine.min.js`),
]);
