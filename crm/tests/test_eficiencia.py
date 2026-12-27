"""Las pantallas no deben hacer más consultas ni traer más texto cuando el despacho crece."""

from datetime import timedelta

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from crm.models import Actuacion, Cliente, Documento, Expediente, Plazo

from .base import CasoCRM


class Eficiencia(CasoCRM):
    def crecer(self, cuantos):
        hoy = timezone.localdate()
        for n in range(cuantos):
            cliente = Cliente.objects.create(despacho=self.despacho, nombre=f"Cliente {n}")
            otro = Expediente.objects.create(despacho=self.despacho, cliente=self.cliente, titulo=f"Asunto {n}", responsable=self.admin)
            Expediente.objects.create(despacho=self.despacho, cliente=cliente, titulo=f"Ajeno {n}", responsable=self.admin)
            for expediente in (self.expediente, otro):
                Actuacion.objects.create(expediente=expediente, titulo="Llamada", autor=self.admin)
                Plazo.objects.create(expediente=expediente, titulo="Contestar", vence=hoy + timedelta(days=n))
                Documento.objects.create(
                    despacho=self.despacho, cliente=self.cliente, expediente=expediente, nombre=f"Escrito {n}",
                    texto="Texto del documento", tamano=1, extension="txt",
                    analisis={"resumen": "", "plazos": [
                        {"tramite": "Alegar", "cantidad": 10, "unidad": "habiles", "cita": "x", "estado": "propuesto"}
                    ]},
                )

    def consultas(self, ruta):
        with CaptureQueriesContext(connection) as registro:
            self.assertEqual(self.client.get(ruta).status_code, 200)
        return [c["sql"] for c in registro.captured_queries]

    def test_las_consultas_no_crecen_con_los_datos(self):
        rutas = [
            "/", "/clientes/", "/expedientes/", "/documentos/", "/plazos/", "/buscar/?q=asunto",
            self.expediente.get_absolute_url(), self.expediente.get_absolute_url() + "?ver=preguntas",
            self.cliente.get_absolute_url(),
        ]
        self.crecer(2)
        antes = {ruta: len(self.consultas(ruta)) for ruta in rutas}
        self.crecer(8)
        self.assertEqual({ruta: len(self.consultas(ruta)) for ruta in rutas}, antes)
        self.assertLessEqual(max(antes.values()), 16)

    def test_las_listas_no_traen_el_texto_de_los_documentos(self):
        self.crecer(2)
        for ruta in ("/", "/documentos/", self.cliente.get_absolute_url()):
            self.assertFalse([c for c in self.consultas(ruta) if '"crm_documento"."texto"' in c], ruta)
        # En el expediente se trae uno: el que está abierto.
        con_texto = [c for c in self.consultas(self.expediente.get_absolute_url()) if '"crm_documento"."texto"' in c]
        self.assertEqual(len(con_texto), 1)

    def test_la_lista_de_plazos_va_por_paginas(self):
        self.crecer(15)
        self.assertEqual(len(self.client.get("/plazos/").context["pagina"].object_list), 15)

    def test_se_elige_cuantas_filas_ver(self):
        self.crecer(30)
        for ruta in ("/clientes/", "/expedientes/", "/documentos/"):
            for filas, esperadas in (("", 15), ("10", 10), ("25", 25), ("999", 15), ("x", 15)):
                respuesta = self.client.get(ruta, {"filas": filas})
                self.assertEqual(len(respuesta.context["pagina"].object_list), esperadas, (ruta, filas))
            self.assertContains(self.client.get(ruta, {"filas": "10"}), "?filas=10&amp;pagina=2")

    def test_cambiar_un_nombre_actualiza_el_buscador_sin_ir_ficha_a_ficha(self):
        self.crecer(8)
        self.cliente.nombre = "Zurbarán"
        with CaptureQueriesContext(connection) as registro:
            self.cliente.save()
        self.assertLessEqual(len(registro), 12)
        documentos = Documento.objects.filter(expediente=self.expediente)
        self.assertEqual(documentos.buscar("zurbaran").count(), documentos.count())
        self.expediente.titulo = "Desahucio de local"
        self.expediente.save()
        self.assertEqual(documentos.buscar("desahucio").count(), documentos.count())
