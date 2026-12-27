"""Planificación óptima mediante programación entera (PuLP + CBC).

Minimiza el número de semestres y, como desempate, la diferencia entre
el semestre más cargado y el menos cargado. Respeta el tope de créditos,
prerrequisitos, corequisitos (mismo semestre), paridad de oferta,
créditos mínimos aprobados y cursos ya aprobados. Si el solver no
demuestra el óptimo dentro del tiempo límite se devuelve la mejor
heurística, marcada con ``fallback``.
"""

import math
import statistics
import time
import warnings
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Set, Tuple

import pulp

from .critical_path import earliest_semesters
from .graph import PrereqGraph
from .models import Course
from .planner import generate_study_plan

HEURISTIC_MODES = ("balanced", "fast", "low_risk")


@dataclass
class OptimalPlan:
    """Plan producido por ``optimal_study_plan``.

    Attributes:
        semesters: Cursos por semestre (pueden existir semestres vacíos
            por restricciones de paridad).
        optimal: True si el solver demostró el óptimo.
        fallback: Modo heurístico usado si no se demostró el óptimo.
        lower_bound: Cota inferior demostrada de semestres.
    """
    semesters: List[List[Course]]
    optimal: bool
    fallback: Optional[str]
    lower_bound: int


def credit_variance(plan: List[List[Course]]) -> float:
    """Varianza poblacional de los créditos por semestre del plan."""
    loads = [sum(course.credits for course in semester) for semester in plan]
    return statistics.pvariance(loads) if loads else 0.0


def compare_plans(
    graph: PrereqGraph,
    max_credits: int = 18,
    max_semesters: int = 12,
    completed: Optional[Iterable[str]] = None,
    time_limit: float = 10.0,
    include_optimal: bool = True,
) -> Dict[str, Dict[str, object]]:
    """Compara los modos de planificación por semestres y varianza de créditos.

    Returns:
        Modo → {'semesters', 'credit_variance'} (None si el modo no
        encuentra plan); el modo 'optimal' añade 'optimal' y 'fallback'.
    """
    completed = list(completed or [])
    result: Dict[str, Dict[str, object]] = {}
    for mode in HEURISTIC_MODES:
        try:
            plan = generate_study_plan(graph, max_credits, max_semesters, mode, completed)
        except ValueError:
            result[mode] = {"semesters": None, "credit_variance": None}
        else:
            result[mode] = {"semesters": len(plan), "credit_variance": credit_variance(plan)}
    if include_optimal:
        try:
            best = optimal_study_plan(graph, max_credits, max_semesters, completed, time_limit, result)
        except ValueError:
            result["optimal"] = {"semesters": None, "credit_variance": None, "optimal": False, "fallback": None}
            return result
        result["optimal"] = {
            "semesters": len(best.semesters),
            "credit_variance": credit_variance(best.semesters),
            "optimal": best.optimal,
            "fallback": best.fallback,
        }
    return result


def _best_heuristic(
    graph: PrereqGraph,
    max_credits: int,
    max_semesters: int,
    completed: List[str],
    stats: Optional[Dict[str, Dict[str, object]]],
) -> Optional[str]:
    stats = stats or compare_plans(graph, max_credits, max_semesters, completed, include_optimal=False)
    feasible = [mode for mode in HEURISTIC_MODES if stats[mode]["semesters"] is not None]
    if not feasible:
        return None
    return min(feasible, key=lambda m: (stats[m]["semesters"], stats[m]["credit_variance"]))


