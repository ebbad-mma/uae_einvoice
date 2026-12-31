// Runs the built page in Chrome: node test.mjs (after node build.mjs).
// PYTHON must point to a Python with lxml and saxonche; CHROME to the browser.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { rmSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { build } from "esbuild";
import puppeteer from "puppeteer-core";
import { serve } from "./serve.mjs";

const path = (name) => fileURLToPath(new URL(name, import.meta.url));
const cases = JSON.parse(execFileSync(process.env.PYTHON ?? "python3", [path("test_cases.py")], { maxBuffer: 1 << 30, stdio: ["ignore", "pipe", "ignore"] }));
const bundle = path("dist/check-for-test.js");
await build({ entryPoints: [path("src/check.js")], bundle: true, format: "esm", target: "es2022", external: ["module", "node:*", "fs", "path", "url"], outfile: bundle, logLevel: "error" });

const server = await serve(8031);
const browser = await puppeteer.launch({ executablePath: process.env.CHROME ?? "/usr/bin/google-chrome", args: ["--no-sandbox"] });
try {
	const page = await browser.newPage();
	const errors = [];
	const requests = [];
	page.on("pageerror", (error) => errors.push(String(error)));
	page.on("console", (message) => message.type() === "error" && errors.push(message.text()));
	page.on("request", (request) => requests.push(request));
	await page.goto("http://127.0.0.1:8031/");
	const heading = () => page.$eval("h1", (node) => node.textContent);
	const done = (text) => page.waitForFunction((t) => document.querySelector("h1").textContent.includes(t), { timeout: 20000 }, text);

	// Using the page
	await page.click("#example");
	await done("5 mistakes to fix");
	const places = await page.$$eval(".where", (nodes) => nodes.map((node) => node.textContent));
	assert(places.some((place) => /^Buyer, line 52 /.test(place)), places.join(" / "));
	assert(places.some((place) => /^Seller, line 16 /.test(place)), places.join(" / "));
	await (await page.$("#file")).uploadFile(path("src/samples/correct.xml"));
	await page.click("#check");
	await done("No mistakes found");
	await page.click("#clear");
	await page.click("#check");
	await page.waitForFunction(() => !document.getElementById("error").hidden);
	await page.$eval("#xml", (node) => (node.value = "<Invoice><b>&lt;img src=x onerror=alert(1)&gt;</b></Invoice>"));
	await page.click("#check");
	await done("to fix");
	assert.equal(await page.$$eval("#result img, #result script", (nodes) => nodes.length), 0);

	// The same findings as the ERPNext app
	const differences = await page.evaluate(async (cases) => {
		const { check } = await import("/check-for-test.js");
		const differences = [];
		for (const { xml, rules } of cases) {
			const result = await check(Uint8Array.from(atob(xml), (c) => c.charCodeAt(0)));
			const found = [...new Set(result.problems.filter((p) => p.rule !== "emirate-code").map((p) => `${p.rule}|${p.fatal ? "True" : "False"}`))].sort();
			if (JSON.stringify(found) !== JSON.stringify([...rules].sort())) differences.push({ app: rules, page: found });
			for (const p of result.problems) if (/\b(ib[tg]|btae)-/i.test(p.help)) differences.push({ codesInHelp: p });
		}
		return differences;
	}, cases);
	assert.deepEqual(differences.slice(0, 5), [], `${differences.length} of ${cases.length} differ`);

	const outside = requests.filter((request) => request.method() !== "GET" || !/^(http:\/\/127\.0\.0\.1:8031\/|data:|blob:)/.test(request.url()));
	assert.deepEqual(outside.map((request) => request.url()), []);
	assert.deepEqual(errors, []);
	console.log(`OK: page works, ${cases.length} invoices give the same result as the app, nothing was sent`);
} finally {
	await browser.close();
	server.close();
	rmSync(bundle, { force: true });
}
