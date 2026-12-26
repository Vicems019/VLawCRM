import io

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from openpyxl import load_workbook

from crm.models import Cliente, Exportacion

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
            "cliente": [c.pk for c in clientes or (self.cliente, self.otra, self.ajena)], "dato": datos, "formato": formato,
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
            r = self.client.post(reverse("importar"), {"archivo": SimpleUploadedFile(f"clientes.{formato}", contenido)}, follow=True)
            self.assertContains(r, "Núñez Gil")
            self.assertContains(r, "12345678Z")
