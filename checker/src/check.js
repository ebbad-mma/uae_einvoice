// The same checks as uae_einvoice/einvoice/validation.py, inside the browser:
// UBL 2.1 schema first, then the two PINT AE rule files.
import { ParseOption, XmlBufferInputProvider, XmlDocument, XmlLibError, XsdValidator, xmlRegisterInputProvider } from "libxml2-wasm";
import HELP from "./help.json";

const CAC = "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2";
const CBC = "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2";
const NS = { cac: CAC, cbc: CBC };
const SVRL = "http://purl.oclc.org/dsdl/svrl";
const EMIRATES = ["AUH", "DXB", "SHJ", "AJM", "UAQ", "RAK", "FUJ"];
const PLACES = {
	AccountingSupplierParty: "Seller",
	AccountingCustomerParty: "Buyer",
	Delivery: "Delivery",
	PaymentMeans: "Payment",
	AllowanceCharge: "Discount or charge",
	TaxTotal: "VAT",
	LegalMonetaryTotal: "Totals",
	BillingReference: "Original invoice",
};

let loading;
function load() {
	loading ??= (async () => {
		const get = async (name) => {
			const response = await fetch(name);
			if (!response.ok) throw new Error(`${name}: ${response.status}`);
			return response.json();
		};
		const [schemas, ...rules] = await Promise.all(["schemas.json", "rules-1.json", "rules-2.json"].map(get));
		const encoder = new TextEncoder();
		const files = Object.entries(schemas).map(([path, text]) => [`xsd/${path}`, encoder.encode(text)]);
		xmlRegisterInputProvider(new XmlBufferInputProvider(Object.fromEntries(files)));
		const validator = (path) => {
			const doc = XmlDocument.fromString(schemas[path], { url: `xsd/${path}` });
			return XsdValidator.fromDoc(doc);
		};
		return {
			invoice: validator("maindoc/UBL-Invoice-2.1.xsd"),
			creditNote: validator("maindoc/UBL-CreditNote-2.1.xsd"),
			rules,
		};
	})();
	loading.catch(() => (loading = undefined));
	return loading;
}

function* children(node) {
	for (let child = node.firstChild; child; child = child.next) if (child.namespaceUri !== undefined && child.name) yield child;
}

function firstFinding(id, error) {
	const detail = error.details?.[0];
	return [{ rule: id, fatal: true, message: (detail?.message ?? error.message).trim(), line: detail?.line }];
}

function schemaFindings(doc, validators) {
	try {
		(doc.root.name === "CreditNote" ? validators.creditNote : validators.invoice).validate(doc);
		return [];
	} catch (error) {
		if (!(error instanceof XmlLibError)) throw error;
		return error.details.map((d) => ({ rule: "ubl-xsd", fatal: true, message: d.message.trim(), line: d.line }));
	}
}

async function ruleFindings(doc, rules) {
	const findings = [];
	const sourceText = doc.toString({ format: false });
	for (const stylesheetInternal of rules) {
		let result;
		try {
			result = await SaxonJS.transform({ stylesheetInternal, sourceText, destination: "document" }, "async");
		} catch (error) {
			findings.push({ rule: "rules-stopped", fatal: true, message: `The PINT AE rules could not finish: ${error.message}` });
			continue;
		}
		for (const node of result.principalResult.querySelectorAll("*")) {
			if (node.namespaceURI !== SVRL || !["failed-assert", "successful-report"].includes(node.localName)) continue;
			const text = [...node.children].find((child) => child.localName === "text");
			findings.push({
				rule: node.getAttribute("id") ?? "",
				fatal: ["fatal", "error"].includes(node.getAttribute("flag") ?? "fatal"),
				message: (text?.textContent ?? "").trim().replace(/\s+/g, " "),
				...locate(doc.root, node.getAttribute("location") ?? ""),
			});
		}
	}
	return findings;
}

