# Security design (pending)

Threat model: prompt injection, untrusted MCP content, unsafe native engine tools, excessive agency, credential leakage, microphone privacy, memory poisoning and duplicated actions. Define trust boundaries, tool scopes, OS isolation, approval/resolution rules, audit and redaction. Default deny; fail closed on missing enforcement. Do not enable real write-capable agent tools before isolation tests pass.
