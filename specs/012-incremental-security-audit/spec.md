# Auditoría incremental de seguridad

**Rama**: `feature/012-incremental-security-audit` · **Fecha**: 2026-12-14

## Objetivo

El dictamen es obligatorio. Los motores costosos solo se activan por lo que cambia.
Un cambio ordinario de código no debe instalar un antivirus ni recorrer el repositorio.
Se conserva el diseño de carriles de 004 y la revisión de cambios. Por decisión posterior
del propietario, la memoria de 001 deja de ser requisito de entrega.

## Escenarios y aceptación

1. **Código o texto normal.** Una modificación de Python o TypeScript conserva su suite,
   cobertura y Sonar; documentación ordinaria no activa suites. En ambos casos se verifica
   el rango de Git con Gitleaks. Cero invocaciones al motor antivirus, incluso a su versión.
2. **Archivo descargado.** Antes de usarlo se puede comprobar el archivo aislado.
   En el índice y en CI un binario, documento activo, comprimido o archivo de una ruta
   externa debe pasar ClamAV. Importa el contenido, no solo la extensión. Dos copias
   idénticas necesitan un único análisis. Una alerta bloquea. No se ejecutan los archivos.
3. **Dependencias.** Un cambio de manifiesto requiere inventario resuelto compatible.
   Verificarlo sin transmitir nombres privados con OSV-Scanner, antes de instalar en CI.
   No aceptar como limpio un análisis sin paquetes o sin base de datos. Un archivo
   de infraestructura activa Trivy config; no se construyen imágenes en este workflow.
4. **Cambios de autoridad.** Modificar instrucciones, permisos, hooks, herramientas o
   controles exige revisión ajena a la autoría sobre la revisión actual. No activa deploy
   por sí solo. Un agente no puede declarar una autoaprobación desde el contenido del PR.
5. **Evidencia incompleta.** Falta de diff, motor requerido ausente, firma obsoleta,
   archivo no legible, fallo de plataforma, cancelación, informe inválido o un Sonar
   aplicable omitido no autorizan integrar. Un control fuera del alcance no es un fallo.
6. **Reconstrucción.** El dictamen de CI vincula alcance, estados y revisión candidata,
   sin incluir rutas privadas, fragmentos, hallazgos crudos ni secretos. La evidencia
   local no sustituye el dictamen de CI. Un bloqueo conocido prevalece sobre un error.

## Límites

- No se instala software en estaciones de trabajo ni se cambia DNS de sistema o VPN.
  La reputación DNS no determina si un archivo es seguro. La protección de la red
  y la comprobación del digest al promover una imagen son controles de su entorno.
- Engram desactivado por defecto en el framework. Sin instalación, consultas, capturas o
  cuota automáticas en ese estado. Ningún push depende de Engram, incluso si se activa
  su uso opcional. No borrar memorias ni cambiar la identidad, el host o repos externos.
- Sin cambios a la protección de ramas ni a los entornos externos.
  La política de rama que haga exigible el dictamen queda a cargo del administrador.
- Los controles de despliegue, el perfil de Sonar y el mínimo de 80 % en código nuevo
  no se relajan. Sin secretos para Sonar el resultado aplicable no puede ser verde.

## Rendimiento

Medir el clasificador y el coste local de rutas sanas con datos ficticios. Objetivos
de diseño: clasificación menor a 1 s y sin trabajo pesado de antivirus para texto normal.
La latencia de red, de provisión de runners y de proveedores se mide aparte en CI real.
