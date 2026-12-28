from django.urls import reverse

from crm.models import Actuacion, Aviso, Plazo
from crm.services.idiomas import mostrar

from .base import CasoCRM


class EditarPlazos(CasoCRM):
    def setUp(self):
        super().setUp()
        self.plazo = Plazo.objects.create(expediente=self.expediente, titulo="Contestar", vence="2027-01-15")
        self.ruta = reverse("plazo_editar", args=[self.plazo.pk])
        self.client.force_login(self.abogado)

    def guardar(self, **datos):
        return self.client.post(self.ruta, {"titulo": "Contestar", "vence": "2027-01-15", "hora": "", **datos})

    def test_cambiar_la_fecha_deja_constancia_y_vuelve_a_avisar(self):
        Aviso.objects.create(usuario=self.admin, tipo="vence", texto="x", expediente=self.expediente, plazo=self.plazo)
        self.guardar(titulo="Contestar la demanda", vence="2027-01-20", hora="10:30")
        self.plazo.refresh_from_db()
        self.assertEqual((self.plazo.titulo, f"{self.plazo.vence} {self.plazo.hora:%H:%M}"), ("Contestar la demanda", "2027-01-20 10:30"))
        self.assertIn("antes vencía el 15/01/2027", mostrar(self.plazo.explicacion[0]))
        self.assertIn("20/01/2027", Actuacion.objects.get().detalle)
        self.assertEqual([a.tipo for a in Aviso.objects.filter(usuario=self.admin)], ["plazo"])

    def test_el_administrador_retira_y_devuelve_el_permiso(self):
        for veces, codigo in ((1, 403), (2, 302)):
            self.client.force_login(self.admin)
            self.client.post(reverse("usuario_cambiar", args=[self.abogado.pk]), {"accion": "plazos"})
            self.client.force_login(self.abogado)
            self.assertEqual(self.guardar(titulo=f"Cambio {veces}").status_code, codigo)
            if codigo == 403:
                borrar = self.client.post(reverse("plazo_cambiar", args=[self.plazo.pk]), {"accion": "borrar"})
                self.assertEqual(borrar.status_code, 403)
                self.assertNotContains(self.client.get(reverse("plazos"), {"de": "todos"}), self.ruta)
        self.plazo.refresh_from_db()
        self.assertEqual(self.plazo.titulo, "Cambio 2")
