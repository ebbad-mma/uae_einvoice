#!/usr/bin/env bash
# Run the e-invoicing background jobs now, instead of waiting for the scheduler
# (every 5 minutes). For demos and manual testing.
#
#   scripts/demo-run-jobs.sh
#
# 1. Send:    process every Queued outbound e-invoice (Queued -> Submitted, or Failed)
# 2. Poll:    ask the ASP about every Submitted one     (Submitted -> Accepted / Rejected)
# 3. Inbound: fetch e-invoices waiting at the ASP       (-> draft Purchase Invoices)
#
# With the Mock adapter, step 3 finds nothing: the mock's inbound queue lives in the
# memory of one process, so documents queued elsewhere are not visible here.
#
# Override the defaults with BENCH_DIR=... SITE=... scripts/demo-run-jobs.sh
set -euo pipefail

BENCH_DIR="${BENCH_DIR:-$HOME/projects/uae-v16}"
SITE="${SITE:-uae16.localhost}"
cd "$BENCH_DIR"

run() { # method [kwargs-json]
	bench --site "$SITE" execute "$1" ${2:+--kwargs "$2"} 2>/dev/null
}

echo "1. Send queued e-invoices"
queued=$(run frappe.get_all '{"doctype": "UAE E-Invoice Log", "filters": {"direction": "Outbound", "status": "Queued"}, "pluck": "name"}' | tail -n 1)
for log in $(python3 -c 'import json,sys; print(" ".join(json.loads(sys.argv[1] or "[]")))' "$queued"); do
	run uae_einvoice.einvoice.jobs.process_log "{\"log_name\": \"$log\"}" >/dev/null
	echo "   processed $log"
done

echo "2. Poll the ASP for submitted e-invoices"
run uae_einvoice.einvoice.jobs.poll_statuses >/dev/null

echo "3. Pull inbound e-invoices"
run uae_einvoice.einvoice.inbound.pull_inbound >/dev/null

echo
echo "Latest e-invoice logs:"
run frappe.get_all '{"doctype": "UAE E-Invoice Log", "fields": ["name", "direction", "status", "reference_name", "document_type_code"], "order_by": "creation desc", "limit": 8}' |
	tail -n 1 |
	python3 -c "
import json, sys
for r in json.loads(sys.stdin.read() or '[]'):
    print('   {:16} {:8} {:4} {:13} {}'.format(r['name'], r['direction'], r['document_type_code'] or '', r['status'], r['reference_name'] or ''))
"
