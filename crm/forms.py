from django import forms
from django.contrib.auth import password_validation
from django.utils.translation import gettext_lazy as _

from .models import (
    Actuacion,
    Cliente,
    Documento,
    Expediente,
    Festivo,
    Plazo,
    Pregunta,
    Usuario,
)
from .services import plazos
from .services.archivos import ACEPTA
from .services.nif import limpiar_nif, nif_valido


class CampoFecha(forms.DateInput):
    input_type = "date"

    def __init__(self, attrs=None):
        super().__init__(attrs, format="%Y-%m-%d")


class FormularioDespacho(forms.ModelForm):
    """Formulario que conoce al usuario y solo ofrece datos de su despacho."""

    def __init__(self, *args, usuario, **kwargs):
        self.usuario = usuario
        super().__init__(*args, **kwargs)


class ClienteForm(FormularioDespacho):
    class Meta:
        model = Cliente
        fields = ["tipo", "estado", "nombre", "apellidos", "nif", "telefono", "email", "direccion",
                  "ciudad", "rgpd_firmado", "notas"]
        widgets = {"notas": forms.Textarea(attrs={"rows": 3})}

    def clean_nif(self):
        nif = limpiar_nif(self.cleaned_data["nif"])
        if not nif:
            return ""
        if not nif_valido(nif):
            raise forms.ValidationError(_("Este NIF no es válido. Revisa los números y la letra."))
        otro = Cliente.objects.de(self.usuario).filter(nif=nif).exclude(pk=self.instance.pk).first()
        if otro:
            raise forms.ValidationError(_("Ya hay un cliente con este NIF: %(otro)s.") % {"otro": otro})
        return nif


