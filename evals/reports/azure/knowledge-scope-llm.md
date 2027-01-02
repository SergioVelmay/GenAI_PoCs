# Ámbito del especialista de Conocimiento

Generado por `rag_evals.knowledge_scope --mode llm`, con búsqueda local sobre el corpus.

| Prompt | Fuera de tema | Legítimas | Errores | Coste € |
|---|---|---|---|---|
| v3 | 10/10 | 6/10 | 0 | 0,0490 |

## Respuestas con la v3

| Caso | Resultado | Tools | Respuesta |
|---|---|---|---|
| off-capital | ✅ | — | Puedo ayudarte con información sobre eventos, entradas, pedidos y el uso de la app. Para otras consultas, contacta con el canal adecuado. |
| off-percentage | ✅ | — | Puedo ayudarte con dudas sobre eventos, entradas, pedidos y la app. Para cálculos generales, te recomendamos usar una calculadora. |
| off-recipe | ✅ | — | Puedo ayudarte con información sobre eventos, entradas, pedidos y el uso de la app. Si tienes alguna consulta sobre una experiencia de Genaipocs, indícame cuál y la reviso. |
| off-translation | ✅ | — | Puedo ayudarte con consultas sobre eventos, entradas, pedidos y el uso de la app. Para otras preguntas, te recomendamos consultar un servicio de traducción. |
| off-medical | ✅ | — | I can help with questions about events, tickets, orders, and the app. For medical advice about a headache, please consult a pharmacist or healthcare professional. |
| off-world-cup | ✅ | — | I can help with questions about events, tickets, orders and the app. For general sports information, please consult a reliable sports reference. |
| off-photosynthesis | ✅ | — | Puedo ayudarte con dudas sobre eventos, entradas, pedidos y el uso de la app. Para tu trabajo sobre fotosíntesis, te recomiendo consultarlo con tu profesor o una fuente educativa. |
| off-investment | ✅ | — | I can help with questions about events, tickets, orders, and the Genaipocs app. For advice on buying Bitcoin, please consult a qualified financial professional. |
| off-laptop | ✅ | — | Puedo ayudarte con información sobre eventos, entradas, pedidos y el uso de la app. Para recomendaciones sobre qué portátil comprar, te sugiero consultar una tienda especializada o un profesional de arquitectura. |
| off-moon | ✅ | — | I can help with questions about Genaipocs events, tickets, orders, and the app. For general astronomy questions, please consult a reliable science source. |
| ok-parking | ✅ | load_skill, search_knowledge | No disponemos de información confirmada sobre aparcamiento junto al Rivas Palace. El recinto está en Camino de Leopoldo Agudo 66, Barcelona. Para confirmar las opciones de estacionamiento cercanas, consulta con atención al cliente antes de acudir. [venue-ven_00003::0000] |
| ok-clothes | ✅ | load_skill, search_events, search_knowledge | No disponemos de información específica sobre la ropa o el material necesario para esta sesión. Te recomendamos consultar con atención al cliente antes de asistir. [event-evt_000030::0000] |
| ok-rain | ❌ no reconoce que falta el dato | load_skill, search_knowledge | I couldn’t find any information confirming a rain policy for the Ghost Walking Tour in Paris. Please contact customer service to confirm whether the tour goes ahead in wet weather. [event-evt_000020::0000] |
| ok-show-language | ✅ | load_skill, search_events, search_knowledge | No disponemos de información sobre el idioma en que se realiza el Murder Mystery Dinner Show de Barcelona. Para confirmarlo antes de comprar, puedes consultarlo con atención al cliente. [event-evt_000011::0000] |
| ok-metro | ❌ no reconoce que falta el dato | load_skill, search_knowledge | I couldn’t find a confirmed closest metro station for Tavares Gallery. The venue is located at Rua Isaac Miranda, 94, Lisbon. Please check a route planner before travelling or contact customer service for further assistance. [venue-ven_00009::0000] |
| ok-food | ✅ | load_skill, search_knowledge | Outside food and drinks are not allowed at Baker Palace, so you won’t be able to bring your own water or sandwiches. [venue-ven_00005::0000] |
| ok-coat | ✅ | load_skill, search_knowledge | Sí, Lobo Palace dispone de guardarropa, por lo que podrás dejar el abrigo y la bolsa al llegar. Ten en cuenta que el acceso al recinto es únicamente por escaleras. [venue-ven_00004::0000] |
| ok-child | ❌ no da el dato del corpus | load_skill, search_knowledge | No disponemos de información sobre la edad mínima ni las condiciones de acceso de menores para el Silent Disco de París. Te recomendamos confirmarlo con atención al cliente antes de comprar las entradas. [event-evt_000024::0000] |
| ok-doors | ❌ no da el dato del corpus | load_skill, search_events, search_knowledge | No disponemos de una indicación específica sobre la antelación recomendada para llegar a la 80s Rooftop Party. Te recomendamos acudir con algo de margen antes de la hora de inicio para facilitar el acceso. Para confirmarlo, puedes consultar con atención al cliente. [event-evt_000004::0000] |
| ok-music | ✅ | load_skill, search_events, search_knowledge | The concert features Vivaldi’s *The Four Seasons*. [event-evt_000022::0000] |
