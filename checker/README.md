# UAE e-invoice checker

A small public website. Visitors upload a UAE e-invoice (PINT AE XML) and see every mistake in plain words. It uses the validation code and official rules of the ERPNext app, but needs neither Frappe nor a database.

Run it from the repository root:

```bash
pip install -r checker/requirements.txt
PYTHONPATH=. python checker/app.py        # http://127.0.0.1:8030
PYTHONPATH=.:checker python -m pytest checker/test_checker.py
```

Or with Docker:

```bash
docker build -f checker/Dockerfile -t uae-einvoice-checker .
docker run -p 8030:8030 --memory 1g uae-einvoice-checker
```

| Setting | Meaning |
|---|---|
| `CHECKER_CONTACT_URL` | Where the contact button leads. Without it, the contact section is hidden. |
| `CHECKER_CONTACT_LABEL` | Text of the button. |
| `HOST`, `PORT` | Address to listen on. |

Put it behind a proxy that provides HTTPS and limits requests per visitor. Do not log request bodies there: the page promises that files are not stored.
