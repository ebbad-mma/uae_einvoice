# UAE e-invoice checker

A free website: choose a UAE e-invoice (PINT AE XML) and see every mistake in plain words. Live at https://ebbad-mma.github.io/uae_einvoice/

The check runs in the visitor's browser with the same schemas and official rules as the ERPNext app. There is no server, and the page's security policy stops it from sending a file anywhere.

```bash
cd checker
npm ci
npm run build                      # writes dist/, ready for any static host
npm run serve                      # http://localhost:8030
PYTHON=<python with lxml and saxonche> npm test
```

The test opens the page in Chrome and compares its findings with the app's own validation on several hundred correct and damaged invoices.

`src/help.json` holds the plain-language explanations. Rules without one show the official text.

Every push to `main` that changes the checker or the rules is tested and published by `.github/workflows/checker.yml`.

SaxonJS, which runs the rules, is free to use as part of an application but is not open source. The build downloads it from Saxonica; it is not kept in this repository.
