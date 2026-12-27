# Seguridad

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
