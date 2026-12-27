# Fuente Antigravity CLI (`agy`) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Añadir `agy` como fuente de uso de ai-monitor: tokens de entrada, salida y caché por proyecto, leídos en solo lectura desde `~/.gemini/antigravity-cli/`, sin coste estimado.

**Architecture:** Un módulo nuevo `collectors/agy.py` recorre `brain/<id>/.system_generated/logs/transcript.jsonl` (filas `PLANNER_RESPONSE`) y resuelve el proyecto con `conversation_summaries.db` y, como respaldo, `history.jsonl`. Devuelve el mismo contrato que `codex.py`. `main.py` y `history.py` lo registran como fuente por proyecto; el frontend lo añade a sus listas de fuentes.

**Tech Stack:** Python 3 stdlib (backend, `unittest`); React + TypeScript + Vite + Vitest (frontend).

**Spec:** `docs/superpowers/specs/2026-12-26-agy-fuente-design.md`

**Versión:** 1.5.0 (MINOR), desde 1.4.0

## Global Constraints

- Backend solo stdlib (`sqlite3`, `json`, `os`, `datetime`, `unittest`).
- Todas las bases de `agy` se abren con `file:<ruta>?mode=ro` y `uri=True`. El colector nunca escribe ni crea archivos en `~/.gemini/antigravity-cli/`.
- El coste se calcula con `pricing.cost_of` (tabla `pricing` de `history.db`) tras normalizar el id del modelo quitando el sufijo de nivel (`-low`, `-medium`, `-high`, `-xhigh`). Los ids sin tarifa (`-tiered-*`, `gemini-4-argon`, desconocidos) suman 0 y marcan `cost_incomplete = True`. Las tarifas son las de la spec §4.4; no se asigna ningún otro precio.
- Ninguna ruta de una máquina concreta en el código: `os.path.expanduser("~/.gemini/antigravity-cli")`.
- Ningún texto de prompts, respuestas, argumentos ni salidas de herramientas sale del colector ni se guarda en `history.db`.
- `history.db` no cambia de esquema y nunca se poda.
- Mensajes de commit sin `Co-Authored-By: Claude` ni `Claude-Session:`. Commits `feat:`/`fix:` sin `!` (esta spec es MINOR). Cada tarea con cambio visible añade su línea a `## [Sin publicar]` de `CHANGELOG.md` en su propio commit.
- Las conversaciones de prueba (`scratchpad/agy-test`) se incluyen en el colector: no hay lógica de exclusión por nombre.

## File Structure

- Create: `collectors/agy.py`: lectura de `transcript.jsonl`, resolución de proyecto, forma del contrato.
- Create: `tests/test_agy.py`: tests unitarios con fixtures sintéticos en un directorio temporal.
- Modify: `collectors/pricing.py` (`_DEFAULT_SNAPSHOT`, cuatro filas Gemini) y `tests/test_pricing.py`.
- Modify: `main.py`: importa `agy`, añade `sources["agy"]` en `collect_all()` y `"agy"` en `PROJECT_SOURCES`.
- Modify: `history.py`: añade `"agy"` a `source_names` de `record_snapshot`.
- Modify: `tests/test_main.py`, `tests/test_history.py`: cobertura de la nueva fuente.
- Modify: `dashboard/template.py` (`TAB_LABELS`) y `tests/test_template.py`.
- Modify: `frontend/src/index.css`: token `--viz-green` en modo claro, oscuro y `@theme`.
- Modify: `frontend/src/lib/sources.ts`: `SOURCE_META.agy`, `SOURCE_KEYS` y `SESSION_SOURCES` (o su equivalente).
- Modify: `frontend/src/lib/api.ts`: tipo de la respuesta de uso con `agy`.
- Modify: `frontend/src/lib/routes.ts`, `sessions.ts`, `settings.ts`, `briefing.ts`, `onboarding.ts`, `commands.ts`: añadir `agy` donde ya aparecen `codex`, `opencode` y `hermes`.
- Modify: `CHANGELOG.md`, `VERSION`, `frontend/package.json` y `frontend/package-lock.json` (solo en la tarea de release).

