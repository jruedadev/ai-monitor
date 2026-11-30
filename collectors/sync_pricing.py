# collectors/sync_pricing.py
"""CLI para sincronizar precios hacia la tabla `pricing` de history.db.
Uso:
  python3 -m collectors.sync_pricing                   # dry-run contra SNAPSHOT
  python3 -m collectors.sync_pricing --write           # aplica SNAPSHOT a la tabla
  python3 -m collectors.sync_pricing --check           # exit 1 si hay diferencias (CI)
  python3 -m collectors.sync_pricing --online          # dry-run contra la página oficial
  python3 -m collectors.sync_pricing --online --write  # aplica los cambios de la página

Con --online solo se añaden modelos nuevos y se corrigen tarifas de modelos Claude.
Nunca se borran filas ni se tocan las de otros proveedores. Si la descarga o el
parseo fallan, o un cambio parece erróneo (más de MAX_JUMP veces el precio anterior),
no se escribe nada y el proceso sale con código distinto de cero.
"""
import argparse
import datetime
import http.client
import sqlite3
import sys

import history
from collectors import pricing, pricing_official
from collectors.pricing import _DEFAULT_SNAPSHOT as SNAPSHOT
from collectors.pricing import ROW_COLUMNS, row_values

# Editar el snapshot de bootstrap en collectors/pricing.py (_DEFAULT_SNAPSHOT)
# cuando un proveedor cambie precios, luego correr --write.

EXIT_FETCH_ERROR = 2
EXIT_IMPLAUSIBLE = 3
MAX_JUMP = 5.0


def _current_rows(db_path):
    if db_path is None:
        db_path = history.DB_PATH_DEFAULT
    history.ensure_schema(db_path)
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    cur = con.cursor()
    cur.execute("SELECT model, %s FROM pricing" % ", ".join(ROW_COLUMNS))
    rows = {r["model"]: dict(r) for r in cur.fetchall()}
    con.close()
    return rows


def _diff_rates(db_path, rates_by_model):
    current = _current_rows(db_path)
    added, changed = [], []
    for model, rates in rates_by_model.items():
        if model not in current:
            added.append(model)
        elif tuple(current[model][k] for k in ROW_COLUMNS) != row_values(rates):
            changed.append(model)
    return added, changed


def _diff(db_path):
    return _diff_rates(db_path, SNAPSHOT)


def _upsert(db_path, rates_by_model):
    if db_path is None:
        db_path = history.DB_PATH_DEFAULT
    history.ensure_schema(db_path)
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()

    con = sqlite3.connect(db_path)
    cur = con.cursor()
    for model, rates in rates_by_model.items():
        cur.execute(
            "INSERT OR REPLACE INTO pricing (model, %s, updated_at) VALUES (?, %s, ?)"
            % (", ".join(ROW_COLUMNS), ", ".join("?" * len(ROW_COLUMNS))),
            (model,) + row_values(rates) + (now,),
        )
    con.commit()
    con.close()

    pricing.reset_cache()


def write(db_path=None):
    _upsert(db_path, SNAPSHOT)


def check(db_path=None):
    if db_path is None:
        db_path = history.DB_PATH_DEFAULT
    added, changed = _diff(db_path)
    return not added and not changed


def _implausible(db_path, rates_by_model, changed):
    current = _current_rows(db_path)
    problems = []
    for model in changed:
        for key in ("input", "output"):
            old, new = current[model][key], rates_by_model[model][key]
            if old and new and max(old / new, new / old) > MAX_JUMP:
                problems.append(f"{model}: {key} {old} -> {new} (más de {MAX_JUMP:g} veces el precio anterior)")
    return problems


def run_online(db_path=None, write_changes=False, fetch=None):
    """Compara la tabla con la página oficial. Devuelve (código de salida, líneas de salida)."""
    if db_path is None:
        db_path = history.DB_PATH_DEFAULT
    try:
        page = (fetch or pricing_official.fetch_page)()
        rates = pricing_official.parse_official_pricing(page)
    except (OSError, ValueError, http.client.HTTPException) as exc:
        return EXIT_FETCH_ERROR, [f"No se actualizó nada: {exc}"]

    added, changed = _diff_rates(db_path, rates)
    if not added and not changed:
        return 0, ["Sin cambios respecto a la página oficial."]

    lines = [f"+ {m} (nuevo)" for m in added] + [f"~ {m} (precio distinto)" for m in changed]
    problems = _implausible(db_path, rates, changed)
    if problems:
        lines.append("Cambio rechazado por parecer erróneo; no se aplicó nada:")
        lines += ["  " + p for p in problems]
        return EXIT_IMPLAUSIBLE, lines

    if write_changes:
        _upsert(db_path, {m: rates[m] for m in added + changed})
        lines.append("Aplicado a la tabla pricing.")
    else:
        lines.append("Dry-run: usa --write para aplicar.")
    return 0, lines


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--online", action="store_true",
                        help="compara con la página oficial de precios en vez del SNAPSHOT")
    args = parser.parse_args(argv)

    if args.online:
        code, lines = run_online(write_changes=args.write)
        for line in lines:
            print(line)
        sys.exit(code)

    if args.check:
        sys.exit(0 if check() else 1)

    added, changed = _diff(None)
    for m in added:
        print(f"+ {m} (nuevo)")
    for m in changed:
        print(f"~ {m} (precio distinto)")
    if not added and not changed:
        print("Sin cambios.")

    if args.write:
        write()
        print("Aplicado a la tabla pricing.")


if __name__ == "__main__":
    main()
