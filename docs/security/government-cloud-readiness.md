# Government cloud readiness

[Enterprise requirements](../specs/enterprise-requirements.md) · Future evaluation only

The initial use case is commercial. Public tests use synthetic inputs. This design makes no claim of IL4 authorization, suitability for controlled information or compliance certification.

## Evidence to prepare

- Define the system boundary, actors, information categories and permitted data flows with the mission owner. Identify inherited and application controls against the applicable baseline.
- Keep government identity, inference, memory, registries, logs, backups, keys and approval records independent of commercial operation. Move only reviewed and authorized artifacts through an approved transfer process.
- Package the runtime, dependencies, model inventory, offline vulnerability data, provenance, configuration and operating procedures for disconnected installation. Detect missing or expired prerequisites.
- Document applicable NIST SP 800-53 controls, STIG checks, approved cryptographic modules, exceptions, evidence owners and remediation status. Validate those choices in the intended environment.
- Test installation, access revocation, audit export, emergency suspension, restore and upgrade without external connectivity. Record unresolved differences from the deployment target.

## Decision boundary

An authorized cloud service and authorization of the mission system are distinct decisions. The deploying organization must evaluate its service offerings, configuration and risk with the relevant authorizing official. Refer to the [DoD Cloud Security Playbook, volume 1, page 31](https://dodcio.defense.gov/Portals/0/Documents/Library/CloudSecurityPlaybookVol1.pdf#page=31) and [DoD Cloud Computing Security](https://www.cyber.mil/dccs) for the applicable process. Recheck the guidance before a government pilot.
