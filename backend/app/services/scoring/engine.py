"""The scoring engine (Step 20). Reproduces the walkthrough table of the architecture document:

1. BANT: each group (budget, authority, need, timeline) adds its answer points, scaled
   to 100 by the group's maximum; the groups are weighted by the scoring version
   (Rahul: B 85, A 100, N 100, T 100 -> 0.25*85 + 0.15*100 + 0.35*100 + 0.25*100 = 96.25)
2. engagement: the points of every engagement rule that fires, kept within the version's
   range (-15 .. +10)
3. final = BANT + engagement, kept within 0..100, rounded half up (57.5 -> 58)
4. tier from the version's thresholds (Hot >= 75, Warm >= 50, Nurture >= 25, else Cold)
5. disqualified: not eligible for the lead's programme, or a disqualifier answer
   ("cannot afford"): tier Disqualified, nothing else changes it
6. override rules in priority order (lowest number first, so a later rule wins):
   min_tier raises, max_tier caps, close -> Cold and stops
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from app.services.scoring import conditions as C

DIMENSIONS = ("budget", "authority", "need", "timeline")
LETTERS = {"budget": "B", "authority": "A", "need": "N", "timeline": "T"}
HOT, WARM, NURTURE, COLD, DISQUALIFIED = "hot", "warm", "nurture", "cold", "disqualified"
RANK = {COLD: 1, NURTURE: 2, WARM: 3, HOT: 4}
CLOSE, MIN_TIER, MAX_TIER = "close", "min_tier", "max_tier"
TWO = Decimal("0.01")


def _d(value: Any) -> Decimal:
    return Decimal(str(value if value is not None else 0))


def _n(value: Decimal | None) -> str:
    """62.25 -> "62.25", 95.00 -> "95", -5 -> "-5" (for the reason text)."""
    if value is None:
        return "-"
    text = format(Decimal(value).normalize(), "f")
    return text


def _two(value: Decimal) -> Decimal:
    return value.quantize(TWO, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class Rule:
    code: str
    description: str
    condition: dict[str, Any]
    points: Decimal = Decimal(0)  # engagement rules
    effect: str | None = None  # override rules: min_tier | max_tier | close
    tier: str | None = None
    priority: int = 100


@dataclass(frozen=True)
class Version:
    """One scoring version (lq.scoring_config) with its active rules."""

    id: int | None
    label: str
    weights: dict[str, Decimal]
    engagement_min: Decimal = Decimal(-15)
    engagement_max: Decimal = Decimal(10)
    hot_min: Decimal = Decimal(75)
    warm_min: Decimal = Decimal(50)
    nurture_min: Decimal = Decimal(25)
    engagement_rules: tuple[Rule, ...] = ()
    override_rules: tuple[Rule, ...] = ()


@dataclass(frozen=True)
class Item:
    """One scoring data point and the lead's current answer."""

    code: str
    label: str
    dimension: str
    max_points: Decimal
    option: str | None = None
    answer: str | None = None  # how the answer reads (option label)
    points: Decimal = Decimal(0)
    disqualifier: bool = False


@dataclass
class Score:
    dimensions: dict[str, dict[str, Any]]
    bant: Decimal
    engagement: Decimal
    engagement_rules: list[dict[str, Any]]
    final: Decimal
    tier_calculated: str
    tier_final: str
    overrides: list[dict[str, Any]] = field(default_factory=list)
    disqualified: list[str] = field(default_factory=list)
    facts: dict[str, Any] = field(default_factory=dict)

    @property
    def overrides_applied(self) -> list[str]:
        return [o["code"] for o in self.overrides if o["changed"]]

    def part(self, dimension: str) -> Decimal | None:
        data = self.dimensions.get(dimension)
        return None if data is None else data["score"]

    def breakdown(self, version: Version) -> dict[str, Any]:
        return {
            "version": version.label,
            "weights": {k: float(v) for k, v in version.weights.items()},
            "dimensions": {
                k: {
                    "score": float(v["score"]),
                    "earned": float(v["earned"]),
                    "max": float(v["max"]),
                    "items": v["items"],
                }
                for k, v in self.dimensions.items()
            },
            "bant": float(self.bant),
            "engagement": float(self.engagement),
            "engagement_rules": self.engagement_rules,
            "final": float(self.final),
            "tier_calculated": self.tier_calculated,
            "tier_final": self.tier_final,
            "overrides": self.overrides,
            "disqualified": self.disqualified,
            "facts": {k: v for k, v in self.facts.items() if not isinstance(v, (list, dict))},
        }


