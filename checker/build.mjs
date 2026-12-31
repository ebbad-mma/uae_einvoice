// Builds the static website into dist/. Everything the page needs is served from there.
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { cpSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { basename, dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { build } from "esbuild";

const here = dirname(fileURLToPath(import.meta.url));
const resources = join(here, "../uae_einvoice/resources");
const dist = join(here, "dist");
const cache = join(here, ".cache");

// SaxonJS runs the official rules (XSLT 2.0). Its licence allows it as part of an
// application but it is not open source, so it is downloaded and not kept in this repository.
const SAXON = "https://downloads.saxonica.com/SaxonJS/2/SaxonJS-2.7.zip";
const SAXON_SHA256 = "13cbd2e6eb0a80dcf64067e88cb5eab54a52c3a29e01fe0b156346895585845d";

rmSync(dist, { recursive: true, force: true });
mkdirSync(join(dist, "saxon"), { recursive: true });
mkdirSync(cache, { recursive: true });

const zip = join(cache, basename(SAXON));
if (!existsSync(zip)) {
	const response = await fetch(SAXON);
	if (!response.ok) throw new Error(`${SAXON}: HTTP ${response.status}`);
	writeFileSync(zip, Buffer.from(await response.arrayBuffer()));
}
const hash = createHash("sha256").update(readFileSync(zip)).digest("hex");
if (hash !== SAXON_SHA256) throw new Error(`Unexpected content of ${zip}: ${hash}`);
for (const file of ["SaxonJS2.rt.js", "LICENSE.txt"])
	writeFileSync(join(dist, "saxon", file), execFileSync("unzip", ["-p", zip, `saxon-js/${file}`], { maxBuffer: 1 << 26 }));

const rules = ["PINT-UBL-validation-preprocessed", "PINT-jurisdiction-aligned-rules"];
for (const [i, name] of rules.entries())
	execFileSync("node", [
		join(here, "node_modules/xslt3/xslt3.js"),
		`-xsl:${join(resources, "pint_ae/schematron", `${name}.xslt`)}`,
		`-export:${join(dist, `rules-${i + 1}.json`)}`,
		"-nogo",
	]);

// Only the schemas that Invoice and CreditNote include.
const xsd = {};
const add = (path) => {
	if (xsd[path]) return;
	xsd[path] = readFileSync(join(resources, "ubl21/xsd", path), "utf8");
	for (const [, next] of xsd[path].matchAll(/schemaLocation="([^"]+)"/g)) add(join(dirname(path), next));
};
add("maindoc/UBL-Invoice-2.1.xsd");
add("maindoc/UBL-CreditNote-2.1.xsd");
writeFileSync(join(dist, "schemas.json"), JSON.stringify(xsd));

await build({
	entryPoints: [join(here, "src/page.js")],
	bundle: true,
	minify: true,
	format: "esm",
	target: "es2022",
	external: ["module", "node:*", "fs", "path", "url"],
	outfile: join(dist, "page.js"),
});
for (const file of ["index.html", "style.css", "icon.svg", "samples"])
	cpSync(join(here, "src", file), join(dist, file), { recursive: true });
cpSync(join(here, "node_modules/libxml2-wasm/LICENSE"), join(dist, "licenses/libxml2-wasm.txt"));
cpSync(join(here, "node_modules/libxml2-wasm/LICENSE.libxml2"), join(dist, "licenses/libxml2.txt"));
cpSync(join(resources, "pint_ae/LICENSE"), join(dist, "licenses/pint-ae.txt"));
cpSync(join(here, "../LICENSE"), join(dist, "licenses/uae-einvoice.txt"));
console.log("Built", dist);