def _solve(
    graph: PrereqGraph,
    pending: List[Course],
    earliest: Dict[str, int],
    done: Set[str],
    max_credits: int,
    horizon: int,
    time_limit: float,
    lower_bound: int,
    balance: bool,
) -> Tuple[Optional[List[List[Course]]], bool]:
    """Resuelve una fase: mínimo de semestres o, con ``balance``, mínima
    dispersión de créditos usando exactamente ``horizon`` semestres.

    Returns:
        (plan o None, True si el resultado está demostrado).
    """
    semesters = range(1, horizon + 1)
    codes = {c.code for c in pending}
    prob = pulp.LpProblem("study_plan", pulp.LpMinimize)
    x = {
        (c.code, t): prob.add_variable(f"x_{i}_{t}", cat=pulp.LpBinary)
        for i, c in enumerate(pending)
        for t in semesters
        if t >= earliest[c.code] and c.is_offered_in_semester(t)
    }
    if any(not any((c.code, t) in x for t in semesters) for c in pending):
        return None, True

    def taken_by(code: str, last: int) -> pulp.LpAffineExpression:
        return pulp.lpSum(x[code, t] for t in range(1, last + 1) if (code, t) in x)

    base_credits = graph.completed_credits(done)
    for course in pending:
        prob += taken_by(course.code, horizon) == 1
        for prereq in graph.get_prerequisites(course.code) - done:
            for t in semesters:
                prob += taken_by(course.code, t) <= taken_by(prereq, t - 1)
        for partner in graph.get_co_requisites(course.code) & codes:
            if partner > course.code:
                for t in semesters:
                    if (course.code, t) in x or (partner, t) in x:
                        prob += x.get((course.code, t), 0) == x.get((partner, t), 0)
        if course.min_completed_credits:
            for t in semesters:
                if (course.code, t) in x:
                    earned = base_credits + pulp.lpSum(
                        other.credits * taken_by(other.code, t - 1)
                        for other in pending
                        if other.code != course.code
                    )
                    prob += course.min_completed_credits * x[course.code, t] <= earned

    loads = {
        t: pulp.lpSum(c.credits * x[c.code, t] for c in pending if (c.code, t) in x)
        for t in semesters
    }
    if balance:
        total = sum(c.credits for c in pending)
        l_max = prob.add_variable("l_max", lowBound=math.ceil(total / horizon))
        l_min = prob.add_variable("l_min", lowBound=0, upBound=total // horizon)
        prob += l_max - l_min
        for t in semesters:
            prob += loads[t] <= max_credits
            prob += l_max >= loads[t]
            prob += l_min <= loads[t]
    else:
        used = {t: prob.add_variable(f"u_{t}", cat=pulp.LpBinary) for t in semesters}
        prob += pulp.lpSum(used.values())
        prob += pulp.lpSum(used.values()) >= lower_bound
        for t in semesters:
            prob += loads[t] <= max_credits * used[t]
            if t > 1:
                prob += used[t] <= used[t - 1]
            for c in pending:
                if (c.code, t) in x:
                    prob += x[c.code, t] <= used[t]

    # shortcut: bundled CBC is deprecated in PuLP 3.3 and gone in 4.0; move to COIN_CMD + pulp[cbc] when upgrading.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        solver = pulp.PULP_CBC_CMD(msg=False, timeLimit=max(1, time_limit))
    try:
        prob.solve(solver)
    except pulp.PulpSolverError:
        return None, False
    if prob.sol_status not in (pulp.LpSolutionOptimal, pulp.LpSolutionIntegerFeasible):
        return None, prob.status == pulp.LpStatusInfeasible
    plan = [[c for c in pending if (c.code, t) in x and x[c.code, t].value() > 0.5] for t in semesters]
    while plan and not plan[-1]:
        plan.pop()
    return plan, prob.sol_status == pulp.LpSolutionOptimal


def optimal_study_plan(
    graph: PrereqGraph,
    max_credits: int = 18,
    max_semesters: int = 12,
    completed: Optional[Iterable[str]] = None,
    time_limit: float = 10.0,
    _heuristic_stats: Optional[Dict[str, Dict[str, object]]] = None,
) -> OptimalPlan:
    """Plan con el mínimo de semestres (desempate: créditos balanceados).

    Variables x[c,t] = 1 si el curso c se toma en el semestre t. Fase 1
    minimiza los semestres usados (se omite si la mejor heurística ya
    alcanza la cota inferior); fase 2 fija ese número y minimiza
    Lmax − Lmin, la diferencia de créditos entre el semestre más y menos
    cargado.

    Args:
        graph: Grafo acíclico de prerrequisitos.
        max_credits: Tope de créditos por semestre.
        max_semesters: Máximo de semestres permitido.
        completed: Cursos ya aprobados.
        time_limit: Segundos máximos para el solver (ambas fases).

    Returns:
        OptimalPlan; si el solver no demuestra el óptimo, el plan de la
        mejor heurística con ``optimal=False`` y ``fallback`` = modo.

    Raises:
        ValueError: Si el grafo tiene ciclos, un curso excede el tope o
            no existe plan dentro de ``max_semesters``.
    """
    start = time.perf_counter()
    done = {code.strip().upper() for code in (completed or [])}
    pending = [graph.courses[code] for code in sorted(graph.courses) if code not in done]
    earliest = earliest_semesters(graph, done)
    oversized = [c.code for c in pending if c.credits > max_credits]
    if oversized:
        raise ValueError(f"Courses exceed the maximum credit limit: {', '.join(oversized)}")
    if not pending:
        return OptimalPlan([], True, None, 0)
    total_credits = sum(c.credits for c in pending)
    lower_bound = max(max(earliest.values()), math.ceil(total_credits / max_credits))
    infeasible = ValueError("No feasible study plan could be completed within the semester limit")
    if lower_bound > max_semesters:
        raise infeasible

    best_mode = _best_heuristic(graph, max_credits, max_semesters, list(done), _heuristic_stats)
    heuristic_plan: List[List[Course]] = []
    if best_mode is not None:
        heuristic_plan = generate_study_plan(graph, max_credits, max_semesters, best_mode, done)

    def fallback() -> OptimalPlan:
        if best_mode is None:
            raise ValueError("The solver did not finish and no heuristic plan is feasible")
        return OptimalPlan(heuristic_plan, False, best_mode, lower_bound)

    args = (graph, pending, earliest, done, max_credits)
    semesters = len(heuristic_plan)
    if semesters != lower_bound:
        plan, proven = _solve(*args, len(heuristic_plan) or max_semesters, time_limit, lower_bound, False)
        if plan is None and proven:
            raise infeasible
        if plan is None or not proven:
            return fallback()
        semesters = len(plan)
    remaining = time_limit - (time.perf_counter() - start)
    plan, proven = _solve(*args, semesters, remaining, lower_bound, True)
    if plan is None or not proven:
        return fallback()
    return OptimalPlan(plan, True, None, lower_bound)
