# PATH product site and account portal

Extends the existing PATH Site, retaining its owner-private access policy. Claude's docs are served at `/docs/index.html` with six guided chapters. Main routes include products, solutions, learning, 76-entry searchable catalogue, benchmark evidence, journal, company, pricing/access and account/licensing.

## Run locally

Requires Node >=22.13 and the supported Sites/Vinext toolchain. Install dependencies with the Sites installer. Build once, then apply the generated migration to the local D1 binding using the starter README commands. Run `npm run dev`.

`PATH_ADMIN_EMAIL` is an operator-only environment setting. Hosted default: the verified owner's email. Administration requires a trusted dispatch-authenticated user ID and matching email. Local integration tests use `.dev.vars` with `PATH_ADMIN_EMAIL="seedy@sites.test"` and the starter's loopback-only platform sign-in mock. Never deploy that local override. This file is ignored and excluded from publication.

## Accounts and delivery

The user's requested email/password product accounts are distinct from the hosting platform's existing sign-in gate, which remains enabled. No public audience expansion is performed. Password records use random salts and six chained 100k-iteration PBKDF2-SHA256 derivations to fit the WebCrypto per-call limit. Session and recovery tokens are randomly generated, stored hashed, and expire. Cookies are HttpOnly, Secure, SameSite=Strict. Mutation routes require a same-origin Origin header; authentication routes are rate-limited. Recovery links are one-use, expire after 30 minutes and invalidate old sessions. They require administrator identity verification and private sharing; no email provider or automatic mail is configured.

D1 stores account/request metadata; R2 stores private files. Request owners alone can download their active files. Only the authenticated site owner can issue, replace, decline or revoke downloads. Replacement invalidates the prior file record. Revocation cannot recall an already downloaded file or invalidate a solver runtime. This portal distributes administrator-created .dat files; it does **not** implement license signing, solver-side license enforcement, payment processing or agreed commercial terms. Do not upload an existing third-party solver license.

`node tests/portal-integration.mjs` runs against a LOCAL preview with synthetic users and a dummy file. It verifies registration, wrong password, origin checks, no anonymous admin access, user isolation, issuance, download ownership, revocation, one-use recovery and logout. Do not run this synthetic helper against a customer deployment.

## Content and source of truth

`lib/tutorials.json` is mirrored from `docs/site/tutorials.json` in the private PATH repository. Five runnable examples live under `examples/sdk/tutorials`; their SDK tests exercise actual models, generators and the inconclusive calibration branch. Tutorial examples are synthetic and do not reproduce the screened benchmark scores. The three displayed improvements are historical one-instance medians, not family-wide wins.

The main navigation follows the categories inspected on https://www.hexaly.com/ and its tutorials, registration, login and pricing pages on 2026-12-01. PATH copy and teaching content are original. Equivalents are capability-specific: Python modeler, development job service, downloads, modeling operators, templates, benchmarking, journal and account/license requests. A browser studio, C++/C#/Java APIs, public compute cloud, approved customer stories, final commercial pricing and positions are not represented as shipped features.

The source helper owns Site publication; `.openai/hosting.json` retains the same project ID and declares DB/BUCKET. Never include `.dev.vars`, `.env`, credentials, local database or synthetic test records in the archive. Apply only schema migrations to hosting; do not seed real or test accounts.

## Per-template example library (2 December 2026)

All 76 catalogue pages now have original problem/data/model/variable/objective/constraint/decomposition sections, per-variant semantic notes, validation guidance, related examples and five accessible language tabs. `lib/template-library.json` drives these pages; code and byte-verified ZIP bundles are included.

22 small models are executable; the other 54 are **non-solving modeling blueprints**. Public benchmark comparison runner coverage remains 15/76. Neither teaching examples nor language wrappers increase that benchmark count. All 76 Python executions (22 solves plus 54 contract inspections) passed in local testing. The C11, C++17, Java and .NET 8 adapters compiled, and 24 execution/error/space-containing-path checks passed on macOS. Windows source branches are supplied but have not been executed. There are no native C/C++/Java/C# modeling bindings in this release: they run the same Python model with separate argv entries, forwarding output and exit status.

`node tests/template-library.mjs` checks the catalogue count, language tabs, distinct descriptions, status separation and SHA-256 of every downloadable archive. Runnable Python sources also live in the PATH repository's `examples/sdk/catalogue_library`, with automated SDK regression checks. No vendor template code was copied. Source reference links identify the independently reviewed problem definitions.
