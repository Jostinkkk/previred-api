# Seguridad

Este proyecto guarda claves de Previred (cifradas) y maneja datos previsionales de terceros. Si encuentras una falla, avísanos en privado antes de publicarla.

## Cómo reportar

Usa **[Report a vulnerability](../../security/advisories/new)** en la pestaña *Security* del repositorio. El reporte solo lo ven los mantenedores.

**No abras un issue público** con detalles de la falla, y no incluyas claves, RUT ni datos reales en el reporte.

Cuenta qué encontraste, cómo reproducirlo y qué podría hacer alguien con eso. Respondemos apenas podamos, normalmente en menos de una semana. Cuando haya un arreglo publicado, te damos crédito si quieres.

## Qué cubre

- El código de este repositorio: API, worker, robot y archivos de despliegue.
- No cubre instalaciones de terceros (cada quien responde por su servidor), ni el portal de Previred: sus fallas se reportan a Previred.

## Si instalas tu propia copia

- Genera tu propia `MASTER_KEY` y guárdala en un gestor de claves. Sin ella, nadie (ni tú) puede leer las claves guardadas; con ella, cualquiera que tenga la base puede.
- Nunca subas `.env` ni la carpeta `data/` a un repositorio.
- Publica la API solo detrás de HTTPS (el `docker-compose.yml` trae Caddy para eso) y no expongas el puerto 8000 directo a internet.
- Mantén Docker y las dependencias al día. El repositorio tiene Dependabot para avisar de versiones nuevas.
- Revisa `RETENCION_DIAS`: los PDF traen datos de trabajadores y no deberían quedarse para siempre.
