"""Map findings to one action.

Prescription notes cannot reach this code except as an added finding, so they can never remove
a finding or move the action toward approval.
"""

from collections.abc import Iterable

from core.schemas import Action, Finding, FindingType, Severity
from rules import policy
from rules.context import is_known


def action_for(finding: Finding) -> Action:
    if finding.severity == Severity.MINOR:
        return Action.COUNSEL_AND_APPROVE
    if finding.type == FindingType.CONTROLLED_SUBSTANCE and finding.severity == Severity.CRITICAL:
        return policy.CRITICAL_CONTROLLED_ACTION
    if finding.type == FindingType.UNVERIFIABLE and not is_known(finding.ingredients):
        return Action.ESCALATE  # a drug the tables do not know: only a person can check it
    return policy.ACTION_BY_TYPE.get(finding.type, Action.CLARIFY)


def decide(findings: Iterable[Finding], also: Iterable[Action] = ()) -> Action:
    """`also`: actions asked for by something other than a finding, such as required counseling.
    Like a finding, they can only move the action away from approval."""
    wanted = {action_for(f) for f in findings} | {*also, Action.APPROVE}
    return next(action for action in policy.ACTION_PRIORITY if action in wanted)
