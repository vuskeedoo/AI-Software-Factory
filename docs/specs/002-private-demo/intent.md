# 002 · Show the factory privately

**Owner** · Portfolio operator

**Status** · Design review

I want to share a working demonstration with selected people while keeping the running service private. I need a simple way to grant a visitor access, see who still has access and revoke it. Visitors should see how the factory handles a request, a failed test, a correction and an approval using synthetic information.

I also need one place to manage resource limits. Before I apply a change I want to see what it will cost, which runs it affects and whether a more restrictive policy takes precedence.

The public repository contains reusable code and examples. The operator's hosted instance, guest list, session history, credentials and curated demonstration data stay in the private deployment. A future enterprise deployment has separate identity, data, configuration and audit records.

See the [draft specification](spec.md) for proposed defaults and acceptance tests.
