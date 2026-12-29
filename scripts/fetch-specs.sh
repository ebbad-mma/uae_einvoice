#!/usr/bin/env bash
# Download the specification snapshot into docs/specs/ (kept out of git).
# Versions, URLs and SHA-256 checksums are recorded in docs/specs/VERSIONS.md;
# this script fails if a downloaded file does not match.
set -euo pipefail
cd "$(dirname "$0")/../docs/specs"

fetch() { # url dest sha256
	mkdir -p "$(dirname "$2")"
	curl -fsSL -A "Mozilla/5.0" -o "$2" "$1"
	echo "$3  $2" | sha256sum -c -
}

fetch https://mof.gov.ae/wp-content/uploads/2026/10/UAE-Electronic-Invoicing-Guidelines_En.pdf \
	mof/UAE-Electronic-Invoicing-Guidelines_V2.1-25Nov2026.pdf bed76e6cab7f3893a6ff9b0c190a15f8775e20cfcf893339e1bb75a861f7c5fb
fetch https://mof.gov.ae/wp-content/uploads/2026/10/UAE-Electronic-Invoice-Mandatory-Field-Requirements.pdf \
	mof/UAE-Electronic-Invoice-mandatory-fields_V1.1-28Oct2026.pdf cc7090af816eb35e7d205328de0fc245df0d682f5e9b90f1c682526b52394c88
for f in mof/*.pdf; do pdftotext -layout "$f" "${f%.pdf}.txt" 2>/dev/null || true; done

fetch https://docs.peppol.eu/poac/ae/pint-ae/resources.zip pint-ae/resources.zip \
	1e8b0bd595c672ac9d6fc886ddd0eb8027cb39a1d26bebdcb1ada37b7eee491f
(cd pint-ae && unzip -qo resources.zip)

fetch https://docs.oasis-open.org/ubl/os-UBL-2.1/UBL-2.1.zip ubl-2.1/UBL-2.1.zip \
	60b80d76394a8a2add90723ecb8e0e2e9d826775de9749df37a72d60703f86ed
(cd ubl-2.1 && unzip -qo UBL-2.1.zip 'xsd/*' UBL-2.1.html && rm UBL-2.1.zip)

echo "Done. Note: a newer published release will fail the checksum; update VERSIONS.md deliberately."
