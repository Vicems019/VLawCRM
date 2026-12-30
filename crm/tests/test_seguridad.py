"""Intentos de ataque: ningún campo debe ejecutar nada, sacar datos de más ni romper la aplicación."""

import io
import re
import zipfile
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings
from django.urls import reverse

from crm.models import Cliente, Documento, Plazo
from crm.services import texto
from crm.services.archivos import crear_documento

from .base import CasoCRM

ATAQUES = [
    "' OR '1'='1", "'; DROP TABLE crm_cliente; --", "x' UNION SELECT username, password FROM crm_usuario --",
    "1; SELECT pg_sleep(5)", "%", "_", "\\", "\x00", "a\x00b", "<script>alert(1)</script>", "{{ settings.SECRET_KEY }}",
    "{% debug %}", "../../etc/passwd", "a\r\nBcc: otro@example.com", "9" * 30, "²", "-1", "NaN",
    "x" * 20_000,
]
DELATORES = ("Traceback", "psycopg", "SELECT ", "/crm/views")


class Ataques(CasoCRM):
    def setUp(self):
        super().setUp()
        self.client = Client(raise_request_exception=False)
        self.client.force_login(self.admin)
        self.documento, _ = crear_documento(
            archivo=SimpleUploadedFile("carta.txt", b"Contenido"), cliente=self.cliente,
            expediente=self.expediente, usuario=self.admin,
        )
        self.plazo = Plazo.objects.create(expediente=self.expediente, titulo="Contestar", vence="2026-12-30")
        Cliente.objects.create(despacho=self.ajeno, nombre="Clienta", apellidos="Ajena")

    def comprobar(self, respuesta, donde):
        with self.subTest(donde=donde[:120]):
            self.assertLess(respuesta.status_code, 500)
            if "html" in respuesta.get("Content-Type", ""):
                texto = respuesta.content.decode()
                self.assertNotIn("<script>alert", texto)
                self.assertNotIn("Clienta Ajena", texto)
                for delator in DELATORES:
                    self.assertNotIn(delator, texto.replace("UNION SELECT", "").replace("1; SELECT", ""))

    def test_direcciones(self):
        rutas = [reverse(n) for n in (
            "panel", "buscar", "clientes", "clientes_exportar", "expedientes", "documentos", "documento_subir",
            "plazos", "avisos", "expediente_nuevo", "ajustes",
        )] + [
            self.expediente.get_absolute_url(), self.documento.get_absolute_url(),
            reverse("documento_abrir", args=[self.documento.pk]),
        ]
        for ruta in rutas:
            for ataque in ATAQUES:
                datos = dict.fromkeys(
                    ("q", "estado", "categoria", "pagina", "filas", "de", "dia", "desde", "destino", "doc", "pregunta",
                     "ver", "notificado", "urgente", "cliente", "expediente", "cantidad", "unidad", "via", "responsable",
                     "jurisdiccion"), ataque[:3000])
                self.comprobar(self.client.get(ruta, datos), f"{ruta} {ataque!r}")

    def test_formularios(self):
        e, d, p = self.expediente.pk, self.documento.pk, self.plazo.pk
        rutas = {
            "cliente_nuevo": [], "cliente_editar": [self.cliente.pk], "expediente_nuevo": [], "expediente_editar": [e],
            "expediente": [e], "expediente_estado": [e], "expediente_correo": [e], "expediente_preguntar": [e],
            "documento": [d], "documento_subir": [], "documento_plazo": [d, 0], "plazo_crear": [], "plazo_editar": [p],
            "plazo_cambiar": [p], "ajustes": [], "festivos": [], "usuarios": [], "clientes_exportar": [], "clientes_importar": [],
            "expedientes_exportar": [], "expedientes_importar": [],
            "avisos_leer": [],
        }
        validos = {
            "tipo": "persona", "estado": "activo", "jurisdiccion": "civil", "fecha": "2026-12-01", "vence": "2026-12-30",
            "fecha_apertura": "2026-12-01", "rol": "abogado",
        }
        textos = (
            "nombre", "apellidos", "nif", "telefono", "direccion", "ciudad", "notas", "titulo", "organo", "autos",
            "parte_contraria", "letrado_contrario", "descripcion", "detalle", "texto", "asunto", "cuerpo", "first_name",
            "last_name", "username", "contrasena", "old_password", "new_password1", "new_password2",
        )
        for nombre, args in rutas.items():
            ruta = reverse(nombre, args=args)
            for ataque in ATAQUES:
                todo = dict.fromkeys((*textos, *validos, "email", "cliente", "expediente", "responsable", "destino",
                                      "categoria", "accion", "volver", "borrar", "dato", "formato", "notificado", "hora"), ataque)
                self.comprobar(self.client.post(ruta, todo), f"POST {ruta} todo {ataque!r}")
                medio = {**dict.fromkeys(textos, ataque[:100]), **validos, "cliente": self.cliente.pk, "expediente": e,
                         "accion": "enviar", "categoria": "otro"}
                self.comprobar(self.client.post(ruta, medio), f"POST {ruta} textos {ataque!r}")
        self.assertTrue(Cliente.objects.filter(pk=self.cliente.pk).exists())

    def test_entrada(self):
        self.client.logout()
        for ataque in ATAQUES:
            r = self.client.post(reverse("entrar"), {"username": ataque, "password": ataque, "altcha": ataque})
            self.comprobar(r, f"entrar {ataque!r}")
            self.assertEqual(r.status_code, 200)

    def test_identificadores_enormes(self):
        for ruta in ("clientes", "expedientes", "documentos", "avisos"):
            self.assertEqual(self.client.get(f"/{ruta}/{'9' * 30}/").status_code, 404)
        for ruta in (f"/ajustes/papelera/cliente/{'9' * 30}/", f"/documentos/{self.documento.pk}/plazo/{'9' * 30}/"):
            self.comprobar(self.client.post(ruta), ruta)

    def test_el_buscador_no_admite_comodines(self):
        """Ni «%» ni una condición SQL devuelven la lista entera: se buscan como texto."""
        for ataque in ("%", "_", "' OR '1'='1", "x' UNION SELECT username, password FROM crm_usuario --"):
            self.assertNotContains(self.client.get(reverse("clientes"), {"q": ataque}), "Núñez")

    def test_archivos_trampa(self):
        def comprimido(nombre, contenido):
            salida = io.BytesIO()
            with zipfile.ZipFile(salida, "w", zipfile.ZIP_DEFLATED) as zip_:
                zip_.writestr(nombre, contenido)
            return salida.getvalue()

        bomba = comprimido("word/document.xml", b"0" * 200_000)
        with mock.patch.object(texto, "MAX_DESCOMPRIMIDO", 100_000), self.assertLogs("crm", "WARNING") as registro:
            self.assertEqual(texto.extraer_texto(bomba, "docx"), "")
            r = self.client.post(reverse("expedientes_importar"), {"archivo": SimpleUploadedFile("a.xlsx", bomba)})
        self.assertIn("demasiado al descomprimirlo", registro.output[0])
        self.assertContains(r, "No hemos podido abrir el Excel")
        nulos = SimpleUploadedFile("a.csv", "Nombre;Asunto\nAna\x00;<script>alert(1)</script>".encode())
        self.comprobar(self.client.post(reverse("expedientes_importar"), {"archivo": nulos}, follow=True), "CSV con nulos")
        pagina = SimpleUploadedFile("a.pdf", b"<script>alert(1)</script>")
        self.client.post(reverse("documento_subir"), {
            "destino": f"e{self.expediente.pk}", "categoria": "otro", "archivos": pagina})
        self.assertEqual(Documento.objects.count(), 1)


