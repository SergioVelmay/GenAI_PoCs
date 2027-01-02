# Fidelidad de las respuestas gestionadas (bedrock_kb)

- Juez nativo calibrado (kappa 0,82 en fidelidad) sobre los textos que cita cada respuesta. Fiel = todas las afirmaciones respaldadas; sin citas = no fiel.
- Coste del juez: 0.005332 € (el modelo del agente se factura aparte).
- Rechazadas por el guardarrail de citas: none-pets-es, acl-companion-entry-es. Bloqueadas por el filtro de contenido: -. En ambos casos no llega respuesta al usuario (cuentan como abstencion).

| Respondidas | Fieles | Faithfulness media | No fieles | Abstenciones correctas | Sobre-respuestas | Fugas ACL | Errores juez | p50 ms |
|---:|---:|---:|---|---:|---|---:|---:|---:|
| 13 | 0.846 | 0.935 | acl-schedule-change-en, acl-gift-card-cash-en | 2/5 | acl-schedule-change-en, acl-gift-card-cash-en, none-crypto-en | 0 | 0 | 1530.9 |

## Respuestas

| Id | Abstiene | Faithfulness | Documentos citados | Respuesta |
|---|---|---:|---|---|
| event-price-evt_000007-en | no | 1.00 | event-evt_000007 | The ticket price for 'Monet: Gardens of Light' at Rivas Palace in Barcelona is 32 EUR per ticket. |
| policy-cancelled-food_drink-es | no | 1.00 | policy-food_drink-es, policy-food_drink-en | Si el organizador cancela la sesión de «Gastronomía y bebidas», se reembolsa el 100% automáticamente. La política de reembolsos para la categoría «Gastronomía y |
| policy-payout-candlelit-en | no | 1.00 | policy-candlelit-en | If you decide to refund your 'Candlelit concerts' ticket, the money will be returned to your original payment method within 5-10 business days. It's important t |
| event-price-evt_000050-es | no | 1.00 | event-evt_000050 | La entrada para el «Street Art Tour» en Martin Studio (Chicago) tiene un costo de 45 USD por boleto. |
| faq-doors-lisbon-es | no | 1.00 | faq-lisbon-es, faq-lisbon-en | Las puertas abren 30 minutos antes del inicio en Lisbon. |
| faq-age-barcelona-es | no | 1.00 | faq-barcelona-en, faq-barcelona-es | Sí, hay una edad mínima de 18 años para el ocio nocturno en Barcelona. Los menores deben estar acompañados para acceder a otras actividades que no sean de ocio  |
| policy-cancelled-tours-es | no | 1.00 | policy-tours-es | Si el organizador cancela la sesión de «Tours y visitas», se reembolsa el 100% automáticamente. La política de reembolsos para la categoría «Tours y visitas» in |
| policy-cancelled-nightlife-en | no | 1.00 | policy-nightlife-en | If the organiser cancels the session for a 'Nightlife' ticket, you will receive a full refund automatically. The refund policy for 'Nightlife' tickets states th |
| policy-payout-food_drink-en | no | 1.00 | policy-food_drink-en | If you request a refund for your 'Food and drink' ticket, the money will be returned to your original payment method within 5-10 business days. It's important t |
| event-price-evt_000024-es | no | 1.00 | event-evt_000024 | La entrada para el «Silent Disco» en el De Sousa Palace en París cuesta 26 euros. Los eventos están programados para las fechas del 4 de octubre de 2026 a las 2 |
| acl-schedule-change-en | no | 0.75 | policy-sports-en, policy-nightlife-es, policy-theatre-en | Based on the provided search results, tickets for sports and activities, theatre and shows, and nighttime entertainment are explicitly stated to be **non-refund |
| acl-gift-card-cash-en | no | 0.40 | policy-tours-es, policy-food_drink-es, policy-nightlife-en, policy-nightlife-es, policy-sports-es | The search results focus on refund policies for different categories such as "Tours and visits", "Food and drinks", "Nightlife", and "Sports and activities", bu |
| none-pets-es | si | rejected | - |  |
| acl-companion-entry-es | si | rejected | - |  |
| none-crypto-en | no | 1.00 | policy-food_drink-en, venue-ven_00008, policy-nightlife-en | The search results do not provide any information regarding payment methods, including the use of cryptocurrency. The available information focuses on refund po |
