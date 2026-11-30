"""Lectura de la tabla de precios oficial de Anthropic (solo parseo, sin escribir).

La página lista una fila por modelo con cinco precios, en este orden:
entrada, salida, escritura de caché 5m, escritura de caché 1h y lecturas de caché.
ai-monitor usa entrada, salida, 5m y lecturas. Los modelos con tramo por tamaño de
prompt (Haiku 5.5) traen diez precios: cinco del tramo base y cinco del tramo alto.

El parser es estricto: si una fila no tiene exactamente 5 o 10 precios, o la tabla
no aparece, lanza ParseError en vez de adivinar. Quien llama no escribe nada en ese caso.
"""
import html as html_lib
import re
import urllib.request

OFFICIAL_URL = "https://platform.claude.com/docs/en/about-claude/pricing"
USER_AGENT = "ai-monitor-price-check"

FAMILY_RE = r"(?:Fable|Opus|Sonnet|Haiku|Mythos)"
ROW_START_RE = re.compile(r"Claude\s+(" + FAMILY_RE + r"\s+\d+(?:\.\d+)*)")
PRICE_RE = re.compile(r"\$(\d+(?:\.\d+)?)\s*/\s*MTok")
THRESHOLD_RE = re.compile(r"up to\s+([\d,]+)\s+tokens")
MIN_MODELS = 10


class ParseError(ValueError):
    pass


def fetch_page(url=OFFICIAL_URL, timeout=20):
    """Descarga la página oficial. Lanza OSError si la red falla o el tiempo se agota."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8", errors="replace")


def _flatten(fragment):
    # Las etiquetas se cambian por espacios: "$8 / MTok" debe quedar intacto.
    text = html_lib.unescape(re.sub(r"<[^>]+>", " ", fragment))
    return re.sub(r"\s+", " ", text)


def _pricing_table(page):
    for table in re.findall(r"<table.*?</table>", page, re.S):
        if "Prompt caching" in table and "Base tokens" in table:
            return table
    raise ParseError("no se encontró la tabla de precios en la página")


def _model_id(name):
    family, version = name.split(" ", 1)
    return "claude-%s-%s" % (family.lower(), version.replace(".", "-"))


def _rates(prices):
    return {
        "input": prices[0],
        "output": prices[1],
        "cache_write": prices[2],   # escritura 5m
        "cache_read": prices[4],    # hits and refreshes
    }


def parse_official_pricing(page):
    """Devuelve {model_id: rates} con el mismo formato que _DEFAULT_SNAPSHOT."""
    text = _flatten(_pricing_table(page))
    starts = list(ROW_START_RE.finditer(text))
    if not starts:
        raise ParseError("la tabla no contiene filas de modelos Claude")

    result = {}
    for i, match in enumerate(starts):
        end = starts[i + 1].start() if i + 1 < len(starts) else len(text)
        chunk = text[match.start():end]
        prices = [float(p) for p in PRICE_RE.findall(chunk)]
        model = _model_id(match.group(1))
        if model in result:
            raise ParseError("modelo repetido en la tabla: %s" % model)
        if len(prices) == 5:
            rates = _rates(prices)
        elif len(prices) == 10:
            rates = _rates(prices[:5])
            threshold = THRESHOLD_RE.search(chunk)
            if not threshold:
                raise ParseError("tramo sin umbral de tokens en %s" % model)
            rates["long"] = {
                "threshold": int(threshold.group(1).replace(",", "")),
                **_rates(prices[5:]),
            }
        else:
            raise ParseError("%s: %d precios encontrados, se esperaban 5 o 10" % (model, len(prices)))
        if any(not (0 < v < 1000) for k, v in rates.items() if k != "long"):
            raise ParseError("precio fuera de rango en %s" % model)
        result[model] = rates

    if len(result) < MIN_MODELS:
        raise ParseError("solo %d modelos (mínimo %d): el formato de la página cambió"
                         % (len(result), MIN_MODELS))
    return result
