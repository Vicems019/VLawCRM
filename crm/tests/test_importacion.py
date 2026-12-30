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
Mal;Nif;12345678A;;;;
;Sin nombre;;;Asunto;;
"""


class Importar(CasoCRM):
    def subir(self, nombre, contenido, tipo="expedientes"):
        self.client.post(reverse(f"{tipo}_importar"), {"archivo": SimpleUploadedFile(nombre, contenido)})
        return Importacion.objects.first()

    def test_clasifica_y_no_guarda_hasta_confirmar(self):
        i = self.subir("datos.csv", CSV.encode("cp1252"))
        self.assertEqual(
            [f["estado"] for f in i.filas], ["duplicado", "nuevo", "repetido", "error", "error"]
        )
        self.assertEqual(Cliente.objects.count(), 1)
        ruta = reverse("importacion", args=[i.pk])
        r = self.client.get(ruta)
        self.assertContains(r, "Cliente encontrado")
        self.assertContains(r, "<strong>3</strong> expedientes que se pueden importar")

        for _ in range(2):  # Confirmar dos veces no duplica nada.
            self.client.post(ruta)
        i.refresh_from_db()
        self.assertEqual(i.informe, {"clientes": 1, "expedientes": 3, "unidos": 2, "omitidos": 0, "errores": 2, "existentes": 0})
        self.assertEqual(Cliente.objects.count(), 2)
        self.assertEqual(Expediente.objects.get(numero="2024/7").cliente, self.cliente)
        self.assertEqual(Expediente.objects.filter(cliente__nif="00000000T").count(), 2)
        self.assertEqual(Expediente.objects.get(numero="2024/8").jurisdiccion, "social")

    def test_decisiones_de_la_persona(self):
        i = self.subir("datos.csv", CSV.encode())
        self.client.post(reverse("importacion", args=[i.pk]), {"fila_2": "omitir", "fila_3": "omitir"})
        self.assertFalse(Expediente.objects.filter(numero="2024/7").exists())
        self.assertTrue(Cliente.objects.filter(nif="00000000T").exists())
        self.assertEqual(Cliente.objects.count(), 2)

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
        i = self.subir("datos.xlsx", salida.getvalue(), "clientes")
        self.assertEqual(i.filas[0]["datos"]["telefono"], "600123123")

    def test_archivos_que_no_sirven(self):
        for nombre, contenido in (("a.csv", b"Color;Talla\nrojo;1"), ("a.xlsx", b"nada"), ("a.csv", b""), ("a.pdf", b"%PDF")):
            self.subir(nombre, contenido, "clientes")
            self.subir(nombre, contenido)
        self.subir("a.csv", b"Cliente;NIF\nRosa;")  # Sin asunto no hay expediente que abrir.
        self.assertEqual(Importacion.objects.count(), 0)

    def test_las_plantillas_se_pueden_importar(self):
        for tipo in ("clientes", "expedientes"):
            plantilla = self.client.get(reverse(f"{tipo}_plantilla")).content
            i = self.subir("p.csv", plantilla, tipo)
            self.assertEqual([(f["estado"], f["avisos"]) for f in i.filas], [("nuevo", [])])
            self.assertEqual(self.client.get(reverse("importacion", args=[i.pk])).status_code, 200)

    def test_en_clientes_solo_entran_clientes(self):
        i = self.subir("datos.csv", CSV.encode(), "clientes")
        self.assertEqual([f["estado"] for f in i.filas], ["duplicado", "nuevo", "repetido", "nuevo", "error"])
        i = self.subir("datos.csv", b"Nombre;Apellidos\nJose;Nunez Gil", "clientes")
        self.assertContains(self.client.get(reverse("importacion", args=[i.pk])), "Posible duplicado")
        self.client.post(reverse("importacion", args=[i.pk]), {"fila_2": "nuevo"})
        self.assertEqual((Cliente.objects.count(), Expediente.objects.count()), (2, 1))

    def test_basta_el_nif_de_un_cliente_del_despacho(self):
        i = self.subir("e.csv", "NIF;Asunto;Estado\n12345678Z;Herencia;Cerrado\n00000000T;Otro;\n".encode())
        self.assertEqual([f["estado"] for f in i.filas], ["duplicado", "error"])
        self.client.post(reverse("importacion", args=[i.pk]))
        self.assertEqual(self.cliente.expedientes.get(titulo="Herencia").estado, "cerrado")

    def test_un_numero_ocupado_no_pisa_ni_pierde_el_expediente(self):
        numero = self.expediente.numero
        archivo = f"Número;Asunto;Cliente;NIF\n{numero};Otro asunto;Rosa;\n{numero};Reclamación de cantidad;José;12345678Z\n"
        i = self.subir("e.csv", archivo.encode())
        self.assertEqual([f["estado"] for f in i.filas], ["nuevo", "existente"])
        self.client.post(reverse("importacion", args=[i.pk]))  # Sin decidir nada, no se importa.
        self.assertEqual((Expediente.objects.count(), Cliente.objects.count()), (1, 1))
        self.client.post(reverse("importacion", args=[self.subir("e.csv", archivo.encode()).pk]), {"fila_2": "nuevo"})
        nuevo = Expediente.objects.get(titulo="Otro asunto")
        self.assertNotEqual(nuevo.numero, numero)
        self.assertEqual(nuevo.cliente.nombre, "Rosa")

    def test_los_numeros_nuevos_no_quitan_el_de_otra_fila(self):
        siguiente = f"{self.expediente.numero[:5]}0002"
        archivo = f"Asunto;Número;Cliente;Apertura\nA;;Rosa;01/02/{siguiente[:4]}\nB;{siguiente};Rosa;\n"
        self.client.post(reverse("importacion", args=[self.subir("e.csv", archivo.encode()).pk]))
        self.assertEqual(Expediente.objects.get(titulo="B").numero, siguiente)
        self.assertEqual(Expediente.objects.filter(cliente__nombre="Rosa").count(), 2)

    def test_repetir_un_archivo_sin_numeros_no_duplica(self):
        for _ in range(2):
            self.client.post(reverse("importacion", args=[self.subir("e.csv", b"Asunto;Cliente\nHerencia;Rosa\n").pk]))
        self.assertEqual(Expediente.objects.filter(titulo="Herencia").count(), 1)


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
