# VLawCRM, CRM jurídico

Cuando un cliente llama, el abogado encuentra en segundos su documentación y sabe en qué punto está su asunto.
Prueba técnica para Derecho Virtual: **todos los datos son ficticios**.

- **Aplicación:** https://vlawcrm.vercel.app
- **Usuarios:** `demo` (administrador) y `demo.abogado` (abogado). Para ver otro despacho, separado del primero: `demo2`
  y `demo2.abogado`. La contraseña es la misma y va en el correo de entrega.
- **Volver a los datos iniciales:** Ajustes → Restaurar la demostración.

## Qué he construido

**Lo que pedía el encargo:** acceso con usuario y contraseña; clientes con alta, edición y búsqueda; expedientes
vinculados a cada cliente; y archivos que se guardan en su cliente o expediente y se encuentran por lo que dicen.

**Lo que he añadido, y por qué:**

| Función | Por qué |
| --- | --- |
| Agenda y cálculo de plazos | Perder un plazo es el error más grave de un despacho. Cuenta festivos, agosto y Navidad, y explica el resultado |
| Lectura de documentos con IA | Saca el plazo de una notificación con su frase literal. El programa calcula la fecha y el abogado decide si va a la agenda |
| Resumen y preguntas al expediente | Para responder a un cliente sin releerlo todo. Cita de dónde sale cada respuesta o dice que no consta |
| Correo al cliente | Se escribe a mano o con IA, se revisa, se envía desde la aplicación y queda en la cronología |
| Importar y exportar | Los despachos vienen de hojas de cálculo: clientes y expedientes se importan con vista previa y aviso de duplicados, y se exportan eligiendo qué datos |
| Avisos por campanita y correo | Solo a la persona responsable: cuando le asignan un expediente, otra persona cambia algo en él o se acerca un plazo |
| Varios despachos y permisos | Cada despacho ve solo lo suyo. El administrador decide quién puede cambiar plazos |

**Idiomas:** español e inglés. Cada persona elige el suyo en Ajustes, y también cambia el de sus correos de aviso. Para añadir
otro basta con ponerlo en `LANGUAGES` y traducir su archivo en `crm/locale/`.

## Cómo está organizado

Python 3.13, Django y PostgreSQL. La web está en Vercel, y la base de datos y los archivos, en Supabase.

```
config/            configuración y rutas
crm/models.py      tablas y relaciones
crm/views/         qué pasa al abrir o guardar cada pantalla
crm/services/      lógica: plazos, IA, avisos, importación, archivos
crm/templates/     pantallas
crm/locale/        traducciones de los textos
crm/tests/         pruebas automáticas
```

Dos reglas recorren el código: **la IA propone y la persona decide**, y **cada consulta se limita al despacho del usuario**.

Para ejecutarlo hace falta una base de datos PostgreSQL vacía:

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # rellena SECRET_KEY, DATABASE_URL y DEMO_PASSWORD
python manage.py migrate && python manage.py cargar_demo
python manage.py runserver      # las pruebas: python manage.py test
```

Más detalle: [cómo se publica](docs/publicar.md).

**Publicación:** en cada subida a `main`, GitHub Actions pasa las pruebas con una base de datos temporal y sin claves reales
(`.github/workflows/pruebas.yml`), y Vercel construye la nueva versión.

## Seguridad

- Lo que se escribe en un campo o buscador nunca se ejecuta: ni como SQL ni como código en la página.
- Los errores enseñan una referencia. El detalle técnico queda solo en el registro del servidor.
- Tres intentos para entrar. Después, tres horas de espera o un captcha.
- Los archivos son privados, y se comprueban su tipo y su tamaño real.
- Las claves van en variables de entorno, nunca en el repositorio.

Cada riesgo y su defensa, en [docs/seguridad.md](docs/seguridad.md).

## Herramientas de IA y para qué

- **Claude Code** (Claude Opus 5.6), para desarrollar. Yo definí qué debía resolver, elegí entre las propuestas, pedí los
  cambios y probé la aplicación publicada. Claude Code propuso soluciones, entre ellas Django, y escribió el código, las
  pruebas y la documentación.
- **API de Claude** (Sonnet 5.6), dentro de la aplicación: leer documentos, resumir expedientes, responder preguntas y
  redactar correos. Para gastar poco, envía solo lo necesario y guarda los resúmenes y las respuestas.

**Cómo se ha comprobado:** 138 pruebas automáticas (plazos, permisos entre despachos, importación, fallos de la IA e
intentos de ataque), más el uso de la aplicación publicada en ordenador y móvil.

## Qué mejoraría con más tiempo

- Verificación en dos pasos, permisos por expediente y una auditoría externa, antes de usar datos reales.
- Festivos autonómicos y locales automáticos: hoy se añaden a mano.
- Archivos de más de 4 MB, que es el límite actual por envío.
- Buscar por significado en expedientes muy grandes: hoy las preguntas a la IA buscan por palabras.
- Facturación y conexión con LexNET.
