"""Tabla de precios de lista (USD por millón de tokens) y cálculo de costo.
Compartida por los collectors que estiman costo (claude_code, codex).
OpenCode no usa este módulo porque ya reporta su propio costo calculado.

Los precios viven en la tabla `pricing` de history.db (ver history.py's
_SCHEMA, Task 13). `_DEFAULT_SNAPSHOT` es solo el snapshot de bootstrap:
si la tabla está vacía en el primer uso, se inserta este snapshot y a
partir de ahí la base de datos es la fuente de verdad. Para actualizar
precios en producción, usar `collectors/sync_pricing.py`, no editar este
dict (salvo para cambiar el propio valor de bootstrap).
"""
import datetime
import sqlite3

import history

# Precios de lista de Anthropic (USD por millón), página oficial de precios.
# "long": tarifa de prompts por encima de `threshold` tokens (prompt = input +
# cache_read + cache_write de la petición). Solo Haiku 5.5 la tiene.
_DEFAULT_SNAPSHOT = {
    "claude-opus-5":             {"input": 5.0,  "output": 25.0, "cache_read": 0.5,  "cache_write": 6.25},
    "claude-opus-5-5":           {"input": 4.0,  "output": 20.0, "cache_read": 0.2,  "cache_write": 5.0},
    "claude-sonnet-5":           {"input": 2.0,  "output": 10.0, "cache_read": 0.2,  "cache_write": 2.5},
    "claude-sonnet-5-5":         {"input": 2.0,  "output": 10.0, "cache_read": 0.1,  "cache_write": 2.5},
    "claude-haiku-5-5": {
        "input": 0.1, "output": 0.5, "cache_read": 0.01, "cache_write": 0.125,
        "long": {"threshold": 100_000, "input": 0.5, "output": 2.5,
                 "cache_read": 0.05, "cache_write": 0.625},
    },
    "claude-haiku-4-5-20251001": {"input": 1.0,  "output": 5.0,  "cache_read": 0.1,  "cache_write": 1.25},
    "claude-fable-5":            {"input": 10.0, "output": 50.0, "cache_read": 1.0,  "cache_write": 12.5},
    # Modelos OpenAI vistos en Codex (precios de lista aproximados, ajustar si cambian)
    # OpenAI, developers.openai.com/api/docs/models (consultado 2026-12-27). Prompts >272K tokens cuestan más: no modelado.
    "gpt-5.5":                   {"input": 5.0,  "output": 30.0, "cache_read": 0.5,  "cache_write": 0.0},
    "gpt-5.6-terra":             {"input": 2.0,  "output": 12.0, "cache_read": 0.2,  "cache_write": 0.0},
    # Gemini (Antigravity/agy): página oficial de precios de la API de Gemini, aistudio.google.com/docs/pricing (consultado 2026-12-26).
    # Tarifa estándar de cada sección de la página; Flex/Batch y Priority no se modelan.
    "gemini-helium":             {"input": 1.5,  "output": 7.5,  "cache_read": 0.075, "cache_write": 0.0},
    "gemini-4-hydrogen":         {"input": 1.5,  "output": 7.5,  "cache_read": 0.075, "cache_write": 0.0},
    "gemini-4-neon":             {"input": 3.0,  "output": 15.0, "cache_read": 0.15,  "cache_write": 0.0},
    "gemini-4-carbon":           {"input": 4.0,  "output": 20.0, "cache_read": 0.2,   "cache_write": 0.0},
    # Sin verificar: gpt-5.5-fast y gpt-5.5-mini no aparecen en la documentación consultada.
    # Se mantienen por compatibilidad; revisar si se usan.
    "gpt-5.5-fast":              {"input": 2.5,  "output": 10.0, "cache_read": 0.25, "cache_write": 2.5},
    "gpt-5.5-mini":              {"input": 0.5,  "output": 2.0,  "cache_read": 0.05, "cache_write": 0.5},
}
DEFAULT_PRICE = None  # sin default silencioso: modelo desconocido -> costo None

