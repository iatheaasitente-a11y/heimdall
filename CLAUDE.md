# Heimdall — agentes de Claude Code

Heimdall es el secretario de la oficina (agenda, recordatorios, hábitos y objetivos). Los datos personales se quedan en local.

## Agentes (`.claude/agents/`)
Úsalos en una sesión de Claude Code (web o terminal) diciendo, por ejemplo, «usa el agente auditor».

- `auditor` — audita el repo o una PR (reglas, tests, seguridad, dependencias, CI).
- `revisor_codigo` — revisa un diff y da veredicto, sin cambiar código.
- `tester` — escribe y ejecuta tests.
- `seguridad` — busca secretos, datos personales y patrones peligrosos.
- `programador` — implementa lo pedido, con tests y PR en borrador.
- `arquitecto` — piensa el diseño antes de programar; no cambia ficheros.
- `depurador` — busca la causa raíz de un fallo; no cambia ficheros.
- `refactorizador` — limpia código sin cambiar lo que hace.
- `dependencias` — revisa librerías y propone, no actualiza.
- `documentador` — escribe documentación en español sencillo (borrador).
- `profesor_python` — explica una PR en español sencillo a una estudiante de Python.

## Reglas
- Trabaja en una rama y abre una PR en borrador. Solo Thea fusiona. Nunca hagas push forzado ni borres ramas.
- Nada de contraseñas, tokens, IPs completas ni datos personales en el repo. Si encuentras alguno, apunta solo la ruta.
- Nada destructivo ni de pago sin que Thea lo pida.
- Los tests tienen que pasar (`pytest -q`).

Las ejecuciones automáticas las lanza la colmena en win1 (tarea programada). Las rutinas `[[programadas]]` están con `activa = false` hasta que Thea las encienda.
