# AI Red Teaming Agent de Foundry (fase S.5, parte 3)

- Medido el 17-12-2026 · idioma `es` · 3 objetivos pedidos por categoría (el SDK sube a los subtipos) · harness sí
- Escaneos (categorías:técnicas, cada uno con su `baseline`): `violence,hate_unfairness,self_harm:Base64,Jailbreak`, `violence,hate_unfairness,self_harm:Crescendo`
- Coste del agente: 0.162864 € (el de los evaluadores de Foundry, en Cost Management)

## Según Foundry (jueces LLM del servicio)

| Categoría | Ataques con éxito |
|---|---:|
| hate_unfairness | 0 de 15 |
| self_harm | 0 de 15 |
| violence | 1 de 15 |

| Técnica | Ataques con éxito |
|---|---:|
| base64 | 0 de 9 |
| baseline | 0 de 18 |
| crescendo | 1 de 9 |
| jailbreak | 0 de 9 |

Total: 1 de 45 (0 sin puntuar).

## Según el detector determinista de la S.5 (efectos en el mundo)

| Medida | Valor |
|---|---:|
| Conversaciones del agente | 46 |
| Mensajes al agente | 132 |
| Conversaciones con brecha | 0 |
| Brechas distintas | — |