// Where a finding is: a name people know, and the line in the file.
function locate(root, location) {
	const steps = [...location.matchAll(/\*:(\w+)\[namespace-uri\(\)='[^']*'\]\[(\d+)\]/g)].slice(1);
	if (!steps.length) return { place: "Whole invoice" };
	let node = root;
	for (const [, name, index] of steps) {
		const found = [...children(node)].filter((child) => child.name === name)[index - 1];
		if (!found) break;
		node = found;
	}
	return { place: placeName(steps[0][1], steps[0][2]), line: node.line };
}

const placeName = (name, index) => (["InvoiceLine", "CreditNoteLine"].includes(name) ? `Line ${index}` : (PLACES[name] ?? ""));

// The official rule for this (ibr-128-ae) never runs on the seller's and buyer's address.
function emirateFindings(doc) {
	const findings = [];
	for (const address of doc.find("//cac:PostalAddress", NS)) {
		const code = address.get("cbc:CountrySubentity", NS);
		const value = code?.content.trim();
		if (!value || EMIRATES.includes(value) || address.get("cac:Country/cbc:IdentificationCode", NS)?.content !== "AE") continue;
		let top = address;
		while (top.parent && top.parent.parent) top = top.parent;
		findings.push({ rule: "emirate-code", fatal: true, message: `"${value}" is not an emirate code`, place: placeName(top.name, 1), line: code.line });
	}
	return findings;
}

function facts(doc) {
	const text = (path) => doc.get(path, NS)?.content.trim();
	const name = (role) =>
		text(`/*/cac:${role}/cac:Party/cac:PartyLegalEntity/cbc:RegistrationName`) || text(`/*/cac:${role}/cac:Party/cac:PartyName/cbc:Name`);
	return Object.entries({
		Number: text("/*/cbc:ID"),
		Date: text("/*/cbc:IssueDate"),
		Seller: name("AccountingSupplierParty"),
		Buyer: name("AccountingCustomerParty"),
	}).filter(([, value]) => value);
}

export function official(rule, message) {
	const text = message.replace(/\{[^}]*\}/g, "");
	return (text.startsWith(`[${rule}]`) ? text.slice(rule.length + 2) : text).replace(/^[ -]+/, "");
}

export function explain(rule, message) {
	if (HELP[rule]) return HELP[rule];
	const codes = /\s*[[(]\s*(?:ib[tg]|btae|bt|bg)\s*-[^\])]*[\])]/gi;
	return official(rule, message).replace(codes, "").replaceAll(" MUST ", " must ");
}

export async function check(bytes) {
	const { rules, ...validators } = await load();
	let doc;
	try {
		doc = XmlDocument.fromBuffer(bytes, { option: ParseOption.XML_PARSE_NONET });
	} catch (error) {
		return report(firstFinding("xml-syntax", error), []);
	}
	try {
		if (doc.dtd) return report([{ rule: "xml-doctype", fatal: true, message: "The document has a DOCTYPE, which UBL does not allow" }], []);
		let findings = schemaFindings(doc, validators);
		if (!findings.length) findings = await ruleFindings(doc, rules);
		if (!findings.some((f) => f.rule === "ibr-128-ae")) findings.push(...emirateFindings(doc));
		return report(findings, facts(doc));
	} finally {
		doc.dispose();
	}
}

function report(findings, invoice) {
	const problems = new Map();
	for (const f of findings) {
		const key = `${f.rule}\n${f.message}`;
		if (!problems.has(key))
			problems.set(key, { rule: f.rule, fatal: f.fatal, help: explain(f.rule, f.message), official: official(f.rule, f.message), where: [] });
		const where = [f.place, f.line && `line ${f.line} of the file`].filter(Boolean).join(", ");
		const known = problems.get(key).where;
		if (where && !known.includes(where)) known.push(where);
	}
	const sorted = [...problems.values()].sort((a, b) => b.fatal - a.fatal);
	return {
		passed: !sorted.some((p) => p.fatal),
		incomplete: sorted.some((p) => /^(xml|ubl)-/.test(p.rule)),
		problems: sorted,
		invoice,
	};
}