---

### Task 1: Tests del colector (rojos)

**Files:**
- Create: `tests/test_agy.py`

- [ ] **Step 1: Escribir los tests con fixtures sintéticos**

Crear `tests/test_agy.py` que construye en un `tempfile.TemporaryDirectory()` un árbol como el real:

```
<base>/brain/<conv1>/.system_generated/logs/transcript.jsonl
<base>/brain/<conv2>/.system_generated/logs/transcript.jsonl
<base>/conversation_summaries.db   (tabla conversation_summaries: conversation_id, title, workspace_uris, parent_conversation_id)
<base>/history.jsonl               (líneas con display, timestamp, workspace, conversationId)
```

Casos mínimos:
1. `conv1` en `/home/x/proyecto-a` con dos filas `PLANNER_RESPONSE` (modelo `gemini-helium-medium`, `input_tokens` 100 y 200, `cache_read_tokens` 0 y 50, `output_tokens` 10 y 20, `created_at` `2026-12-27T00:56:27Z`): el proyecto `/home/x/proyecto-a` sale con `input=300`, `output=30`, `cache_read=50`, `total_tokens=380` (300+30+50), `messages=2`, `session_count=1`, `cost=0.0007` (300×1.50 + 30×7.50 + 50×0.075, por millón, redondeado a 4 decimales), `cost_incomplete=False`, `by_day["2026-12-27"]["tokens"]=380`.
1a. Normalización: `gemini-helium-xhigh` y `gemini-helium` cobran la misma tarifa que `gemini-helium-medium`.
1c. `conv4` con modelo `gemini-4-hydrogen-tiered-high` y `gemini-4-argon`: esos pasos suman 0 y el proyecto sale con `cost_incomplete=True`.
1b. `workspace_uris` URL-encoded (`["file:///home/x/mi%20proyecto"]`): el proyecto sale como `/home/x/mi proyecto` (`urllib.parse.unquote`).
2. Una fila `PLANNER_RESPONSE` sin `output_tokens` y una línea JSON corrupta: se saltan y no cuentan en `messages`.
3. `conv2` sin fila en `conversation_summaries.db` pero con `workspace` en `history.jsonl`: se atribuye a ese `workspace`.
4. `conv3` sin `workspace_uris` ni entrada en `history.jsonl`: se atribuye a `unknown`.
5. Base directory inexistente: `collect(base_dir=<ruta inexistente>)` devuelve `{}`.
6. `conversation_summaries.db` corrupta (bytes aleatorios): los tokens siguen, el proyecto cae a `history.jsonl` o `unknown`.
7. Solo lectura: abrir la base con `sqlite3.connect("file:...?mode=ro", uri=True)` y comprobar que un `INSERT` levanta `sqlite3.OperationalError`. Y que `collect()` no crea archivos nuevos en el directorio (listar antes y después).

- [ ] **Step 2: Ejecutar y verificar que fallan**

Run: `python3 -m unittest tests.test_agy -v`
Expected: FAIL con `ModuleNotFoundError: No module named 'collectors.agy'` o equivalente.

- [ ] **Step 3: Commit**

```bash
git add tests/test_agy.py
git commit -m "test(agy): añade tests del colector de Antigravity CLI"
```

---

### Task 2: Implementar `collectors/agy.py`

**Files:**
- Create: `collectors/agy.py`
- Test: `tests/test_agy.py`

- [ ] **Step 1: Implementar el colector**

Forma de `collect`:

```python
def collect(base_dir=None, db_path=None):
    """Devuelve {ruta_proyecto: dict} con la forma del contrato de codex.py.
    db_path se pasa a pricing.cost_of. Devuelve {} si no hay datos.
    Nunca propaga sqlite3.Error ni OSError."""
```

