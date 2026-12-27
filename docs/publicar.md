# Publicar en Vercel y Supabase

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

## Cambiar de IA

Para usar otra cuenta de Claude basta con otra `ANTHROPIC_API_KEY`. Para otro proveedor se reescribe la función
`pedir` de `crm/services/ia.py`. El gasto de cada consulta queda en la columna `coste_usd` de la tabla `crm_usoia`.
