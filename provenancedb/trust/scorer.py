from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List


@dataclass
class TrustEvaluation:
    score: float
    level: str
    explanation: List[str]
    stale: bool
    review_due: bool

    def to_dict(self) -> Dict[str, Any]:
        return {
            "trust_score": self.score,
            "trust_level": self.level,
            "stale": self.stale,
            "review_due": self.review_due,
            "explanation": self.explanation,
        }


def classify_trust_level(score: float) -> str:
    if score >= 90:
        return "high_trust"
    if score >= 70:
        return "trusted"
    if score >= 50:
        return "provisional"
    if score >= 30:
        return "weak"
    return "unreliable"


def parse_duration_days(duration: str | None) -> int | None:
    if not duration:
        return None
    unit = duration[-1]
    val = int(duration[:-1])
    multipliers = {"d": 1, "w": 7, "m": 30, "y": 365}
    return val * multipliers[unit]


def evaluate_trust_and_lifecycle(
    record: Dict[str, Any],
    review_after: str | None = None,
    stale_after: str | None = None,
    now: datetime | None = None,
) -> TrustEvaluation:
    """Compute explainable v0.1 trust score and lifecycle freshness status."""
    now = now or datetime.now(timezone.utc)
    fields = record.get("fields", {})
    prov = record.get("provenance", {})
    trust = record.get("trust", {})

    explanation: List[str] = []

    has_source = bool(prov.get("source") or fields.get("source"))
    source_quality = 0.88 if has_source else 0.25
    if has_source:
        explanation.append("Primary source attached")
    else:
        explanation.append("No primary source linked")

    evidence_list = prov.get("evidence", [])
    ev_count = len(evidence_list) if isinstance(evidence_list, list) else 0
    if ev_count >= 3:
        evidence_strength = 0.95
    elif ev_count == 2:
        evidence_strength = 0.85
    elif ev_count == 1:
        evidence_strength = 0.72
    else:
        evidence_strength = 0.20
    explanation.append(f"{ev_count} supporting evidence record(s)")

    reviewer_conf = float(trust.get("confidence", fields.get("confidence", 0.5)))
    status = trust.get("status", "unverified")
    if status == "verified":
        explanation.append("Verified status confirmed")
    elif status == "disputed":
        reviewer_conf = min(reviewer_conf, 0.45)
        explanation.append("Record has disputed claims")

    # Freshness evaluation
    ts_raw = trust.get("last_verified_at") or record.get("updated_at") or record.get("created_at")
    age_days = 0
    if isinstance(ts_raw, str):
        parsed = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        age_days = max(0, (now - parsed).days)

    review_days = parse_duration_days(review_after)
    stale_days = parse_duration_days(stale_after)

    stale = bool(stale_days is not None and age_days > stale_days)
    review_due = bool(review_days is not None and age_days > review_days)

    if stale:
        freshness = 0.30
        explanation.append(f"Record is stale ({age_days}d > {stale_days}d threshold)")
    elif review_due:
        freshness = 0.70
        explanation.append(f"Review due ({age_days}d > {review_days}d window)")
    else:
        freshness = 1.00
        explanation.append("Last verified within freshness window")

    independence = 0.85 if ev_count >= 2 else 0.65

    raw_score = (
        (source_quality * 0.30)
        + (evidence_strength * 0.25)
        + (reviewer_conf * 0.20)
        + (freshness * 0.15)
        + (independence * 0.10)
    ) * 100.0

    # Honor explicit trust_score if stored and not stale, otherwise use computed score
    stored_score = fields.get("trust_score") if fields.get("trust_score") is not None else trust.get("score")
    final_score = round(float(stored_score), 1) if (stored_score is not None and not stale) else round(raw_score, 1)

    return TrustEvaluation(
        score=final_score,
        level=classify_trust_level(final_score),
        explanation=explanation,
        stale=stale,
        review_due=review_due,
    )