Comportamiento:
- `base_dir` por defecto `~/.gemini/antigravity-cli`. Si no es un directorio, `{}`.
- Recorre `brain/*/.system_generated/logs/transcript.jsonl`. Por cada línea: `json.loads` en `try`, se salta si falla o no es dict, o si `type != "PLANNER_RESPONSE"`, o si falta `input_tokens` u `output_tokens` (enteros).
- `conversation_id` = nombre de la carpeta de `brain/`.
- Proyecto: `conversation_summaries.workspace_uris` (JSON array, primer `file://` sin prefijo y con `urllib.parse.unquote`); si falla, `history.jsonl` (última línea con ese `conversationId` y su `workspace`); si no, `unknown`.
- Sesión: `title` de `conversation_summaries.title` (o `""`), `first_ts`/`last_ts` del `created_at` mín/máx, `date` = `first_ts[:10]`.
- `by_day` agrupa por `created_at[:10]`.
- Fórmula: `total_tokens = input + output + cache_read + cache_write` (con `cache_write = 0`), igual que `claude_code.py`, `opencode.py` y `hermes.py`; `cache_read` suma `cache_read_tokens` (0 si falta). Lo mismo para `by_day[...]["tokens"]` y `sessions_detail[...]["tokens"]`.
- Coste: por cada paso, `model_base = quitar_sufijo_de_nivel(model)`; `cost_of(input, output, cache_read, 0, model_base, db_path=db_path)`. Si devuelve `None`, el paso suma 0 y `cost_incomplete = True` en su proyecto. Si no, suma al coste. El total de cada proyecto se redondea a 4 decimales, como en codex.
- Abrir las bases con `mode=ro`. Cualquier `sqlite3.Error` o `OSError` en summaries o history degrada al respaldo, nunca aborta.

- [ ] **Step 2: Ejecutar tests**

Run: `python3 -m unittest tests.test_agy -v`
Expected: todos PASS.

- [ ] **Step 3: Commit**

```bash
git add collectors/agy.py tests/test_agy.py
git commit -m "feat(agy): lee tokens por paso de Antigravity CLI desde transcript.jsonl"
```

Añadir antes del commit la línea en `CHANGELOG.md` bajo `## [Sin publicar]` → `### Añadido`: `- Nueva fuente: Antigravity CLI (agy). Muestra tokens de entrada, salida y caché por proyecto, y coste estimado con las tarifas oficiales de Gemini para los modelos conocidos.`

### Task 2b: Tarifas de Gemini para los ids de agy

**Files:**
- Modify: `collectors/pricing.py` (`_DEFAULT_SNAPSHOT`)
- Test: `tests/test_pricing.py`

- [ ] **Step 1: Test rojo**

Añadir en `tests/test_pricing.py` un caso que compruebe, con `db_path` temporal, que `cost_of(1_000_000, 0, 0, 0, "gemini-helium")` devuelve `1.5`, que la salida de `gemini-4-neon` cuesta `15.0` por millón, y que `cost_of(..., "gemini-4-argon")` devuelve `None`.

Run: `python3 -m unittest tests.test_pricing -v` → FAIL.

- [ ] **Step 2: Añadir las cuatro filas**

En `_DEFAULT_SNAPSHOT` de `collectors/pricing.py`, con el comentario `# Gemini (Antigravity/agy), página oficial de precios de la API, consultada 2026-12-26`:

```python
"gemini-helium":     {"input": 1.5, "output": 7.5,  "cache_read": 0.075, "cache_write": 0.0},
"gemini-4-hydrogen": {"input": 1.5, "output": 7.5,  "cache_read": 0.075, "cache_write": 0.0},
"gemini-4-neon":     {"input": 3.0, "output": 15.0, "cache_read": 0.15,  "cache_write": 0.0},
"gemini-4-carbon":   {"input": 4.0, "output": 20.0, "cache_read": 0.2,   "cache_write": 0.0},
```

- [ ] **Step 3: Aplicar a la base y verificar**

Run: `python3 -m collectors.sync_pricing --write`, después `python3 -m collectors.sync_pricing --check`. Expected: las cuatro filas aparecen y no hay diferencias.

- [ ] **Step 4: Tests verdes y commit**

Run: `python3 -m unittest tests.test_pricing -v` → PASS.

