"""Señales de costo persistidas como recomendaciones kind=costo (spec §3.4).
Reutiliza las RULES del briefing por fuente; el draft es texto determinista,
nunca pasa por el LLM."""
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import briefing

PERSISTED_RULES = (briefing.rule_spike_day, briefing.rule_project_concentration,
                   briefing.rule_subscription_missing)
IMPACT = {"warning": "alto", "info": "medio"}
# Un pico de céntimos no es una recomendación: el día debe costar al menos esto.
MIN_SPIKE_USD = 1.0
# Un pico solo es accionable mientras el día cae en los últimos N días (incluido hoy).
# La regla del briefing mira el mes completo; aquí se acota para que la alerta caduque.
SPIKE_WINDOW_DAYS = 7
# Histéresis de la concentración: una señal nueva exige más share que el que
# mantiene una ya abierta, para que no aparezca y desaparezca por un día.
CONCENTRATION_ENTER_SHARE = 0.75
CONCENTRATION_KEEP_SHARE = 0.65


def _max_day_cost(window_rows):
    per_day = {}
    for r in window_rows:
        per_day[r["date"]] = per_day.get(r["date"], 0.0) + (r["cost"] or 0)
    return max(per_day.values(), default=0.0)


def _projects_with_cost(window_rows):
    return {r["project"] for r in window_rows if (r["cost"] or 0) > 0}


def _worth_persisting(signal, ctx):
    """Descarta señales que son ciertas pero no informan: 'un proyecto concentra el
    100 %' cuando solo hay uno, y picos de céntimos."""
    if signal["id"] == "project_concentration" and len(_projects_with_cost(ctx["window_rows"])) < 2:
        return False
    if signal["id"] == "spike_day" and _max_day_cost(ctx["window_rows"]) < MIN_SPIKE_USD:
        return False
    return True


def _top_project_share(window_rows):
    costs = briefing._project_costs(window_rows)
    total = sum(costs.values())
    if total <= 0:
        return None, 0.0
    project, cost_usd = max(costs.items(), key=lambda kv: (kv[1], kv[0]))
    return project, cost_usd / total


def project_from_link(link):
    values = parse_qs(urlparse(link or "").query).get("proyecto")
    return values[0] if values else None


def _draft(signal, source, project):
    label = briefing.SOURCE_LABELS[source]
    if signal["id"] == "spike_day":
        return (f"Revisa el día marcado en {label} ({signal['link']} en el dashboard):\n"
                "1. Ordena las sesiones de ese día por costo y abre la más cara.\n"
                "2. Decide si fue un uso puntual o algo repetible (contexto muy largo, reintentos en bucle, "
                "modelo más caro de lo necesario).\n"
                "3. Si es repetible, fija una pauta: /compact antes de tareas largas o un modelo más barato "
                "para lo rutinario.")
    if signal["id"] == "project_concentration":
        name = project.rstrip("/").split("/")[-1] if project else "el proyecto"
        return (f"{name} concentra la mayor parte del gasto de {label} este mes. Opciones:\n"
                "1. Revisa sus sesiones más largas y qué contexto cargan en cada turno.\n"
                "2. Recorta el CLAUDE.md/AGENTS.md del proyecto a lo imprescindible.\n"
                "3. Usa un modelo más barato para tareas rutinarias de ese proyecto.")
    return ("Abre Configuración → ROI e indica el costo mensual y la fecha de inicio de tu plan "
            f"de {label}. Con eso el dashboard compara suscripción frente a precio de API.")


def _spike_in_window(signal, today):
    day = parse_qs(urlparse(signal["link"]).query).get("dia", [None])[0]
    return bool(day) and day >= (today - timedelta(days=SPIKE_WINDOW_DAYS - 1)).isoformat()


def cost_recommendations(project_rows, model_rows, settings, today, roots=None, accounts=None,
                         open_concentrations=frozenset()):
    out = []
    for source in briefing.PROJECT_SOURCES:
        ctx = briefing.build_context(project_rows, model_rows, settings, today, source, roots=roots,
                                accounts=accounts)
        for rule in PERSISTED_RULES:
            signal = rule(ctx)
            if not signal or not _worth_persisting(signal, ctx):
                continue
            if signal["id"] == "spike_day" and not _spike_in_window(signal, today):
                continue
            project = project_from_link(signal["link"])
            if signal["id"] == "project_concentration":
                top, share = _top_project_share(ctx["window_rows"])
                keep = (source, top) in open_concentrations
                if share <= (CONCENTRATION_KEEP_SHARE if keep else CONCENTRATION_ENTER_SHARE):
                    continue
            # Los tokens de una concentración son los de ese proyecto, no los de toda la fuente.
            scope = ([r for r in ctx["window_rows"] if r["project"] == project]
                     if project else ctx["window_rows"])
            out.append({
                "tool": source,
                "tokens": briefing.sum_tokens(scope),
                "pattern": signal["title"][:120],
                "kind": "costo",
                "description": " · ".join(signal["evidence"])[:400],
                "impact": IMPACT.get(signal["severity"], "medio"),
                "evidence": {"rule": signal["id"], "items": signal["evidence"], "link": signal["link"],
                             "projects": [project] if project else [], "sources": [source]},
                "draft": _draft(signal, source, project),
                "signature": {"rule": signal["id"], "source": source, "project": project},
                "generator": "costo",
            })
    return out
