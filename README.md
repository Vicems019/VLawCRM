# VLawCRM, CRM jurídico

CRM para despachos de abogados: clientes, expedientes, documentos y plazos en un solo sitio, con
IA para leer notificaciones y resumir asuntos. Es una prueba técnica: **todos los datos son ficticios**.

- **Aplicación:** https://vlawcrm.vercel.app
- **Usuarios de prueba:** `demo` (administrador) y `demo.abogado` (abogado). La contraseña se envía por correo.
- **Para empezar de cero:** Ajustes → Restaurar la demostración.

## Qué hace

| Apartado | Qué resuelve |
| --- | --- |
| Clientes y expedientes | Alta, edición, búsqueda sin tildes, numeración automática, cronología y papelera |
| Documentos | PDF, Word, texto e imágenes; se busca por lo que dicen y avisa si un archivo está repetido |
| Plazos | Cómputo judicial y administrativo: agosto, Navidad, festivos, meses, día de gracia y su explicación |
| Lectura con IA | Clasifica, resume y propone los plazos de una notificación, con la frase exacta de la que salen |
| Resumen con IA | Pone al día un expediente antes de una llamada |
| Correo al cliente | Borrador en lenguaje sencillo que el abogado corrige; avisa de fechas que no están en el expediente |
| Importar datos | Excel o CSV con vista previa, detección de duplicados y confirmación en bloque |
| Equipo | Administrador y abogado; cada despacho ve solo lo suyo |

## Decisiones importantes

- **La IA propone y la persona decide.** La IA nunca calcula fechas: extrae «20 días hábiles» y su frase
  literal, el código comprueba que la frase está en el documento y calcula el vencimiento. No se guarda
  ningún plazo sin confirmación.
- **La IA gasta lo justo.** Usa Claude Sonnet 5.6, con menos esfuerzo para resumir y redactar que para leer
  plazos. El resumen y el correo parten de lo ya leído, no de los documentos enteros, y el
  resumen se conserva hasta que cambia algo del expediente. En Ajustes se ve el
  gasto de cada consulta.
- **Aislamiento entre despachos.** Todas las consultas pasan por `Modelo.objects.de(usuario)` y hay
  pruebas que intentan entrar desde otro despacho.
- **Nada se pierde por un clic.** Clientes, expedientes y documentos van a la papelera.
- **Pocas piezas.** Django con plantillas y un CSS propio, sin paso de compilación.

## Cómo está organizado

```
config/            configuración y rutas
crm/models.py      tablas y reglas de cada ficha
crm/views/         una vista por apartado: permisos, formulario y respuesta
crm/services/      lógica sin pantallas: ia, plazos, importacion, archivos, papelera, nif, demo
crm/templates/     pantallas
crm/tests/         pruebas
```

El nombre de la aplicación está en un solo sitio: `NOMBRE_APP`, en `config/settings.py`.

Para cambiar de cuenta de Claude basta con otra `ANTHROPIC_API_KEY`. Para cambiar de proveedor de IA,
se reescribe la función `_pedir` de `crm/services/ia.py`.

## Ponerlo en marcha

Necesitas Python 3.13 y PostgreSQL con una base de datos vacía.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # rellena SECRET_KEY, DATABASE_URL y DEMO_PASSWORD
python manage.py migrate
python manage.py cargar_demo    # despacho y usuarios de demostración
python manage.py runserver
```

Pruebas: `python manage.py test` (el usuario de PostgreSQL necesita permiso para crear bases de datos).
No usan la IA real ni necesitan clave.

## Publicarlo en Vercel y Supabase

1. En Supabase, crea un proyecto en Europa y un depósito de archivos **privado**.
2. En Vercel, importa el repositorio y define `SECRET_KEY`, `DATABASE_URL` (agrupador en modo _transaction_),
   `DEMO_PASSWORD`, las variables `S3_` y, para la IA, `ANTHROPIC_API_KEY`.
3. Publica. `preparar_publicacion` comprueba las variables, actualiza las tablas, las cierra a la API pública
   de Supabase y crea la demostración la primera vez. En las siguientes no toca los datos.

`vercel.json` llama cada día a `/salud/` para que Supabase no pause el proyecto gratuito por inactividad.

## Herramientas de IA utilizadas

- **Claude Code** (Claude Opus 5.6): análisis del encargo, diseño, código, pruebas y documentación, con
  las decisiones de alcance y tecnología tomadas por mí.
- **API de Claude** dentro de la aplicación: lectura de documentos y resumen de expedientes.

## Cómo se ha comprobado

Pruebas automáticas de cálculo de plazos, permisos entre despachos, archivos, importación y respuestas de
la IA (correctas, rechazadas, cortadas y con una clave no válida), y un recorrido por todas las pantallas en
tamaño de ordenador y de móvil.

## Límites y próximos pasos

- Los archivos tienen un máximo de 4 MB por envío, por el límite de Vercel.
- Los festivos autonómicos y locales se añaden a mano. El cómputo es una ayuda y no sustituye la revisión.
- Falta limitar los intentos de acceso y añadir verificación en dos pasos antes de usar datos reales.
- Cada abogado ve todos los asuntos de su despacho; faltan permisos por expediente.
- Mejoras: avisos de plazos por correo, preguntas sobre un expediente, facturación y conexión con LexNET.
