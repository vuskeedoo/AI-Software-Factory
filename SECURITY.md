# Security and reporting

This developer preview is for a single trusted operator on a private workstation and synthetic data. It has no public ingress, production connectors or delegated AWS credentials. Keep the API on loopback. Do not forward the port, provide remote shell access or share the owner code. Report issues privately to the maintainer. Redact personal data, account identifiers, session tokens and private logs.

Anyone who controls the local OS account or the private state directory can act as the operator. Keep the checkout and local executables trusted. Use an OS account with a private profile. The demo uses temporary sessions and invitation codes. Someone with a guest's name and unused code can redeem the invitation. Deliver codes privately. A name is a display label. External identity verification, HTTPS and private routing are required before remote onboarding.

The model chooses predicates from a closed set. Trusted code renders the example. Only this fixed program and curated tests may run inside Windows Sandbox. The headless probe uses the guest's System context. It is unsuitable for running arbitrary code or customer workloads. The model has no shell. There is no fallback to execution on the workstation.

See the [threat model](docs/security/threat-model.md) and [government readiness notes](docs/security/government-cloud-readiness.md). No enterprise authorization or production readiness is claimed.
