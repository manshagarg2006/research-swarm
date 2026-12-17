# Security policy

## Supported versions

Only the latest release on the default branch receives security fixes.

## Reporting a vulnerability

Please report vulnerabilities privately through GitHub's **"Report a vulnerability"** (Security
Advisories) on this repository rather than in a public issue. Include steps to reproduce, the
affected version and the impact. You should receive an acknowledgement within 7 days.

Areas of particular interest: SSRF or redirect bypasses in the fetcher, prompt-injection paths
that let retrieved content influence actions, crashes from crafted documents, path traversal in
the dashboard, and secrets appearing in logs or reports.

The threat model and controls are described in [docs/SECURITY.md](docs/SECURITY.md).