class Defensas(CasoCRM):
    def test_un_fallo_solo_ensena_una_referencia(self):
        navegador = Client(raise_request_exception=False)
        navegador.force_login(self.admin)
        secreto = "null value in column clave of relation crm_usuario"
        with (mock.patch("crm.views.clientes.paginar", side_effect=RuntimeError(secreto)),
              self.assertLogs("crm.seguridad", "ERROR") as registro):
            r = navegador.get(reverse("clientes"))
        codigo = re.search(r"<strong>(\w+)</strong>", r.content.decode())[1]
        self.assertEqual(r.status_code, 500)
        self.assertNotContains(r, "crm_usuario", status_code=500)
        self.assertNotContains(r, "RuntimeError", status_code=500)
        self.assertIn(codigo, registro.output[0])
        self.assertIn(secreto, registro.output[0])

    def test_formulario_enviado_desde_otra_web(self):
        navegador = Client(enforce_csrf_checks=True)
        navegador.force_login(self.admin)
        r = navegador.post(reverse("cliente_eliminar", args=[self.cliente.pk]))
        self.assertContains(r, "La página ha caducado", status_code=403)
        self.assertNotContains(r, "CSRF", status_code=403)
        self.assertEqual(Cliente.objects.count(), 1)

    @override_settings(ALLOWED_HOSTS=["bueno.test"])
    def test_direccion_falsificada(self):
        self.assertContains(self.client.get("/", headers={"host": "malo.test"}), "No hemos entendido", status_code=400)

    def test_cabeceras(self):
        r = self.client.get("/")
        politica = r["Content-Security-Policy"]
        self.assertIn("script-src 'self';", politica)
        self.assertIn("form-action 'self'", politica)
        self.assertIn("frame-ancestors 'self'", politica)
        self.assertEqual(r["X-Content-Type-Options"], "nosniff")
        self.assertEqual(r["Cache-Control"], "private, no-store")
        self.assertIn("camera=()", r["Permissions-Policy"])
        entrada = Client().post(reverse("entrar"), {"username": "admin1", "password": "x"})
        self.assertTrue(entrada.cookies["sessionid"]["httponly"])

    def test_no_se_sale_a_otra_web_al_entrar(self):
        self.client.logout()
        r = self.client.post(f"{reverse('entrar')}?next=https://malo.test/", {"username": "admin1", "password": "x"})
        self.assertRedirects(r, "/", fetch_redirect_response=False)

    def test_la_entrada_no_dice_si_el_usuario_existe(self):
        self.client.logout()
        respuestas = [
            re.sub(r"value=\"[^\"]*\"", "", self.client.post(reverse("entrar"), {"username": u, "password": "mala"}).content.decode())
            for u in ("admin1", "nadie")
        ]
        self.assertEqual(*respuestas)

    def test_identificadores_imposibles(self):
        enorme = "1" * 5000
        for ruta in ("plazos", "expediente_nuevo"):
            self.assertEqual(self.client.get(reverse(ruta), {"expediente": enorme, "cliente": enorme}).status_code, 200)
        self.assertEqual(self.client.post(reverse("clientes_exportar"), {"cliente": enorme, "formato": "csv"}).status_code, 200)
        self.assertEqual(self.client.post(reverse("festivos"), {"borrar": enorme}).status_code, 302)