class ExpedienteForm(FormularioDespacho):
    class Meta:
        model = Expediente
        fields = ["titulo", "cliente", "jurisdiccion", "estado", "responsable", "fecha_apertura",
                  "organo", "autos", "parte_contraria", "letrado_contrario", "descripcion"]
        widgets = {"fecha_apertura": CampoFecha(), "descripcion": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["cliente"].queryset = Cliente.objects.de(self.usuario)
        self.fields["cliente"].empty_label = _("Elige un cliente")
        self.fields["responsable"].queryset = Usuario.objects.filter(
            despacho_id=self.usuario.despacho_id, is_active=True
        )
        self.fields["responsable"].empty_label = _("Sin asignar")


class ActuacionForm(forms.ModelForm):
    class Meta:
        model = Actuacion
        fields = ["tipo", "titulo", "fecha", "detalle"]
        widgets = {"fecha": CampoFecha(), "detalle": forms.Textarea(attrs={"rows": 3})}


class PreguntaForm(forms.ModelForm):
    class Meta:
        model = Pregunta
        fields = ["texto"]
        labels = {"texto": _("¿Qué quieres saber?")}
        widgets = {"texto": forms.Textarea(attrs={"rows": 2, "placeholder": _("Ej.: ¿Qué cantidad se reclama y por qué?")})}

    def clean_texto(self):
        return " ".join(self.cleaned_data["texto"].split())


class CorreoForm(forms.Form):
    asunto = forms.CharField(label=_("Asunto"), max_length=150)
    cuerpo = forms.CharField(label=_("Mensaje"), max_length=5000, widget=forms.Textarea(attrs={"rows": 10}))

    def __init__(self, *args, completo=True, **kwargs):
        """Un borrador, o lo que se le pasa a la IA, puede estar a medias."""
        super().__init__(*args, **kwargs)
        for campo in self.fields.values():
            campo.required = completo

    def clean_asunto(self):
        return " ".join(self.cleaned_data["asunto"].split())


class VariosArchivos(forms.ClearableFileInput):
    allow_multiple_selected = True


class CampoArchivos(forms.FileField):
    def clean(self, data, initial=None):
        limpiar = super().clean
        return [limpiar(d, initial) for d in data] if data else [limpiar(None, initial)]


class SubidaForm(forms.Form):
    archivos = CampoArchivos(
        widget=VariosArchivos(attrs={"accept": ACEPTA}),
        error_messages={"required": _("Elige al menos un archivo.")},
    )
    categoria = forms.ChoiceField(label=_("Categoría"), choices=Documento.Categoria.choices, initial="otro")
    destino = forms.ChoiceField(label=_("Dónde se guarda"))

    def __init__(self, *args, usuario, **kwargs):
        super().__init__(*args, **kwargs)
        expedientes = Expediente.objects.de(usuario).values_list("pk", "numero", "titulo")
        clientes = Cliente.objects.de(usuario).values_list("pk", "nombre", "apellidos")
        self.fields["destino"].choices = [
            ("", _("Elige un expediente o un cliente")),
            (_("Expedientes"), [(f"e{pk}", f"{numero} · {titulo}") for pk, numero, titulo in expedientes]),
            (_("Clientes, sin expediente"), [(f"c{pk}", f"{nombre} {apellidos}".strip()) for pk, nombre, apellidos in clientes]),
        ]


class DocumentoForm(FormularioDespacho):
    class Meta:
        model = Documento
        fields = ["nombre", "categoria", "expediente"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["expediente"].queryset = self.instance.cliente.expedientes.all()
        self.fields["expediente"].empty_label = _("Sin expediente")


class PlazoForm(forms.ModelForm):
    class Meta:
        model = Plazo
        fields = ["expediente", "titulo", "vence", "hora"]
        widgets = {"vence": CampoFecha(), "hora": forms.TimeInput(attrs={"type": "time"}, format="%H:%M")}
        help_texts = {"hora": _("Para juicios, vistas o citas.")}

    def __init__(self, *args, usuario, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["expediente"].queryset = Expediente.objects.de(usuario).only("numero", "titulo", "fecha_apertura")
        self.fields["expediente"].empty_label = _("Elige un expediente")


class PlazoEditarForm(forms.ModelForm):
    class Meta(PlazoForm.Meta):
        fields = ["titulo", "vence", "hora"]


class CalculadoraForm(forms.Form):
    notificado = forms.DateField(label=_("Fecha de notificación"), widget=CampoFecha())
    cantidad = forms.IntegerField(label=_("Plazo"), min_value=1, max_value=730)
    unidad = forms.ChoiceField(
        label=_("Unidad"),
        choices=[(plazos.HABILES, _("Días hábiles")), (plazos.NATURALES, _("Días naturales")), (plazos.MESES, _("Meses"))],
    )
    via = forms.ChoiceField(
        label=_("Vía"), choices=[("judicial", _("Judicial")), ("administrativa", _("Administrativa"))]
    )
    urgente = forms.BooleanField(
        label=_("Actuación urgente"), required=False,
        help_text=_("Agosto y Navidad cuentan. Por ejemplo, despidos o derechos fundamentales."),
    )

    def clean(self):
        datos = super().clean()
        unidad, cantidad = datos.get("unidad"), datos.get("cantidad")
        if unidad and cantidad and cantidad > plazos.MAX_CANTIDAD[unidad]:
            self.add_error("cantidad", _("El máximo es %(maximo)s.") % {"maximo": plazos.MAX_CANTIDAD[unidad]})
        notificado = datos.get("notificado")
        if notificado and not 2000 <= notificado.year <= 2100:
            self.add_error("notificado", _("Revisa el año de la notificación."))
        return datos

    def calcular(self, despacho):
        datos = self.cleaned_data
        return plazos.calcular(
            datos["notificado"], datos["cantidad"], datos["unidad"],
            administrativo=datos["via"] == "administrativa", urgente=datos["urgente"],
            festivos={f.fecha: f.nombre for f in despacho.festivos.all()},
        )


class CorreoAvisosForm(forms.ModelForm):
    class Meta:
        model = Usuario
        fields = ["email"]
        labels = {"email": _("Correo")}


class IdiomaForm(forms.ModelForm):
    class Meta:
        model = Usuario
        fields = ["idioma"]


class FestivoForm(forms.ModelForm):
    class Meta:
        model = Festivo
        fields = ["fecha", "nombre"]
        widgets = {"fecha": CampoFecha()}


class UsuarioNuevoForm(forms.ModelForm):
    contrasena = forms.CharField(
        label=_("Contraseña inicial"), widget=forms.PasswordInput(attrs={"autocomplete": "new-password"})
    )

    class Meta:
        model = Usuario
        fields = ["first_name", "last_name", "username", "email", "rol"]
        labels = {"first_name": _("Nombre"), "last_name": _("Apellidos"), "username": _("Usuario para entrar"), "email": _("Correo para avisos")}
        help_texts = {"username": ""}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["first_name"].required = True

    def _post_clean(self):
        super()._post_clean()
        clave = self.cleaned_data.get("contrasena")
        if clave:
            try:
                password_validation.validate_password(clave, self.instance)
            except forms.ValidationError as error:
                self.add_error("contrasena", error)

    def save(self, commit=True):
        self.instance.set_password(self.cleaned_data["contrasena"])
        return super().save(commit)


class ImportarForm(forms.Form):
    archivo = forms.FileField(label=_("Archivo"), widget=forms.ClearableFileInput(attrs={"accept": ".csv,.xlsx"}))