```bash
git add collectors/pricing.py tests/test_pricing.py CHANGELOG.md
git commit -m "feat(pricing): añade tarifas oficiales de Gemini para los modelos de agy"
```

Línea en `CHANGELOG.md` bajo `### Añadido`: `- Tarifas de Gemini (Helium, Hydrogen, Neon, Carbon) para estimar el coste de Antigravity CLI.`

---

### Task 3: Registrar la fuente en `main.py` y `history.py`

**Files:**
- Modify: `main.py` (`collect_all`, `PROJECT_SOURCES`)
- Modify: `history.py` (`record_snapshot`, `source_names`)
- Test: `tests/test_main.py`, `tests/test_history.py`

- [ ] **Step 1: Tests rojos**

En `tests/test_main.py`: `collect_all()` (con colectores parcheados por `unittest.mock.patch`) devuelve la clave `agy`; `combine_projects` suma `agy` por proyecto.
En `tests/test_history.py`: `record_snapshot` escribe filas con `source = "agy"` y no toca otras fuentes.

Run: `python3 -m unittest tests.test_main tests.test_history -v` → FAIL en los casos nuevos.

- [ ] **Step 2: Implementar**

En `main.py`: `from collectors import agy` junto a los demás; `sources["agy"] = agy.collect()` en `collect_all()`; `PROJECT_SOURCES = ("codex", "opencode", "hermes", "agy")`.
En `history.py`: `"agy"` en la tupla `source_names` de `record_snapshot`.

- [ ] **Step 3: Tests verdes**

Run: `python3 -m unittest tests.test_main tests.test_history -v` → PASS.

- [ ] **Step 4: Commit**

```bash
git add main.py history.py tests/test_main.py tests/test_history.py CHANGELOG.md
git commit -m "feat(agy): registra la fuente agy en la recolección y el histórico"
```

---

### Task 4: Verificación de la API y del JSON

**Files:**
- Test: `tests/test_server.py` (si hay caso de `/api/usage` o `/api/history` que enumere fuentes), `tests/test_main.py`

- [ ] **Step 1: Comprobar la forma de la salida**

Run: `python3 main.py --json | python3 -c "import json,sys; d=json.load(sys.stdin); print(sorted(d.get('sources',{}).keys()))"`
Expected: la lista incluye `agy` (aunque sea `{}` si no hay datos).

- [ ] **Step 2: Añadir caso de API si existe un test que enumere fuentes**

Solo si `tests/test_server.py` ya valida la lista de claves de `/api/usage`. Añadir `agy` a esa aserción con una respuesta sintética.

- [ ] **Step 3: Suite backend completa**

Run: `python3 -m unittest discover -s tests -v`
Expected: PASS completo.

- [ ] **Step 4: Commit (solo si hubo cambios)**

```bash
git add tests/test_server.py
git commit -m "test(api): incluye agy en la forma de /api/usage"
```

---

### Task 5: Frontend — añadir `agy` a las listas de fuentes

**Files:**
- Modify: `frontend/src/lib/sources.ts`, `api.ts`, `routes.ts`, `sessions.ts`, `settings.ts`, `briefing.ts`, `onboarding.ts`, `commands.ts`
- Test: los `*.test.ts` de esas carpetas

- [ ] **Step 1: Tests rojos**

Actualizar los tests que enumeran fuentes (`commands.test.ts`, `onboarding.test.ts`, `sessions.test.ts`, `settings.test.ts`, `projects.test.ts`) para que incluyan `agy` donde corresponda. Comprobar `sourceMeta("agy").label === "Antigravity"`.

Run: `cd frontend && npm test -- --run` → FAIL en los casos nuevos.

- [ ] **Step 2: Implementar**

