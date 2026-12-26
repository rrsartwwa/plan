from enum import Enum


class PolicyDecision(str, Enum):
    ALLOW = "ALLOW"
    DENY = "DENY"


class PolicyRequest:
    def __init__(self, tenant_id: str, agent_id: str, tool: str, action: str):
        self.tenant_id = tenant_id
        self.agent_id = agent_id
        self.tool = tool
        self.action = action


class PolicyEngine:
    def __init__(self, default_allow: bool = False):
        self.default_allow = default_allow

    def decide(
        self,
        request: PolicyRequest,
        permissions: list[str],
    ) -> tuple[PolicyDecision, str]:
        denied = {
            "kubernetes.delete",
            "secrets.read",
            "production.deploy",
        }
        required_permission = f"tool:{request.tool}"
        if request.tool in denied:
            return PolicyDecision.DENY, "denied-tool"
        if required_permission not in permissions:
            return PolicyDecision.DENY, "missing-tool-permission"
        if not self.default_allow and request.tool not in {
            "repository.read",
            "repository.create_pr",
            "math.add",
        }:
            return PolicyDecision.DENY, "tool-not-allowlisted"
        return PolicyDecision.ALLOW, "allowlisted-tool"
