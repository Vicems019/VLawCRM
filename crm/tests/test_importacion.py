import io

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from openpyxl import Workbook

from crm.models import Cliente, Expediente, Importacion, UsoIA, Usuario
from crm.services import demo

from .base import CasoCRM

CSV = """Cliente;Apellidos;DNI;Nº expediente;Asunto;Orden;Fecha
Pepe;Núñez;12345678-z;2024/7;Desahucio;Civil;03/02/2024
Rosa;Gil;00000000T;2024/8;Despido;Laboral;03/02/2024
Rosa;Gil;00000000T;2024/9;Cantidad;Social;mal
Jose;Nunez Gil;;;;;
Mal;Nif;12345678A;;;;
;Sin nombre;;;;;
"""


class Importar(CasoCRM):
    def subir(self, nombre, contenido):
        self.client.post(reverse("importar"), {"archivo": SimpleUploadedFile(nombre, contenido)})
        return Importacion.objects.first()

    def test_clasifica_y_no_guarda_hasta_confirmar(self):
        i = self.subir("datos.csv", CSV.encode("cp1252"))
        self.assertEqual(
            [f["estado"] for f in i.filas], ["duplicado", "nuevo", "repetido", "posible", "nuevo", "error"]
        )
        self.assertEqual(Cliente.objects.count(), 1)
        ruta = reverse("importacion", args=[i.pk])
        self.assertContains(self.client.get(ruta), "Posible duplicado")

        for _ in range(2):  # Confirmar dos veces no duplica nada.
            self.client.post(ruta)
        i.refresh_from_db()
        self.assertEqual(i.informe, {"clientes": 2, "expedientes": 3, "unidos": 3, "omitidos": 0, "errores": 1})
        self.assertEqual(Cliente.objects.count(), 3)
        self.assertEqual(Expediente.objects.get(numero="2024/7").cliente, self.cliente)
        self.assertEqual(Expediente.objects.filter(cliente__nif="00000000T").count(), 2)
        self.assertEqual(Expediente.objects.get(numero="2024/8").jurisdiccion, "social")

    def test_decisiones_de_la_persona(self):
        i = self.subir("datos.csv", CSV.encode())
        self.client.post(reverse("importacion", args=[i.pk]), {"fila_2": "omitir", "fila_3": "omitir", "fila_5": "nuevo"})
        self.assertFalse(Expediente.objects.filter(numero="2024/7").exists())
        self.assertTrue(Cliente.objects.filter(nif="00000000T").exists())
        self.assertEqual(Cliente.objects.count(), 4)

    def test_volver_a_importar_no_duplica(self):
        for _ in range(2):
            self.client.post(reverse("importacion", args=[self.subir("d.csv", CSV.encode()).pk]))
        self.assertEqual(Expediente.objects.filter(numero__startswith="2024/").count(), 3)
        self.assertEqual(Cliente.objects.filter(nif="00000000T").count(), 1)

    def test_excel(self):
        libro = Workbook()
        libro.active.append(["Nombre", "Teléfono"])
        libro.active.append(["Empresa Ficticia SL", 600123123])
        salida = io.BytesIO()
        libro.save(salida)
        i = self.subir("datos.xlsx", salida.getvalue())
        self.assertEqual(i.filas[0]["datos"]["telefono"], "600123123")

    def test_archivos_que_no_sirven(self):
        for nombre, contenido in (("a.csv", b"Color;Talla\nrojo;1"), ("a.xlsx", b"nada"), ("a.csv", b""), ("a.pdf", b"%PDF")):
            self.subir(nombre, contenido)
        self.assertEqual(Importacion.objects.count(), 0)

    def test_la_plantilla_se_puede_importar(self):
        plantilla = self.client.get(reverse("importar_plantilla")).content
        self.assertEqual([f["estado"] for f in self.subir("p.csv", plantilla).filas], ["nuevo"])


class Demostracion(CasoCRM):
    def test_restaurar_no_toca_a_otros_despachos(self):
        despacho = demo.crear_despacho("una-clave-de-prueba")
        demo.cargar_datos(despacho)
        antes = Cliente.objects.filter(despacho=despacho).count()
        self.client.force_login(despacho.usuarios.get(username="demo"))
        Cliente.objects.create(despacho=despacho, nombre="Sobrante")
        UsoIA.objects.create(despacho=despacho, usuario=despacho.usuarios.first(), tarea="resumen", referencia="x")
        self.client.post(reverse("restaurar_demo"))
        self.assertEqual(Cliente.objects.filter(despacho=despacho).count(), antes)
        self.assertTrue(Cliente.objects.filter(pk=self.cliente.pk).exists())
        self.assertEqual(UsoIA.ultimas_24h(despacho.pk), 1)  # Restaurar no regala más consultas de IA.
        for nombre in ("panel", "documentos", "plazos", "expedientes"):
            self.assertEqual(self.client.get(reverse(nombre)).status_code, 200)

    def test_los_dos_despachos_de_ejemplo_no_se_mezclan(self):
        demo.preparar("una-clave-de-prueba")
        nombres = {}
        for usuario in ("demo", "demo2"):
            persona = Usuario.objects.get(username=usuario)
            self.client.force_login(persona)
            Cliente.objects.create(despacho=persona.despacho, nombre=f"Nuevo de {usuario}")
            nombres[usuario] = {str(c) for c in Cliente.objects.filter(despacho=persona.despacho)}
            self.assertContains(self.client.get(reverse("usuarios")), persona.last_name)
        self.assertFalse(nombres["demo"] & nombres["demo2"])
        self.assertNotContains(self.client.get(reverse("usuarios")), "Alameda")
        self.client.post(reverse("restaurar_demo"))
        self.assertFalse(Cliente.objects.filter(nombre="Nuevo de demo2").exists())
        self.assertTrue(Cliente.objects.filter(nombre="Nuevo de demo").exists())
        demo.preparar("una-clave-de-prueba")  # Publicar de nuevo no borra lo que haya.
        self.assertTrue(Cliente.objects.filter(nombre="Nuevo de demo").exists())

    def test_un_despacho_real_no_se_puede_restaurar(self):
        self.client.post(reverse("restaurar_demo"))
        self.assertTrue(Cliente.objects.filter(pk=self.cliente.pk).exists())
