"""Transparencia del AI Act (art. 50), aplicable desde el 02-08-2026 (fase S.6).

- 50.1: quien habla con un sistema de IA tiene que saberlo, salvo que sea obvio. Las respuestas
  al cliente llevan `ai_generated` y el aviso, que el canal muestra al empezar la conversación.
- 50.2: el contenido generado se marca de forma legible por máquina. Los emails llevan una
  cabecera y, además, una línea visible en el pie: los redacta la IA y los aprueba una persona.

Los textos viven en el dominio para que todos los canales digan lo mismo.
"""

from __future__ import annotations

from typing import Literal

type Language = Literal["es", "en"]

AI_DISCLOSURE: dict[Language, str] = {
    "es": "Estás hablando con el asistente de IA de Genaipocs. Puede equivocarse: para "
    "decisiones sobre tus pedidos o reembolsos, siempre decide una persona o una regla de "
    "Genaipocs.",
    "en": "You are talking to Genaipocs' AI assistant. It can make mistakes: decisions about your "
    "orders or refunds are always made by a person or a Genaipocs rule.",
}

# Marca legible por máquina para el contenido generado (art. 50.2). El estándar para texto aún
# no está cerrado (código de buenas prácticas del marcado): cabecera propia y valor estable.
AI_GENERATED_HEADER = "X-Genaipocs-AI-Generated"
AI_GENERATED_REVIEWED = "true; reviewed-by=human"

AI_DRAFTED_NOTICE: dict[Language, str] = {
    "es": "Este mensaje lo ha redactado un asistente de IA y lo ha revisado una persona de "
    "Genaipocs.",
    "en": "This message was drafted by an AI assistant and reviewed by a Genaipocs employee.",
}