# Cache en memoria de la tabla pricing, por db_path. cost_of() se llama una vez
# por mensaje en el loop de recolección (claude_code.py/codex.py), así que abrir
# una conexión SQLite nueva por llamada es una regresión de performance medible
# (~1.7s de 2.3s totales sobre 12,405 mensajes). El cache solo se invalida
# explícitamente vía reset_cache() (p.ej. entre corridas de test).
_PRICING_CACHE = {}


def reset_cache():
    """Limpia el cache de pricing en memoria. Usar en tests para aislar estado
    entre corridas; un proceso de servidor de larga duración recarga solo al
    reiniciar, que es el comportamiento esperado."""
    _PRICING_CACHE.clear()


def _load_pricing(db_path):
    if db_path is None:
        db_path = history.DB_PATH_DEFAULT

    if db_path in _PRICING_CACHE:
        return _PRICING_CACHE[db_path]

    history.ensure_schema(db_path)

    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    cur = con.cursor()
    cur.execute("SELECT COUNT(*) AS n FROM pricing")
    if cur.fetchone()["n"] == 0:
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        for model, rates in _DEFAULT_SNAPSHOT.items():
            cur.execute(
                "INSERT OR REPLACE INTO pricing (model, %s, updated_at) VALUES (?, %s, ?)"
                % (", ".join(ROW_COLUMNS), ", ".join("?" * len(ROW_COLUMNS))),
                (model,) + row_values(rates) + (now,),
            )
        con.commit()

    cur.execute("SELECT model, %s FROM pricing" % ", ".join(ROW_COLUMNS))
    result = {row["model"]: rates_from_row(row) for row in cur.fetchall()}
    con.close()
    _PRICING_CACHE[db_path] = result
    return result


# Columnas de la tabla pricing que describen una tarifa (sin model ni updated_at).
ROW_COLUMNS = (
    "input", "output", "cache_read", "cache_write",
    "long_threshold", "input_long", "output_long", "cache_read_long", "cache_write_long",
)


def row_values(rates):
    """Valores de ROW_COLUMNS para una entrada de snapshot (o NULL si no hay tramo)."""
    long = rates.get("long")
    return (
        rates["input"], rates["output"], rates["cache_read"], rates["cache_write"],
        long["threshold"] if long else None,
        long["input"] if long else None,
        long["output"] if long else None,
        long["cache_read"] if long else None,
        long["cache_write"] if long else None,
    )


def rates_from_row(row):
    base = {"input": row["input"], "output": row["output"],
            "cache_read": row["cache_read"], "cache_write": row["cache_write"]}
    if row["long_threshold"] is not None:
        base["long"] = {
            "threshold": row["long_threshold"],
            "input": row["input_long"], "output": row["output_long"],
            "cache_read": row["cache_read_long"], "cache_write": row["cache_write_long"],
        }
    return base


def price_for(model, db_path=None):
    """Tarifa de la clave más larga que aparece en el nombre del modelo.
    La clave más larga gana para que `claude-sonnet-5-5` no tome la de `claude-sonnet-5`."""
    if not model:
        return None
    rates = _load_pricing(db_path)
    matches = [key for key in rates if key in model]
    if not matches:
        return None
    return rates[max(matches, key=len)]


def _tier(p, prompt_tokens):
    long = p.get("long")
    if long and prompt_tokens > long["threshold"]:
        return long
    return p


def cost_of(input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, model, db_path=None):
    p = price_for(model, db_path=db_path)
    if p is None:
        return None
    inp = input_tokens or 0
    cr = cache_read_tokens or 0
    cw = cache_write_tokens or 0
    # Anthropic cuenta el prompt completo (incluidos cache reads y writes) para el tramo.
    rates = _tier(p, inp + cr + cw)
    return (
        inp * rates["input"]
        + (output_tokens or 0) * rates["output"]
        + cr * rates["cache_read"]
        + cw * rates["cache_write"]
    ) / 1_000_000
