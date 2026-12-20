"""The calculated figures a report may mention, and the check of every number in its text.

The check says that a number exists in the calculation of the month, with its unit. It does not
understand the sentence around it, so a person still reads and approves each report.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from pydantic import BaseModel

from app.modules.metrics.models import Better, DeltaKind, Format
from app.modules.metrics.numbers import (
    DIGITS,
    UNITS,
    Unit,
    format_value,
    month_name,
    number,
    period_label,
    rounded,
    shown,
)
from app.modules.metrics.query import shift
from app.modules.metrics.schemas import Snapshot
from app.modules.metrics.service import Calculated

# The panel uses the same pattern to mark the numbers (features/reports/figures.ts).
NUMBER = re.compile(r"[0-9]+(?:\.[0-9]{3})*(?:,[0-9]+)?(?:\s?(?:%|días))?")
# The groups with the most rows; more would hide what matters and weaken the check.
_MAX_GROUPS = 10


class Fact(BaseModel):
    value: float
    digits: int
    unit: Unit


class Figure(BaseModel):
    """A number written in the text and whether it matches the calculation."""

    text: str
    matches: bool
    expected: str | None


@dataclass(frozen=True)
class Change:
    """A difference, written in the units people use for it."""

    text: str
    fact: Fact


@dataclass
class Basis:
    """Everything a report can say: what is sent to Claude and what the check accepts."""

    period: str
    data: list[dict[str, Any]] = field(default_factory=list)
    facts: list[Fact] = field(default_factory=list)
    # Names that contain digits ("Bodega 2"): those are not figures.
    names: list[str] = field(default_factory=list)

    def value(self, value: float, kind: Format) -> str:
        self._add(Fact(value=value, digits=DIGITS[kind], unit=UNITS[kind]))
        return format_value(value, kind)

    def change(self, change: Change) -> str:
        self._add(change.fact)
        return change.text

    def name(self, name: str) -> str:
        if re.search("[0-9]", name) and name not in self.names:
            self.names.append(name)
        return name

    def _add(self, fact: Fact) -> None:
        if fact not in self.facts:
            self.facts.append(fact)


def difference(value: float, other: float, kind: Format) -> Change:
    size = abs(shown(value, kind) - shown(other, kind))
    if kind == "percent":
        return Change(f"{number(size, 1)} puntos", Fact(value=size, digits=1, unit=""))
    fact = Fact(value=size, digits=DIGITS[kind], unit=UNITS[kind])
    return Change(format_value(size, kind), fact)


def relative(value: float, previous: float, kind: Format) -> Change | None:
    """A change in a percentage is told in points, and nothing is a share of zero."""
    value, previous = shown(value, kind), shown(previous, kind)
    if kind == "percent" or previous == 0:
        return None
    size = abs((value - previous) / previous * 100)
    return Change(f"{number(size, 1)} %", Fact(value=size, digits=1, unit="%"))


def main_change(item: Snapshot) -> Change | None:
    if item.value is None or item.previous is None:
        return None
    share = relative(item.value, item.previous, item.format)
    if item.delta_kind == "relative" and share:
        return share
    return difference(item.value, item.previous, item.format)


def direction(value: float, previous: float, kind: Format) -> str:
    """Compares what is shown, so a change too small to see is not one."""
    after, before = shown(value, kind), shown(previous, kind)
    return "subió" if after > before else "bajó" if after < before else "se mantuvo"


def is_good(way: str, better: Better) -> bool:
    return way == "se mantuvo" or (way == "subió") == (better == "higher")


def collect(period: str, calculated: Iterable[Calculated]) -> Basis:
    basis = Basis(period)
    for month in (period, shift(period, -1)):
        basis._add(Fact(value=int(month[:4]), digits=0, unit=""))
    for item in calculated:
        basis.data.append(_metric(basis, item))
    return basis


def _metric(basis: Basis, item: Calculated) -> dict[str, Any]:
    shot = item.snapshot
    data: dict[str, Any] = {"indicador": basis.name(shot.name)}
    if shot.value is None:
        return {**data, "mes": "sin datos"}
    data["mes"] = basis.value(shot.value, shot.format)
    data |= _against(basis, shot.value, shot.previous, shot.format, shot.delta_kind, shot.better)
    data["es_mejor_si"] = "sube" if shot.better == "higher" else "baja"
    if shot.target is not None:
        data["meta"] = basis.value(shot.target, shot.format)
        data["cumple_la_meta"] = "sí" if shot.on_target else "no"
        gap = difference(shot.value, shot.target, shot.format)
        data["diferencia_con_la_meta"] = basis.change(gap)
    groups = {
        basis.name(dimension): [
            {
                "nombre": basis.name(row.label),
                "mes": basis.value(row.value, shot.format),
                **_against(
                    basis,
                    row.value,
                    item.before.get(dimension, {}).get(row.label),
                    shot.format,
                    shot.delta_kind,
                    shot.better,
                ),
            }
            for row in rows[:_MAX_GROUPS]
            if row.value is not None
        ]
        for dimension, rows in item.breakdowns.items()
    }
    return {**data, "por_grupo": groups} if groups else data


def _against(
    basis: Basis,
    value: float,
    previous: float | None,
    kind: Format,
    delta_kind: DeltaKind,
    better: Better,
) -> dict[str, str]:
    if previous is None:
        return {"mes_anterior": "sin datos"}
    data = {"mes_anterior": basis.value(previous, kind)}
    way = direction(value, previous, kind)
    if way == "se mantuvo":
        return {**data, "cambio": way}
    changes = [basis.change(difference(value, previous, kind))]
    if share := relative(value, previous, kind):
        changes.insert(0 if delta_kind == "relative" else 1, basis.change(share))
    data["cambio"] = f"{way} {' o '.join(changes)}"
    data["cambio_favorable"] = "sí" if is_good(way, better) else "no"
    return data


def check(
    paragraphs: Iterable[str], facts: list[Fact], names: list[str], period: str
) -> list[Figure]:
    """One figure for each different number; it matches only if it does everywhere."""
    found: dict[str, bool] = {}
    for paragraph in paragraphs:
        inside = _name_spans(paragraph, names)
        for match in NUMBER.finditer(paragraph):
            text = match.group()
            is_name = any(start <= match.start() and match.end() <= end for start, end in inside)
            ok = is_name or any(_same(text, fact) for fact in facts)
            found[text] = found.get(text, True) and ok
    missing = f"No aparece en el cálculo de {month_name(period)}"
    return [
        Figure(text=text, matches=ok, expected=None if ok else missing)
        for text, ok in found.items()
    ]


def _name_spans(paragraph: str, names: list[str]) -> list[tuple[int, int]]:
    return [
        match.span()
        for name in names
        for match in re.finditer(rf"(?<!\w){re.escape(name)}(?!\w)", paragraph, re.IGNORECASE)
    ]


def _same(text: str, fact: Fact) -> bool:
    digits = re.sub(r"[^0-9,]", "", text).replace(",", ".")
    unit = text.lstrip("0123456789.,").strip()
    # "Entre 92,6 y 94,8 %": the unit may be left out, never changed.
    if unit and unit != fact.unit:
        return False
    return Decimal(digits) == abs(rounded(fact.value, fact.digits))


def plain_text(basis: Basis, snapshots: list[Snapshot]) -> tuple[list[str], list[str]]:
    """The analysis without AI: only what the calculation says."""
    known = [item for item in snapshots if item.value is not None]
    if not known:
        return ["Las métricas no tienen datos para este mes."], []
    month = period_label(basis.period).capitalize()
    summary = [f"{month}: " + "; ".join(_sentence(item) for item in known) + "."]
    missed = [item.name for item in known if item.on_target is False]
    if missed:
        summary.append(f"Fuera de la meta: {', '.join(missed)}.")
    explanations = []
    for item in basis.data:
        for dimension, groups in item.get("por_grupo", {}).items():
            moved = [g for g in groups if g.get("cambio_favorable") == "no"]
            if item.get("cambio_favorable") == "no" and moved:
                listed = ", ".join(f"{g['nombre']} ({g['cambio']})" for g in moved[:3])
                explanations.append(
                    f"{item['indicador']} por {dimension}, grupos que empeoraron: {listed}."
                )
    return summary, explanations


def _sentence(item: Snapshot) -> str:
    text = f"{item.name}, {format_value(item.value, item.format)}"
    change = main_change(item)
    if change and item.value is not None and item.previous is not None:
        way = direction(item.value, item.previous, item.format)
        text += f" ({way}{'' if way == 'se mantuvo' else ' ' + change.text} frente al mes anterior)"
    return text
