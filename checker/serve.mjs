// Serves dist/ for local use: http://localhost:8030
import { readFile } from "node:fs/promises";
import { createServer } from "node:http";
import { extname, join, normalize } from "node:path";
import { fileURLToPath } from "node:url";

const dist = fileURLToPath(new URL("dist/", import.meta.url));
const types = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".svg": "image/svg+xml", ".xml": "application/xml", ".txt": "text/plain" };

export const serve = (port) =>
	new Promise((resolve) => {
		const server = createServer(async (request, response) => {
			const path = normalize(new URL(request.url, "http://localhost").pathname);
			try {
				const body = await readFile(join(dist, path.endsWith("/") ? `${path}index.html` : path));
				response.writeHead(200, { "Content-Type": types[extname(path)] ?? "text/html" }).end(body);
			} catch {
				response.writeHead(404).end("Not found");
			}
		}).listen(port, "127.0.0.1", () => resolve(server));
	});

if (process.argv[1] === fileURLToPath(import.meta.url)) serve(Number(process.env.PORT ?? 8030)).then(() => console.log("http://localhost:8030"));
