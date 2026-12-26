# Security

## Trust boundaries

The API validates HMAC-signed, expiring identities. Review actors come from the verified identity. Workspace ownership is enforced on reads and writes. Registered demo sessions can read the shared showcase and write only their own workspace. Cookies are Secure and HttpOnly in production. Mutating cookie requests require an allowed origin. The frontend proxy forwards only selected headers to a configured HTTPS backend.

## Input and resource controls

Request bodies and CSV files have byte and row limits. Online processing limits records, date density and estimated structural combinations. Demo processing also caps candidates at 5,000, permits one batch per session and allows four registered sessions. PostgreSQL advisory locks coordinate processing and cleanup. A 700 MB database threshold stops new demo processing. Sessions expire after one hour. Cleanup checks registry ownership and excludes the showcase.

The demo accepts synthetic data for exploration. Visitors must not upload personal or financial information. CSV parsing does not invoke image decoders. Model files cannot be uploaded through the API. Production checks the active artifact SHA-256 before deserialization. Custom artifacts require an explicit trusted checksum. Historical MiniLM fingerprints remain checked in research environments.

## Dependency assessment

The production profile excludes Pillow, matplotlib, Torch, Transformers and sentence-transformers. They are research or optional embedding dependencies. The production n-gram path does not import them. Historical MiniLM compatibility remains unresolved without matching local weights and package fingerprints.

The production audit reported LightGBM 4.7.0, CVE-2026-92786, a high-severity out-of-bounds write during SHAP prediction after loading a crafted text model. The public API accepts records only. The server loads a fixed artifact after checksum verification. No public route accepts a model path or model bytes. This reduces exposure to this specific input path. A compromised artifact, trusted checksum or deployment operator remains in scope. No fixed published version was identified during this review. Explicit risk acceptance is required before release. The finding remains open.

Earlier CVE-2024-43598 concerns distributed training listener input. LightGBM 4.6.0 included the relevant fix. The serving application does not start distributed training. See [LightGBM release](https://github.com/lightgbm-org/LightGBM/releases/tag/v4.6.0) and [current advisory](https://osv.dev/vulnerability/GHSA-fhjh-xqqj-cjf5).

The research environment reports Pillow 13.0.0, CVE-2026-137940. ImageMath integer division or modulo can crash on a signed image value and a minus-one operand. The [upstream advisory](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9) names 13.1.0 as patched. Check package availability before upgrading research environments. Pillow 13.0.0 addresses earlier fixes in the [release notes](https://github.com/python-pillow/Pillow/blob/main/docs/releasenotes/13.0.0.rst). Production excludes Pillow and does not process images.

The production Linux dependency lock includes hashes for the resolved packages. Regenerate it from the direct pins using the command in its header and review the resulting audit before release.

## Release limitations

Use only trusted dependencies and artifacts. Signed tokens are bearer credentials and must be rotated after exposure. Rate limiting is per process while PostgreSQL controls global processing and session limits. Free-tier availability and hosted TLS behavior require deployment verification. Public release needs explicit acceptance of the non-reachable LightGBM finding and fresh dependency scans.
