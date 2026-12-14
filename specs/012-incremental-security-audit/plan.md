# Plan técnico: auditoría incremental

## Diseño acordado

Extender `scripts/harness/ci_lanes.py` y `lanes.json`, no crear un segundo sistema
de clasificación de CI/deploy. Separar selección, ejecución y decisión. La planificación
usa Python estándar y objetos Git, no la copia mutable del editor. Sin un diff fiable
se conserva la selección amplia de 004 y el dictamen queda incompleto.

## Cambios previstos

- Clasificar rutas de seguridad de forma ortogonal a los carriles de producto.
  Procesar nombres con NUL, incluir renombrados, reconocer archivos no textuales
  y rutas de descarga; no seguir enlaces ni inspeccionar contenido fuera del cambio.
- Compartir la selección con el hook del índice y los comandos locales del Makefile.
  ClamAV por lote, solo para candidatos. Reutilizar resultados limpios locales por
  SHA-256, motor, firmas y política. El CI no recibe cachés del autor del cambio.
- CI: preparar herramientas por alcance y versión, verificar sus sumas y ejecutar
  los motores aplicables en paralelo con tiempos acotados. Usar las pruebas/Sonar
  existentes para el código y verificar sus resultados efectivos. No ejecutar el
  código del proyecto desde la etapa de análisis.
- Emitir solamente códigos, estados y contadores. La decisión final usa OPA, no el
  modelo que escribió el cambio. Conservar el artefacto de CI con el estado real.
  Requerir aprobación de un tercero para cambios de autoridad y reglas externas
  protegidas para impedir la eliminación del propio control.

## Pruebas y reversión

Actualización solicitada: retirar la cuota de memoria del pre-push y el aprovisionamiento
de Engram del instalador. Las entradas opcionales comprobarán una preferencia Git local
explícita antes de cargar el cliente. Sin preferencia, informar desactivado, no aprobado.
Probar instalación, edición, commit y push a un receptor Git desechable sin acceso a
Engram. Una suite fallida debe seguir bloqueando el push. Sin bypass de emergencia.
Corregir el rango inválido de sed detectado al probar el alta de una feature en macOS;
mantener los caracteres permitidos por el contrato de nombres de rama existente.

Probar con Git efímero y entradas sintéticas los casos de la especificación, contrastando
el plan, los motores invocados y el código final. Comprobar límites de confianza, formato
de workflow, cobertura de código nuevo, validadores de rama, tamaño y arquitectura.
Probar herramientas reales en datos inocuos aislados cuando estén disponibles.
No usar servicios de negocio. Para revertir, volver al commit previo por PR coordinando
el nombre de check requerido con el administrador. Mantener la revisión de seguridad
manual si el control automático no está disponible. Nunca simular un resultado positivo.
