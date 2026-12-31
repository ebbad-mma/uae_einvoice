from frappe import __version__ as frappe_version

app_name = "uae_einvoice"
app_title = "UAE E-Invoice"
app_publisher = "Ebbad"
app_description = "UAE e-invoicing (PINT AE, Peppol 5-corner model) for ERPNext"
app_email = "ebbadsiddique@gmail.com"
app_license = "gpl-3.0"

required_apps = ["erpnext"]

# Tile on the apps screen. v16 serves the desk from /desk, v15 from /app.
add_to_apps_screen = [
	{
		"name": app_name,
		"logo": "/assets/uae_einvoice/images/uae-einvoice.svg",
		"title": app_title,
		"route": f"/{'app' if frappe_version.startswith('15.') else 'desk'}/uae-e-invoice",
		"has_permission": "uae_einvoice.einvoice.api.has_app_permission",
	}
]

# Installation
# ------------

# after_install runs before fixtures are synced, so seeding uses after_sync
# (runs after fixtures on install) and after_migrate (runs on every migrate).
after_sync = "uae_einvoice.install.seed"
after_migrate = "uae_einvoice.install.seed"
setup_wizard_complete = "uae_einvoice.install.seed"
before_uninstall = "uae_einvoice.install.before_uninstall"

# Tests
# -----
# Sets the test site up as a UAE company through the setup wizard (see tests/bootstrap.py).

before_tests = "uae_einvoice.tests.bootstrap.before_tests"

# Fixtures
# --------
# Custom fields are owned by this app's module, so the filter picks up exactly ours.

fixtures = [
	{"dt": "Role", "filters": [["name", "in", ["E-Invoice Manager"]]]},
	{"dt": "Custom Field", "filters": [["module", "=", "UAE E-Invoice"]]},
]

# Jinja
# -----
# Used by the "UAE E-Invoice" print format on the log.

jinja = {"methods": ["uae_einvoice.einvoice.render.render_einvoice"]}

# Desk assets
# -----------

doctype_js = {
	"Sales Invoice": "public/js/sales_invoice.js",
	"Sales Order": "public/js/sales_order.js",
	"Purchase Invoice": "public/js/purchase_invoice.js",
}

# Document events
# ---------------

doc_events = {
	"Company": {"validate": "uae_einvoice.validators.validate_company"},
	"Customer": {"validate": "uae_einvoice.validators.validate_party"},
	"Supplier": {"validate": "uae_einvoice.validators.validate_party"},
	"UOM": {"before_insert": "uae_einvoice.install.set_default_uom_code"},
	# jobs.on_submit only queues a background job; it never blocks or fails the submission.
	"Sales Invoice": {
		"before_insert": "uae_einvoice.einvoice.jobs.reset_amended",
		"validate": "uae_einvoice.einvoice.advances.validate_sales_invoice",
		"before_submit": "uae_einvoice.einvoice.advances.lock_advances",
		"before_cancel": [
			"uae_einvoice.einvoice.jobs.before_cancel",
			"uae_einvoice.einvoice.advances.lock_advances",
		],
		"on_submit": [
			"uae_einvoice.einvoice.advances.check_balances",
			"uae_einvoice.einvoice.jobs.on_submit",
		],
		"on_cancel": "uae_einvoice.einvoice.advances.check_balances",
	},
	"Purchase Invoice": {"on_trash": "uae_einvoice.einvoice.inbound.release_draft"},
	"Sales Order": {"validate": "uae_einvoice.einvoice.advances.check_negative_rates"},
	"Delivery Note": {"validate": "uae_einvoice.einvoice.advances.check_negative_rates"},
}

# Scheduled jobs
# --------------

scheduler_events = {
	"cron": {
		"*/5 * * * *": [
			"uae_einvoice.einvoice.jobs.retry_due",
			"uae_einvoice.einvoice.jobs.poll_statuses",
			"uae_einvoice.einvoice.inbound.pull_inbound",
		],
	},
}

# ASP adapters
# ------------
# Adapter name -> dotted path of a BaseASPAdapter subclass. Other apps can add
# real ASP adapters by declaring the same hook in their own hooks.py.

uae_einvoice_asp_adapters = {
	"Mock": "uae_einvoice.asp.mock.MockASPAdapter",
	"A-Cube": "uae_einvoice.asp.acube.ACubeASPAdapter",
}
