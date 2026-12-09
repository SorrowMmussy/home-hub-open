# Security policy

## Supported versions

Home Hub is in early development. Only the latest commit on `main` receives security fixes.

## Reporting a vulnerability

Please do not open a public issue for a security problem.

Use GitHub's private vulnerability reporting: on the repository page, go to **Security → Report a
vulnerability**. Include what you found, how to reproduce it, and the version or commit you tested.
You can expect an acknowledgement within 7 days and an assessment within 14 days.

## Scope

In scope: authentication and sessions, the API, the web app, the container image, and the
module loader. Out of scope: issues that need physical access to the host, and reports about
deployments that disable the security defaults (for example, plain HTTP on an untrusted network).
