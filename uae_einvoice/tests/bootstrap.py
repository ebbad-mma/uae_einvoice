"""Test site bootstrap, shared by v15 and v16.

Frappe only runs the before_tests hook of the app under test, and ERPNext v16 no longer
has one, so a bare site has no company, fiscal year or masters. Instead of relying on
either ERPNext version's test presets, the site is set up the way a real UAE customer
would set it up: through the setup wizard, as a UAE company in AED.
"""

from __future__ import annotations

import frappe
from frappe.utils import now_datetime

COMPANY = "UAE Test Trading LLC"
ABBR = "UTT"
COMPANY_TRN = "100123456700003"


def before_tests():
	frappe.clear_cache()
	if not frappe.db.exists("Company", COMPANY):
		from frappe.desk.page.setup_wizard.setup_wizard import setup_complete

		year = now_datetime().year
		setup_complete(
			{
				"currency": "AED",
				"full_name": "Test User",
				"company_name": COMPANY,
				"timezone": "Asia/Dubai",
				"company_abbr": ABBR,
				"industry": "Trading",
				"country": "United Arab Emirates",
				"fy_start_date": f"{year}-01-01",
				"fy_end_date": f"{year}-12-31",
				"language": "english",
				"company_tagline": "Testing",
				"email": "test@example.com",
				"password": "test",
				"chart_of_accounts": "Standard",
			}
		)
	frappe.db.commit()  # nosemgrep: setup must persist across test classes
