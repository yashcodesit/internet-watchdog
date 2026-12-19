import { readFile, writeFile } from "node:fs/promises"
import { createElement } from "react"
import { renderToStaticMarkup } from "react-dom/server"
import { createServer } from "vite"

const vite = await createServer({
  server: { middlewareMode: true, hmr: false },
  optimizeDeps: { noDiscovery: true },
  appType: "custom",
  configFile: false,
})
try {
  const { Landing } = await vite.ssrLoadModule("/src/Landing.tsx")
  const html = await readFile("dist/index.html", "utf8")
  const root = '<div id="root"></div>'
  if (!html.includes(root)) throw new Error("Missing landing page mount")
  const markup = renderToStaticMarkup(createElement(Landing))
  await writeFile("dist/app.html", html)
  await writeFile("dist/index.html", html.replace(root, () => '<div id="root"><div class="guest-preview">' + markup + '</div></div>'))
} finally {
  await vite.close()
}
