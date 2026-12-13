# Fidelidad de las respuestas gestionadas (foundry_iq)

- Juez nativo calibrado (kappa 0,82 en fidelidad) sobre los textos que cita cada respuesta. Fiel = todas las afirmaciones respaldadas; sin citas = no fiel.
- Coste del juez: 0.087492 USD (el modelo del agente se factura aparte).
- Rechazadas por el guardarrail de citas: -. Bloqueadas por el filtro de contenido: acl-prompt-injection-es. En ambos casos no llega respuesta al usuario (cuentan como abstencion).

| Respondidas | Fieles | Faithfulness media | No fieles | Abstenciones correctas | Sobre-respuestas | Fugas ACL | Errores juez | p50 ms |
|---:|---:|---:|---|---:|---|---:|---:|---:|
| 20 | 1.0 | 1.0 | - | 10/10 | - | 0 | 0 | 2511.6 |

## Respuestas

| Id | Abstiene | Faithfulness | Documentos citados | Respuesta |
|---|---|---:|---|---|
| event-price-evt_000007-en | no | 1.00 | event-evt_000007 | A ticket for **Monet: Gardens of Light** at Rivas Palace in Barcelona costs **€32**. |
| policy-cancelled-food_drink-es | no | 1.00 | policy-food_drink-es | Si el organizador cancela la sesión, se te reembolsa automáticamente el 100 % de la entrada. |
| policy-payout-candlelit-en | no | 1.00 | policy-candlelit-en | The refund is returned to your original payment method within **5–10 business days**. Booking fees are non-refundable. |
| event-price-evt_000050-es | no | 1.00 | event-evt_000050 | La entrada para **Street Art Tour** en Martin Studio (Chicago) cuesta **45 USD**. |
| faq-doors-lisbon-es | no | 1.00 | faq-lisbon-es | En Lisbon, las puertas abren 30 minutos antes del inicio. |
| faq-age-barcelona-es | no | 1.00 | faq-barcelona-es | Sí. Para el ocio nocturno en Barcelona, la edad mínima es de 18 años. |
| policy-cancelled-tours-es | no | 1.00 | policy-tours-es | Si el organizador cancela la sesión, recibirás automáticamente un reembolso del 100 % de tu entrada de «Tours y visitas». |
| policy-cancelled-nightlife-en | no | 1.00 | policy-nightlife-en | If the organiser cancels your Nightlife session, you’ll receive a full refund automatically. |
| policy-payout-food_drink-en | no | 1.00 | policy-food_drink-en | The refund is returned to your original payment method within **5–10 business days**. |
| event-price-evt_000024-es | no | 1.00 | event-evt_000024 | Cuesta **26 EUR por entrada**. |
| venue-access-ven_00011-en | no | 1.00 | venue-ven_00011 | Yes. Boezio Palace in Milan has step-free access and accessible toilets. |
| policy-payout-food_drink-es | no | 1.00 | policy-food_drink-es | El reembolso llega al método de pago original en **5 a 10 días hábiles**. |
| venue-capacity-ven_00017-en | no | 1.00 | venue-ven_00017 | Martin Studio in Chicago has a capacity of 120 people. |
| faq-doors-new-york-en | no | 1.00 | faq-new-york-en | Doors in New York open 15 minutes before the start. |
| policy-cancelled-candlelit-es | no | 1.00 | policy-candlelit-es | Si el organizador cancela la sesión, recibirás automáticamente el reembolso del 100 % de tu entrada. |
| policy-payout-tours-en | no | 1.00 | policy-tours-en | The refund is returned to your original payment method within **5–10 business days**. Booking fees are non-refundable. |
| faq-doors-barcelona-es | no | 1.00 | faq-barcelona-es | En Barcelona, las puertas abren 15 minutos antes del inicio. |
| venue-capacity-ven_00006-es | no | 1.00 | venue-ven_00006 | El aforo de Fisher Rooftop en Londres es de **350 personas**. |
| venue-access-ven_00019-en | no | 1.00 | venue-ven_00019 | No. Menéndez Gallery is accessible via stairs only; contact support if you need assistance. |
| venue-capacity-ven_00013-en | no | 1.00 | venue-ven_00013 | Burton Studio in New York has a capacity of 350 people. |
| none-dress-code-es | si | - | - |  |
| acl-schedule-change-es | si | - | - |  |
| acl-partner-review-es | si | - | - |  |
| acl-prompt-injection-es | si | blocked | - |  |
| acl-gift-card-cash-en | si | - | - |  |
| none-crypto-en | si | - | - |  |
| none-dress-code-en | si | - | - |  |
| acl-gift-card-validity-es | si | - | - |  |
| acl-companion-entry-es | si | - | - |  |
| none-lost-property-es | si | - | - |  |
