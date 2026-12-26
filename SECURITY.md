# Security Policy

## Supported versions

Security fixes are applied to the latest version on the default branch.

## Reporting a vulnerability

Please do not publish credentials, personal information, or exploitable details in a public issue. Use GitHub's private vulnerability reporting feature for this repository when it is enabled. If private reporting is unavailable, contact the repository maintainer through the verified contact channel on the GitHub profile.

## Deployment guidance

- Enable `FAREN_AUTH_ENABLED=true` for network deployments and provision a unique bootstrap administrator password through a secret manager or protected environment configuration.
- Keep `FAREN_COOKIE_SECURE=true` behind HTTPS and use a trusted reverse proxy; do not publish the application directly to the public internet.
- Keep the database on a persistent, access-controlled volume.
- Do not expose the application directly to the public internet without HTTPS, network controls, backups, and an operational access policy.
- Do not commit `.env` files, credentials, or real supply-chain data containing restricted information.
- Treat operator-submitted observations as unverified until independently corroborated.
