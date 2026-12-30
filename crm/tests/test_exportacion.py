import io
from datetime import date

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from openpyxl import load_workbook

from crm.models import Cliente, Expediente, Exportacion, Importacion

from .base import CasoCRM


class ExportarClientes(CasoCRM):
    def setUp(self):
        super().setUp()
        self.otra = Cliente.objects.create(
            despacho=self.despacho, nombre="=1+1", telefono="+34 600 000 000", notas="PRIVADO", ciudad="Sevilla"
        )
        self.ajena = Cliente.objects.create(despacho=self.ajeno, nombre="De otro despacho")

    def exportar(self, formato, clientes=None, datos=("nif", "telefono")):
        return self.client.post(reverse("clientes_exportar"), {
            "ficha": [c.pk for c in clientes or (self.cliente, self.otra, self.ajena)], "dato": datos, "formato": formato,
        })

    def test_solo_salen_los_elegidos_y_los_datos_marcados(self):
        texto = self.exportar("csv", [self.otra]).content.decode("utf-8-sig")
        self.assertIn("+34 600 000 000", texto)
        self.assertIn("'=1+1", texto, "Excel no debe ejecutarlo como fórmula")
        for ausente in ("Núñez", "PRIVADO", "Sevilla", "Ciudad"):
            self.assertNotIn(ausente, texto)

    def test_nunca_salen_clientes_de_otro_despacho(self):
        for formato in ("csv", "txt"):
            self.assertNotIn("otro despacho", self.exportar(formato).content.decode("utf-8-sig"))
        self.assertEqual(list(Exportacion.objects.values_list("clientes", flat=True)), [2, 2])
        self.assertEqual(self.exportar("csv", [self.ajena]).status_code, 200)
        self.assertEqual(Exportacion.objects.count(), 2)

    def test_excel_guarda_texto_y_no_formulas(self):
        hoja = load_workbook(io.BytesIO(self.exportar("xlsx").content)).active
        self.assertNotIn("f", {celda.data_type for fila in hoja.iter_rows() for celda in fila})

    def test_otro_despacho_puede_importar_lo_exportado(self):
        for formato in ("csv", "xlsx"):
            Cliente.todos.filter(despacho=self.ajeno).delete()
            self.client.force_login(self.admin)
            contenido = self.exportar(formato, [self.cliente]).content
            self.client.force_login(self.intruso)
            r = self.client.post(reverse("clientes_importar"), {"archivo": SimpleUploadedFile(f"clientes.{formato}", contenido)}, follow=True)
            self.assertContains(r, "Núñez Gil")
            self.assertContains(r, "12345678Z")


class ExportarExpedientes(CasoCRM):
    def setUp(self):
        super().setUp()
        self.cerrado = Expediente.objects.create(
            despacho=self.despacho, cliente=self.cliente, titulo="=Divorcio", jurisdiccion="familia", estado="cerrado",
            autos="7/2024", parte_contraria="Contraria SL", descripcion="PRIVADO", fecha_apertura=date(2024, 2, 3),
        )
        cliente = Cliente.objects.create(despacho=self.ajeno, nombre="Ajena")
        self.ajeno_exp = Expediente.objects.create(despacho=self.ajeno, cliente=cliente, titulo="De otro despacho")

    def exportar(self, formato, datos=("nif", "jurisdiccion", "estado", "autos", "fecha_apertura")):
        return self.client.post(reverse("expedientes_exportar"), {
            "ficha": [self.cerrado.pk, self.ajeno_exp.pk], "dato": datos, "formato": formato,
        })

    def test_solo_salen_los_elegidos_y_los_datos_marcados(self):
        texto = self.exportar("csv", ["estado"]).content.decode("utf-8-sig")
        for presente in (self.cerrado.numero, "'=Divorcio", "Núñez Gil", "Cerrado"):
            self.assertIn(presente, texto)
        for ausente in ("PRIVADO", "otro despacho", "Contraria", "12345678Z", "Reclamación"):
            self.assertNotIn(ausente, texto)
        constancia = Exportacion.objects.get()
        self.assertEqual((constancia.clientes, constancia.expedientes, constancia.usuario), (1, 1, self.admin))
        self.assertContains(self.client.get(reverse("expedientes_exportar")), "1 expediente en .csv")
        self.assertNotContains(self.client.get(reverse("clientes_exportar")), "Últimas exportaciones")
        self.assertIn("7/2024", self.exportar("txt").content.decode("utf-8-sig"))

    def test_otro_despacho_importa_lo_exportado_con_su_cliente(self):
        Expediente.objects.filter(pk=self.cerrado.pk).update(titulo="Divorcio")
        for formato in ("csv", "xlsx"):
            for idioma in ("es", "en"):
                type(self.admin).objects.filter(pk=self.admin.pk).update(idioma=idioma)
                Expediente.todos.filter(despacho=self.ajeno).delete()
                Cliente.todos.filter(despacho=self.ajeno).delete()
                self.client.force_login(self.admin)
                archivo = SimpleUploadedFile(f"e.{formato}", self.exportar(formato).content)
                self.client.force_login(self.intruso)
                self.client.post(reverse("expedientes_importar"), {"archivo": archivo})
                self.client.post(reverse("importacion", args=[Importacion.objects.first().pk]))
                e = Expediente.objects.get(despacho=self.ajeno)
                self.assertEqual(
                    (e.numero, e.titulo, e.jurisdiccion, e.estado, e.autos, str(e.fecha_apertura), e.cliente.nif, str(e.cliente)),
                    (self.cerrado.numero, "Divorcio", "familia", "cerrado", "7/2024", "2024-02-03", "12345678Z", "José Núñez Gil"),
                )
