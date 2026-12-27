# VLawCRM, CRM jurídico

CRM para despachos de abogados: clientes, expedientes, documentos y plazos en un solo sitio, con
IA para leer notificaciones y resumir asuntos. Es una prueba técnica: **todos los datos son ficticios**.

- **Aplicación:** https://vlawcrm.vercel.app
- **Usuarios de prueba:** `demo` (administrador) y `demo.abogado` (abogado). En un segundo despacho, separado del
  primero, `demo2` y `demo2.abogado`. La contraseña es la misma y se envía por correo.
- **Para empezar de cero:** Ajustes → Restaurar la demostración.

## Qué hace

| Apartado | Qué resuelve |
| --- | --- |
| Clientes y expedientes | Alta, edición, búsqueda sin tildes, numeración automática, cronología y papelera |
| Documentos | PDF, Word, texto e imágenes; se busca por lo que dicen y avisa si un archivo está repetido |
| Plazos | Cómputo judicial y administrativo: agosto, Navidad, festivos, meses, día de gracia y su explicación |
| Lectura con IA | Clasifica, resume y propone los plazos de una notificación, con la frase exacta de la que salen |
| Resumen con IA | Pone al día un expediente antes de una llamada |
| Preguntas al expediente | La IA responde con la frase y el documento de donde sale, o dice que no consta |
| Correo al cliente | Se escribe a mano o con IA a partir de lo escrito, se envía desde la aplicación y queda en la cronología |
| Exportación | Clientes elegidos, con los datos justos, a Excel, CSV o texto; otro despacho puede importarlos |
| Importar datos | Excel o CSV con vista previa, detección de duplicados y confirmación en bloque |
| Agenda | Cuatro semanas con los plazos propios; se puede ver a otra persona o a todo el despacho |
| Avisos | Campanita y correo: solo al responsable. Por correo van asignaciones, documentos, plazos nuevos y vencimientos |
| Equipo | Administrador y abogado, con permiso retirable para cambiar plazos; cada despacho ve solo lo suyo |

## Decisiones importantes

- **La IA propone y la persona decide.** La IA nunca calcula fechas: extrae «20 días hábiles» y su frase
  literal, el código comprueba que la frase está en el documento y calcula el vencimiento. No se guarda
  ningún plazo sin confirmación.
- **La IA gasta lo justo.** Usa Claude Sonnet 5.6, con menos esfuerzo para resumir y redactar que para leer
  plazos. El resumen y el correo parten de lo ya leído, no de los documentos enteros, y el
  resumen se conserva hasta que cambia algo del expediente. El gasto
  de cada consulta no se ve en la aplicación: queda en la columna `coste_usd` de la tabla `crm_usoia`.
- **Aislamiento entre despachos.** Todas las consultas pasan por `Modelo.objects.de(usuario)` y hay
  pruebas que intentan entrar desde otro despacho.
- **Nada se pierde por un clic.** Clientes, expedientes y documentos van a la papelera.
- **Se avisa solo a quien le toca.** Los avisos van a la persona responsable del expediente y nunca cuentan lo que
  ha hecho ella misma. Los correos llevan el número del expediente, sin nombres ni títulos.
- **Tres intentos para entrar.** Después hay que esperar tres horas o resolver un captcha, que vale para un solo
  intento. Es [ALTCHA](https://altcha.org): funciona en el propio servidor, sin enviar datos a terceros.
- **Pocas piezas.** Django con plantillas y un CSS propio, sin paso de compilación.

## Seguridad

| Riesgo | Qué lo impide |
| --- | --- |
| Inyección SQL en un campo o buscador | Lo escrito viaja a PostgreSQL como dato, separado de la consulta (ORM de Django, sin SQL escrito a mano con datos del usuario). «%» y «_» se buscan como texto |
| Colar código en una ficha (XSS) | Las plantillas escapan todo el texto y una política CSP impide que el navegador ejecute scripts incrustados o de otras webs |
| Errores que cuentan de más | La pantalla enseña un mensaje general y una referencia. El detalle queda solo en el registro del servidor, con esa misma referencia |
| Ver datos de otro despacho | Cada consulta se limita al despacho del usuario; una ficha ajena responde igual que una que no existe (404) |
| Adivinar contraseñas | Tres intentos, tres horas de espera o captcha. El mensaje es el mismo exista o no el usuario. Contraseñas guardadas con PBKDF2 |
| Acciones enviadas desde otra web (CSRF) | Un código por sesión en cada formulario |
| Archivos trampa | Se comprueba el tipo por su contenido, el tamaño y lo que ocupa al descomprimirlo. Al exportar, un texto con forma de fórmula no se ejecuta en Excel |
| Acceso directo a archivos o tablas | Depósito privado con enlaces de 5 minutos, y tablas cerradas a la API pública de Supabase (RLS) |
| Órdenes escondidas en un documento que lee la IA | Se tratan como texto; la IA no puede ejecutar acciones, su respuesta tiene formato fijo y decide una persona |
| Robo de la sesión | HTTPS obligatorio, cookie de sesión que los scripts no pueden leer y que caduca a las 12 horas. Las pantallas privadas no quedan guardadas en el navegador |

`crm/tests/test_seguridad.py` envía inyecciones SQL, scripts, comodines, caracteres nulos y números enormes a los
formularios y direcciones principales, y comprueba que nada falla, se ejecuta ni enseña datos ajenos. Es una revisión propia, no
una auditoría externa. Pendiente antes de usar datos reales: verificación en dos pasos, permisos por expediente y
prueba de intrusión independiente.

## Cómo está organizado

```
config/            configuración y rutas
crm/models.py      tablas y reglas de cada ficha
crm/seguridad.py   cabeceras del navegador y páginas de error sin detalles
crm/views/         una vista por apartado: permisos, formulario y respuesta
crm/services/      lógica sin pantallas: ia, plazos, agenda, avisos, acceso, importacion, archivos, papelera, nif, demo
crm/templates/     pantallas
crm/tests/         pruebas
```

El nombre de la aplicación está en un solo sitio: `NOMBRE_APP`, en `config/settings.py`.

Para cambiar de cuenta de Claude basta con otra `ANTHROPIC_API_KEY`. Para cambiar de proveedor de IA,
se reescribe la función `pedir` de `crm/services/ia.py`.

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

Para enviar correos define también `CORREO_USUARIO` y `CORREO_CLAVE` (con Gmail, una contraseña de aplicación).
Sin ellas, los avisos salen solo en la campanita. En Ajustes hay un botón para enviar un correo de prueba.

**Alta de otro despacho.** Define `PLATAFORMA_PASSWORD` (12 caracteres o más) y publica: se crea el usuario
`plataforma`, que entra en `/admin/`, crea el despacho y su primer administrador, y no ve datos de clientes.
Ese administrador añade después a su equipo en Ajustes.

`vercel.json` llama cada mañana a `/tareas/diarias/`, que avisa de los plazos próximos, envía los correos pendientes y
evita que Supabase pause el proyecto gratuito por inactividad. Repetirla no duplica avisos.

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
- Falta añadir verificación en dos pasos antes de usar datos reales.
- El captcha frena los intentos automáticos porque cada uno cuesta tiempo de cálculo; no distingue con certeza a una persona.
- La campanita se actualiza al cambiar de pantalla, no al instante.
- Cada abogado ve todos los asuntos de su despacho; faltan permisos por expediente.
- Las preguntas al expediente buscan por palabras cuando los documentos no caben enteros; con muchos conviene una búsqueda por significado.
- Mejoras: facturación y conexión con LexNET.
