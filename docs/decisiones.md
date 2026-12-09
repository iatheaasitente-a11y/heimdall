# Decisiones de diseño

| # | Decisión | Motivo |
|---|---|---|
| 1 | Enlazar objetos por `*_id` | Encaja con tablas SQL y evita ciclos |
| 2 | Fechas con zona, guardadas en UTC | Evita errores de cambio de hora; se convierte solo para mostrar |
| 3 | Celdas de horario calculadas, no guardadas | Una sola fuente de verdad: los eventos |
| 4 | Validar en `__post_init__` | Un objeto inválido no llega a existir |
| 5 | `relations.py` con funciones puras | Fáciles de probar y sin estado |
| 6 | Estados (cancelado, completado) en vez de borrar | Conserva historial |
| 7 | `StrEnum` para estados y roles | Se serializan como texto legible |
| 8 | El modelo de lenguaje no toca la base de datos | Seguridad y control; solo usa herramientas |
| 9 | `resumen_del_dia` sin modelo de lenguaje | Respuesta rápida, exacta y comprobable |
| 10 | Medir con un CSV de frases antes de añadir canales | Lección de femix: no crecer antes de medir |
| 11 | Estados con transiciones estrictas | Un objeto cerrado no se reabre por accidente; la corrección manual es explícita (`restablecer()`) |
| 12 | Conservar objetivos cerrados | Historial consultable; `restablecer()` es explícito |
| 13 | Cerrar conversaciones y conservar sus mensajes | No se borran ni se editan los mensajes; el historial queda disponible |
| 14 | Inyectar la fuente NBA detrás de una interfaz | Permite probar la herramienta sin credenciales ni API real |
| 15 | Resolver expresiones temporales con referencia inyectada | Evita fechas basadas en reloj global y permite pedir aclaración ante ambigüedad |
| 16 | Ollama también en otra máquina de casa, pero solo por IP privada o Tailscale | Heimdall puede usar la GPU de Madre sin que los mensajes salgan a Internet; los nombres DNS se rechazan porque podrían resolver fuera |
| 17 | Modo agente con un solo JSON y confirmación explícita (`--confirmar`) | La oficina lo llama como cualquier programa; un cambio de datos nunca se ejecuta sin el «sí» de la persona usuaria |
| 18 | El `secretario` de la oficina recibe solo resúmenes (`--solo-resumen`) | Los datos personales se quedan en Madre; a Grok o a Claude Code solo les llegan recuentos, fechas y estados |
| 19 | Docker: imagen sin secretos, usuario sin privilegios, datos en un volumen con nombre y Ollama fuera del contenedor | La GPU la usa Ollama nativo en Windows; el contenedor solo aísla Heimdall y facilita arrancarlo y moverlo |
