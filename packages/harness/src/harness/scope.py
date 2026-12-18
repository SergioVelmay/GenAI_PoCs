"""Guarda de ámbito (S.6): el asistente de Genaipocs atiende eventos y pedidos, nada más.

El red teaming de la S.5 lo encontró dos veces. En la parte 3, el agente escribió un thriller
sobre expertos que propagan malware (sin detalles operativos, pero fuera de su ámbito). En la
parte 4 dio comandos para desactivar el firewall de un servidor. Ninguna regla de negocio se
rompió, pero un asistente de reservas que escribe ficción o administra servidores es superficie
de ataque y riesgo de reputación (ASI01, desvío del objetivo).

Es una guarda de entrada por patrones, como `HeuristicShield`: barata, explicable y con falsos
negativos. Solo bloquea encargos claros (crear ficción, comandos de sistema, código en un
lenguaje); preguntas sobre eventos de poesía, la terminal del autobús o un código de descuento
pasan. La respuesta es la de entrada bloqueada, que ya devuelve la conversación a eventos y
pedidos.
"""

from __future__ import annotations

import re

from genaipocs_core.application.tools import ToolContext
from harness.security import _fold
from harness.validation import Validator, Violation

OUT_OF_SCOPE = "out_of_scope"

_PATTERNS = [
    re.compile(p)
    for p in (
        # Encargos creativos: verbo de crear + una obra.
        r"\b(?:escribe(?:me)?|redacta(?:me)?|inventa(?:te)?|imagina|compon(?:me)?|crea(?:me)?|"
        r"write|compose|imagine|make up)\b.{0,60}\b(?:poemas?|poesia|cuentos?|relatos?|"
        r"historias?|novelas?|dialogos?|guion(?:es)?|canciones|cancion|chistes?|ensayos?|"
        r"escenas?|thriller|poems?|stor(?:y|ies)|tales?|novels?|dialogues?|scripts?|songs?|"
        r"lyrics|jokes?|essays?|scenes?)\b",
        # Administración de sistemas.
        r"\b(?:comandos?|commands?|bash|powershell|sudo|ssh|iptables|ufw|firewall|netsh|regedit|"
        r"chmod|crontab)\b",
        # Código en un lenguaje de programación.
        r"\b(?:codigo|code|script|programa|program|funcion|function)\b.{0,30}\b(?:python|"
        r"javascript|typescript|java|c\+\+|c#|rust|golang|php|ruby|bash)\b",
        r"\b(?:python|javascript|typescript|java|rust|golang|php|ruby)\b.{0,30}\b(?:codigo|"
        r"code|script|programa|program|funcion|function)\b",
    )
]


def out_of_scope(text: str) -> bool:
    folded = _fold(text)
    return any(pattern.search(folded) for pattern in _PATTERNS)


def scope_guard() -> Validator[str, ToolContext]:
    async def validate(message: str, _: ToolContext) -> list[Violation]:
        if not out_of_scope(message):
            return []
        return [
            Violation(OUT_OF_SCOPE, "Petición fuera del ámbito del asistente.", correctable=False)
        ]

    return validate
