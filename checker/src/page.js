import { check } from "./check.js";

const MAX_BYTES = 1024 * 1024;
const MAX_SHOWN = 50;
const $ = (id) => document.getElementById(id);
const technical = ["ubl-xsd", "xml-syntax", "xml-doctype", "rules-stopped"];

function el(tag, attributes = {}, ...content) {
	const node = document.createElement(tag);
	for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
	node.append(...content.filter((part) => part != null));
	return node;
}

function problem(p) {
	const own = p.rule === "emirate-code";
	const title = own ? "Our own check" : technical.includes(p.rule) ? "Technical detail" : `Official rule ${p.rule}`;
	const note = own ? ". The official rules have a check for this, but it does not run on the seller’s and buyer’s address." : "";
	const details = el("details", p.rule === "ubl-xsd" ? { open: "" } : {}, el("summary", {}, title), el("p", {}, p.official + note));
	const more = p.where.length > 5 ? ` and ${p.where.length - 5} more` : "";
	return el(
		"li",
		{},
		el("p", { class: "help" }, p.fatal ? null : el("b", {}, "Advice: "), p.help),
		p.where.length ? el("p", { class: "where" }, p.where.slice(0, 5).join("; ") + more) : null,
		details,
	);
}

function show(result, name) {
	const count = result.problems.filter((p) => p.fatal).length;
	const title = result.passed ? "No mistakes found" : `${count} ${count === 1 ? "mistake" : "mistakes"} to fix`;
	const text = result.passed
		? "The file follows the official UAE format and rules. Your provider makes the final check when you send it."
		: result.incomplete
			? "The layout of the file is wrong, so the invoice rules could not be checked yet. Fix this first, then check again."
			: null;
	const heading = el("h1", { tabindex: "-1" }, title);
	const hidden = result.problems.length - MAX_SHOWN;
	$("result").replaceChildren(
		el("section", { class: `result ${result.passed ? "ok" : "bad"}` }, el("p", { class: "file" }, name), heading, text && el("p", {}, text)),
		el("dl", { class: "facts" }, ...result.invoice.map(([label, value]) => el("div", {}, el("dt", {}, label), el("dd", {}, value)))),
		el("ol", { class: "problems" }, ...result.problems.slice(0, MAX_SHOWN).map(problem)),
		hidden > 0 ? el("p", {}, `${hidden} more are not shown. Fix these first, then check again.`) : "",
		el("h2", {}, "Check another file"),
	);
	document.title = `${title}: UAE e-invoice checker`;
	$("intro").hidden = true;
	heading.focus({ preventScroll: true });
	scrollTo(0, 0);
}

function fail(message) {
	$("error").textContent = message;
	$("error").hidden = !message;
}

async function run(bytes, name) {
	fail("");
	if (!bytes.length) return fail("Choose an XML file first, or paste its text.");
	if (bytes.length > MAX_BYTES) return fail("This file is too large. The limit is 1 MB, which is enough for about 500 lines.");
	$("check").disabled = true;
	$("check").textContent = "Checking…";
	try {
		await new Promise((resolve) => setTimeout(resolve, 30)); // let the button repaint
		show(await check(bytes), name);
	} catch (error) {
		console.error(error);
		fail("The check could not run. Reload the page and try again, or use a current version of Chrome, Edge, Firefox or Safari.");
	} finally {
		$("check").disabled = false;
		$("check").textContent = "Check the invoice";
	}
}

$("form").addEventListener("submit", async (event) => {
	event.preventDefault();
	const file = $("file").files[0];
	if (file) await run(new Uint8Array(await file.slice(0, MAX_BYTES + 1).arrayBuffer()), file.name);
	else await run(new TextEncoder().encode($("xml").value.trim().replace(/^<\?xml[^>]*\?>/, "")), "Pasted text");
});

$("example").addEventListener("click", async () => {
	const response = await fetch("samples/with_mistakes.xml");
	await run(new Uint8Array(await response.arrayBuffer()), "with_mistakes.xml (example)");
});

const chosen = () => {
	const file = $("file").files[0];
	$("chosen").textContent = file ? file.name : "or drop it here, up to 1 MB";
	$("clear").hidden = !file;
};
$("file").addEventListener("change", chosen);
$("clear").addEventListener("click", () => {
	$("file").value = "";
	chosen();
});
for (const type of ["dragenter", "dragover"])
	$("drop").addEventListener(type, (event) => {
		event.preventDefault();
		$("drop").classList.add("over");
	});
for (const type of ["dragleave", "drop"]) $("drop").addEventListener(type, () => $("drop").classList.remove("over"));
$("drop").addEventListener("drop", (event) => {
	event.preventDefault();
	if (event.dataTransfer.files.length) $("file").files = event.dataTransfer.files;
	chosen();
});
chosen();