def tier_for(score: Decimal, version: Version) -> str:
    if score >= version.hot_min:
        return HOT
    if score >= version.warm_min:
        return WARM
    if score >= version.nurture_min:
        return NURTURE
    return COLD


def _moves(effect: str | None, now: int, target: int) -> bool:
    """min_tier raises a lower tier; max_tier caps a higher one."""
    return (effect == MIN_TIER and now < target) or (effect == MAX_TIER and now > target)


def dimensions_of(items: list[Item]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for dimension in DIMENSIONS:
        members = [i for i in items if i.dimension == dimension]
        maximum = sum((i.max_points for i in members), Decimal(0))
        earned = sum((min(i.points, i.max_points) for i in members), Decimal(0))
        score = _two(earned * 100 / maximum) if maximum > 0 else Decimal(0)
        result[dimension] = {
            "score": score,
            "earned": earned,
            "max": maximum,
            "items": [
                {
                    "data_point": i.code,
                    "label": i.label,
                    "answer": i.answer,
                    "option": i.option,
                    "points": float(i.points),
                    "max_points": float(i.max_points),
                }
                for i in members
            ],
        }
    return result


def score(items: list[Item], facts: dict[str, Any], version: Version,
          *, not_eligible: str | None = None) -> Score:  # fmt: skip
    """not_eligible: why the lead is not eligible for its programme (None = it is, or unknown)."""
    dims = dimensions_of(items)
    bant = _two(
        sum((dims[d]["score"] * version.weights.get(d, Decimal(0)) for d in DIMENSIONS), Decimal(0))
    )

    fired = []
    raw = Decimal(0)
    for rule in version.engagement_rules:
        if C.test(rule.condition, facts):
            fired.append({"code": rule.code, "description": rule.description,
                          "points": float(rule.points)})  # fmt: skip
            raw += rule.points
    engagement = max(version.engagement_min, min(version.engagement_max, raw))

    final = (bant + engagement).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    final = max(Decimal(0), min(Decimal(100), final))
    calculated = tier_for(final, version)
    result = Score(
        dimensions=dims,
        bant=bant,
        engagement=engagement,
        engagement_rules=fired,
        final=final,
        tier_calculated=calculated,
        tier_final=calculated,
        facts=dict(facts),
    )

    if not_eligible:
        result.disqualified.append(not_eligible)
    for item in items:
        if item.disqualifier:
            result.disqualified.append(f"{item.label}: {item.answer or item.option}")
    if result.disqualified:
        result.tier_final = DISQUALIFIED
        return result

    tier = calculated
    for rule in sorted(version.override_rules, key=lambda r: (r.priority, r.code)):
        if not C.test(rule.condition, facts):
            continue
        before = tier
        if rule.effect == CLOSE:
            tier = COLD
        elif rule.tier in RANK and _moves(rule.effect, RANK[tier], RANK[rule.tier]):
            tier = rule.tier
        result.overrides.append(
            {
                "code": rule.code,
                "description": rule.description,
                "effect": rule.effect,
                "tier": rule.tier,
                "from": before,
                "to": tier,
                "changed": tier != before or rule.effect == CLOSE,  # close always counts
            }
        )
        if rule.effect == CLOSE:
            break
    result.tier_final = tier
    return result


def reason(result: Score, changed: list[str] | None = None) -> str:
    """A short sentence for the history: what changed and what decided the tier."""
    parts = []
    if changed:
        parts.append("Changed: " + ", ".join(changed[:4]))
    letters = " ".join(f"{LETTERS[d]} {_n(result.part(d))}" for d in DIMENSIONS)
    parts.append(f"BANT {_n(result.bant)} ({letters})")
    if result.engagement_rules:
        rules = ", ".join(f"{r['description'].lower()} {r['points']:+g}"
                          for r in result.engagement_rules)  # fmt: skip
        sign = "+" if result.engagement >= 0 else ""
        parts.append(f"engagement {sign}{_n(result.engagement)}: {rules}")
    if result.disqualified:
        parts.append("disqualified: " + "; ".join(result.disqualified))
    for override in result.overrides:
        if override["changed"]:
            parts.append(f"override: {override['description']} -> {override['to']}")
    parts.append(f"final {_n(result.final)} {result.tier_final}")
    text = "; ".join(parts)
    return text if len(text) <= 500 else text[:497] + "..."