- `frontend/src/index.css`: nuevo token `--viz-green` en los tres bloques (modo claro, modo oscuro y `@theme` como `--color-viz-green`). Valores propuestos: claro `#6b9e2a`, oscuro `#8fc24a`; comprobar contraste sobre el fondo de la tarjeta antes de cerrar.
- `sources.ts`: `agy: { label: "Antigravity", color: "var(--viz-green)", icon: Gem }` (`Gem` de `lucide-react`, distinto de `Sparkles`, que usa Claude Code); `"agy"` en `SOURCE_KEYS`.
- `dashboard/template.py`: añadir `agy: "Antigravity"` a `TAB_LABELS` (líneas 52-55). Test en `tests/test_template.py` que compruebe que la pestaña se renderiza con esa etiqueta.
- `api.ts`: `agy: Record<string, SourceProjectUsage>` junto a `hermes` en el tipo de uso.
- `routes.ts`, `sessions.ts` (`SESSION_SOURCES`), `settings.ts` y `briefing.ts` (`PROJECT_SOURCES`): añadir `agy` a cada lista.
- `onboarding.ts`: `if (available.agy) return "agy";` con el mismo orden de prioridad que las demás fuentes.
- `commands.ts`: sin cambio de lógica; solo ajustar el comentario si hace falta.

- [ ] **Step 3: Tests verdes y build**

Run: `cd frontend && npm test -- --run && npm run build`
Expected: PASS y build sin errores de tipos.

- [ ] **Step 4: Commit**

```bash
git add frontend/src CHANGELOG.md
git commit -m "feat(agy): muestra agy en las listas de fuentes del dashboard"
```

---

### Task 6: Validación sobre datos reales (sin commit)

**Files:** ninguno.

- [ ] **Step 1: Ejecutar el colector sobre `~/.gemini/antigravity-cli`**

Run: `python3 -c "from collectors import agy; import json; d=agy.collect(); print(json.dumps({k:{f:v[f] for f in ('input','output','cache_read','messages','session_count','cost_incomplete')} for k,v in d.items()}, indent=2))"`
Expected: al menos los proyectos `jrdv-finance` y `scratchpad/agy-test` con tokens > 0, y `cost` > 0 en los que usan solo `gemini-helium-*`. Los proyectos con ids `-tiered-*` o `argon` deben salir con `cost_incomplete: true`.

- [ ] **Step 2: Cruzar con `gen_metadata`**

Para cada conversación, la suma de `output_tokens` de `transcript.jsonl` debe igualar la suma de `f3` de los pasos de `gen_metadata` (`f1.f4.f3`), y la suma de `input_tokens` debe igualar la de `f1.f4.f2`. El decodificador de protobuf es un script temporal fuera del repo (se usó en la fase de investigación, en el scratchpad de la sesión); no se añade al proyecto. Si no cuadra, parar y revisar el mapeo antes de publicar.

- [ ] **Step 3: Revisar salida en `main.py --json` y en el dashboard**

Run: `python3 main.py --json` y comprobar `agy`. Y `python3 main.py --html <ruta-de-salida>` con una ruta temporal, para revisar que la pestaña "Antigravity" aparece.

No hay commit en esta tarea.

---

### Task 7: Release v1.5.0

**Files:**
- Modify: `VERSION`, `frontend/package.json`, `frontend/package-lock.json`, `CHANGELOG.md`

- [ ] **Step 1: Decidir el incremento**

`## [Sin publicar]` tiene `Añadido` (la fuente agy) y `Corregido` (correcciones previas). Sin cambios incompatibles → MINOR → 1.5.0 (ya acordado en la spec).

- [ ] **Step 2: Actualizar versiones**

Write `1.5.0` into `VERSION`. Run `cd frontend && npm version 1.5.0 --no-git-tag-version`.

- [ ] **Step 3: Renombrar el changelog**

En `CHANGELOG.md`: `## [Sin publicar]` → `## [1.5.0] - 2026-12-26`, abrir un `## [Sin publicar]` vacío encima, y actualizar los enlaces de comparación al final.

- [ ] **Step 4: Suite completa y commit**

Run: `python3 -m unittest discover -s tests -v && cd frontend && npm test -- --run && npm run build`
Expected: PASS.

```bash
git add VERSION frontend/package.json frontend/package-lock.json CHANGELOG.md
git commit -m "chore(release): v1.5.0"
```

No se crea tag, no se hace push ni release en GitHub: eso se pide al usuario al terminar la rama (AGENTS.md).
