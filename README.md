# UAE E-Invoice

[![Tests](https://github.com/ebbad-mma/uae_einvoice/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/ebbad-mma/uae_einvoice/actions/workflows/tests.yml)

A Frappe app that makes ERPNext compliant with the UAE e-invoicing mandate. It:

- converts Sales Invoices and return Sales Invoices into PINT AE (UBL 2.1) XML
- validates the XML before sending
- sends it to an Accredited Service Provider (ASP) through a pluggable adapter
- tracks the status of each document
- turns inbound e-invoices into draft Purchase Invoices
- handles customer advances, freight and charges, exports, free zones and other special invoice types
- reports what is missing before a company goes live

Supports Frappe/ERPNext v15 and v16. See `CHANGELOG.md` for what is included.

**Status:** tested with invoices, credit notes, received documents and webhooks on the sandbox of A-Cube, an accredited provider. Not yet used by a live company, so start on a copy of your site.

## Installation

```bash
bench get-app https://github.com/ebbad-mma/uae_einvoice
bench --site <site> install-app uae_einvoice
```

Then open **UAE E-Invoice** in the menu and follow `docs/user_guide.md`.

## Documentation

- `docs/user_guide.md`: setting up and using the app (for administrators and finance users).
- `docs/field_mapping.md`: how each PINT AE field is filled from ERPNext, and the design decisions.
- `docs/spec_conflicts.md`: inconsistencies in the published specs and how this app handles them.
- `docs/upstream_issues.md`: ERPNext problems found while building this app, with reproductions.
- `checker/README.md`: the [free e-invoice checker](https://ebbad-mma.github.io/uae_einvoice/), a website that uses the same rules.
- `docs/specs/VERSIONS.md`: the exact spec versions this app is built against.

## Development setup

The app is developed against two benches, one per supported version:

| Bench | Frappe / ERPNext | Python | Node | Web port |
|---|---|---|---|---|
| `~/projects/uae-v15` | version-15 | 3.12 | 18 | 8015 |
| `~/projects/uae-v16` | version-16 | 3.14 | 24 | 8016 |

In each bench, `apps/uae_einvoice` is a symlink to this repository, installed with `uv pip install -e`.

The test sites are `uae15.localhost` and `uae16.localhost`. Start the Redis servers both benches need (safe to run repeatedly, for example after a reboot), then run the tests on each site:

```bash
scripts/start-test-env.sh          # --stop to shut them down again
cd ~/projects/uae-v15 && bench --site uae15.localhost run-tests --app uae_einvoice
cd ~/projects/uae-v16 && bench --site uae16.localhost run-tests --app uae_einvoice
```

On a fresh site, first run `bench --site <site> set-config allow_tests true`. The first test run sets the site up as a UAE company through the setup wizard (`uae_einvoice/tests/bootstrap.py`).

## ASP adapters

Adapters subclass `uae_einvoice.asp.base.BaseASPAdapter` and are registered through the `uae_einvoice_asp_adapters` hook. Another app can add a real ASP by declaring, in its own `hooks.py`:

```python
uae_einvoice_asp_adapters = {"My ASP": "my_app.asp.MyASPAdapter"}
```

`ACubeASPAdapter` connects to [A-Cube](https://docs.acubeapi.com/documentation/gov-ae/) (setup: `docs/user_guide.md`, section 6.1). `MockASPAdapter` simulates acceptance, rejection, pending, timeouts and authentication errors, so the whole flow can be tested without an ASP.

## Licence

This app is licensed under the GNU General Public License v3 (`LICENSE`).

It bundles third-party resources under their own licences (details in `NOTICE`):

- Peppol PINT AE Billing 1.0.4 code lists and Schematron, from OpenPeppol and the UAE Peppol Authority (https://docs.peppol.eu/poac/ae/pint-ae/), in `uae_einvoice/resources/pint_ae/`, under the Apache License 2.0 (`uae_einvoice/resources/pint_ae/LICENSE`).
- OASIS UBL 2.1 schemas, in `uae_einvoice/resources/ubl21/`, under the OASIS copyright notice in each file.
