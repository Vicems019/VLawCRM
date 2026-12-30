"""Modelo de datos.

Todo cuelga de un Despacho. Las vistas nunca consultan un modelo directamente: usan
`Modelo.objects.de(usuario)`, que limita los resultados a su despacho.
"""

import uuid
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.contrib.postgres.indexes import GinIndex, OpClass
from django.db import models, transaction
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django.utils.translation import ngettext

from .services.idiomas import en_espanol, mostrar
from .services.nif import limpiar_nif
from .services.texto import normalizar


class Despacho(models.Model):
    nombre = models.CharField(max_length=150)
    es_demo = models.BooleanField(_("datos de demostración"), default=False)
    creado = models.DateTimeField(auto_now_add=True)

    @classmethod
    def bloquear(cls, pk):
        """Pone en cola a quien haga lo mismo a la vez en este despacho. Solo dentro de una transacción."""
        cls.objects.select_for_update().get(pk=pk)

    def __str__(self):
        return self.nombre


class Usuario(AbstractUser):
    class Rol(models.TextChoices):
        ADMIN = "admin", _("Administrador")
        ABOGADO = "abogado", _("Abogado")

    despacho = models.ForeignKey(
        Despacho, on_delete=models.CASCADE, null=True, blank=True, related_name="usuarios"
    )
    rol = models.CharField(_("rol"), max_length=10, choices=Rol.choices, default=Rol.ABOGADO)
    puede_editar_plazos = models.BooleanField(_("puede cambiar y borrar plazos"), default=True, db_default=True)
    idioma = models.CharField(_("idioma"), max_length=5, choices=settings.LANGUAGES, default="es", db_default="es")

    @property
    def es_admin(self):
        return self.rol == self.Rol.ADMIN

    @property
    def edita_plazos(self):
        return self.es_admin or self.puede_editar_plazos

    @property
    def nombre_visible(self):
        return self.get_full_name() or self.username

    def __str__(self):
        return self.nombre_visible


class Festivo(models.Model):
    """Festivo autonómico o local del despacho."""

    despacho = models.ForeignKey(Despacho, on_delete=models.CASCADE, related_name="festivos")
    fecha = models.DateField(_("fecha"))
    nombre = models.CharField(_("nombre"), max_length=80)

    class Meta:
        ordering = ["fecha"]
        constraints = [models.UniqueConstraint(fields=["despacho", "fecha"], name="festivo_unico")]

    def __str__(self):
        return f"{self.nombre} ({self.fecha:%d/%m/%Y})"


def a_cargo_de(persona, campo="responsable"):
    """Condición para lo que lleva una persona. Sin persona: lo que no lleva nadie que siga en el despacho."""
    if persona:
        return models.Q(**{campo: persona})
    return models.Q(**{f"{campo}__isnull": True}) | models.Q(**{f"{campo}__is_active": False})


CON_PLAZOS_PROPUESTOS = {"plazos": [{"estado": "propuesto"}]}


class DelDespachoQuerySet(models.QuerySet):
    def de(self, usuario):
        return self.filter(despacho_id=usuario.despacho_id) if usuario.despacho_id else self.none()

    def buscar(self, consulta):
        """Cada palabra debe aparecer. No distingue tildes ni mayúsculas."""
        resultado = self
        for palabra in normalizar(consulta).split():
            resultado = resultado.filter(busqueda__contains=palabra)
        return resultado


class ExpedienteQuerySet(DelDespachoQuerySet):
    def a_cargo_de(self, persona):
        return self.filter(a_cargo_de(persona))


class DocumentoQuerySet(DelDespachoQuerySet):
    def a_cargo_de(self, persona):
        """Los de sus expedientes y, si aún no están en ninguno, los que ha subido."""
        return self.filter(
            models.Q(expediente__isnull=False) & a_cargo_de(persona, "expediente__responsable")
            | models.Q(expediente__isnull=True) & a_cargo_de(persona, "subido_por")
        )

    def sin_texto(self):
        """Para listas: el contenido de cada documento puede ocupar cientos de KB y ahí no se enseña."""
        return self.defer("texto", "busqueda")

    def con_plazos_por_confirmar(self):
        return self.filter(analisis__contains=CON_PLAZOS_PROPUESTOS)


class SoloVivos:
    """Oculta lo que está en la papelera."""

    def get_queryset(self):
        return super().get_queryset().filter(eliminado_en__isnull=True)


class VivosManager(SoloVivos, models.Manager.from_queryset(DelDespachoQuerySet)):
    pass


class ExpedientesManager(SoloVivos, models.Manager.from_queryset(ExpedienteQuerySet)):
    pass


class DocumentosManager(SoloVivos, models.Manager.from_queryset(DocumentoQuerySet)):
    pass


class Ficha(models.Model):
    """Base de lo que se puede buscar y mandar a la papelera."""

    despacho = models.ForeignKey(Despacho, on_delete=models.CASCADE)
    busqueda = models.TextField(editable=False, blank=True)
    creado = models.DateTimeField(auto_now_add=True)
    actualizado = models.DateTimeField(auto_now=True)
    eliminado_en = models.DateTimeField(null=True, blank=True, editable=False)

    objects = VivosManager()
    todos = DelDespachoQuerySet.as_manager()

    class Meta:
        abstract = True

    def texto_busqueda(self):
        raise NotImplementedError

    def save(self, *args, **kwargs):
        self.busqueda = normalizar(self.texto_busqueda())
        super().save(*args, **kwargs)


def actualizar_busqueda(fichas, *relaciones):
    """Rehace el texto del buscador por tandas: el de cada documento puede ocupar cientos de KB."""
    claves = list(fichas.order_by().values_list("pk", flat=True))
    for n in range(0, len(claves), 100):
        tanda = list(fichas.model.todos.filter(pk__in=claves[n:n + 100]).select_related(*relaciones))
        for ficha in tanda:
            ficha.busqueda = normalizar(ficha.texto_busqueda())
        fichas.model.todos.bulk_update(tanda, ["busqueda"])


class Cliente(Ficha):
    class Tipo(models.TextChoices):
        PERSONA = "persona", _("Persona física")
        EMPRESA = "empresa", _("Empresa")

    class Estado(models.TextChoices):
        ACTIVO = "activo", _("Activo")
        POTENCIAL = "potencial", _("Potencial")
        INACTIVO = "inactivo", _("Inactivo")

    tipo = models.CharField(_("tipo"), max_length=10, choices=Tipo.choices, default=Tipo.PERSONA)
    nombre = models.CharField(_("nombre o razón social"), max_length=150)
    apellidos = models.CharField(_("apellidos"), max_length=150, blank=True)
    nif = models.CharField(_("NIF, NIE o CIF"), max_length=15, blank=True)
    email = models.EmailField(_("correo"), blank=True)
    telefono = models.CharField(_("teléfono"), max_length=30, blank=True)
    direccion = models.CharField(_("dirección"), max_length=200, blank=True)
    ciudad = models.CharField(_("ciudad"), max_length=80, blank=True)
    estado = models.CharField(_("estado"), max_length=10, choices=Estado.choices, default=Estado.ACTIVO)
    rgpd_firmado = models.BooleanField(_("ha firmado el consentimiento RGPD"), default=False)
    notas = models.TextField(_("notas"), blank=True)

    class Meta:
        ordering = ["nombre", "apellidos"]
        constraints = [
            models.UniqueConstraint(
                fields=["despacho", "nif"],
                condition=~models.Q(nif="") & models.Q(eliminado_en__isnull=True),
                name="cliente_nif_unico",
            )
        ]

    @property
    def nombre_completo(self):
        return f"{self.nombre} {self.apellidos}".strip()

    def texto_busqueda(self):
        telefono = "".join(c for c in self.telefono if c.isdigit())
        return f"{self.nombre_completo} {self.nif} {self.email} {self.telefono} {telefono} {self.ciudad}"

    def save(self, *args, **kwargs):
        self.nif = limpiar_nif(self.nif)
        anterior = Cliente.todos.filter(pk=self.pk).values_list("nombre", "apellidos", "nif").first()
        with transaction.atomic():
            super().save(*args, **kwargs)
            if anterior and anterior != (self.nombre, self.apellidos, self.nif):
                # El buscador guarda el nombre del cliente en sus expedientes y documentos.
                actualizar_busqueda(Expediente.todos.filter(cliente=self), "cliente")
                actualizar_busqueda(Documento.todos.filter(cliente=self), "cliente", "expediente")

    def get_absolute_url(self):
        return reverse("cliente", args=[self.pk])

    def __str__(self):
        return self.nombre_completo


class Expediente(Ficha):
    class Estado(models.TextChoices):
        ABIERTO = "abierto", _("Abierto")
        TRAMITE = "tramite", _("En trámite")
        SUSPENDIDO = "suspendido", _("Suspendido")
        CERRADO = "cerrado", _("Cerrado")

    class Jurisdiccion(models.TextChoices):
        CIVIL = "civil", _("Civil")
        FAMILIA = "familia", _("Familia")
        MERCANTIL = "mercantil", _("Mercantil")
        SOCIAL = "social", _("Social")
        PENAL = "penal", _("Penal")
        CONTENCIOSO = "contencioso", _("Contencioso-administrativo")
        ADMINISTRATIVA = "administrativa", _("Vía administrativa")
        EXTRAJUDICIAL = "extrajudicial", _("Extrajudicial")

    EN_CURSO = [Estado.ABIERTO, Estado.TRAMITE, Estado.SUSPENDIDO]

    cliente = models.ForeignKey(Cliente, on_delete=models.RESTRICT, related_name="expedientes", verbose_name=_("cliente"))
    numero = models.CharField(_("número"), max_length=30, blank=True)
    titulo = models.CharField(_("título del asunto"), max_length=200)
    jurisdiccion = models.CharField(
        _("jurisdicción"), max_length=20, choices=Jurisdiccion.choices, default=Jurisdiccion.CIVIL
    )
    estado = models.CharField(_("estado"), max_length=12, choices=Estado.choices, default=Estado.ABIERTO)
    organo = models.CharField(_("órgano judicial o administrativo"), max_length=200, blank=True)
    autos = models.CharField(_("número de autos"), max_length=60, blank=True)
    parte_contraria = models.CharField(_("parte contraria"), max_length=200, blank=True)
    letrado_contrario = models.CharField(_("letrado contrario"), max_length=150, blank=True)
    responsable = models.ForeignKey(
        Usuario, on_delete=models.SET_NULL, null=True, blank=True, related_name="expedientes",
        verbose_name=_("responsable"),
    )
    fecha_apertura = models.DateField(_("fecha de apertura"), default=timezone.localdate)
    descripcion = models.TextField(_("descripción y antecedentes"), blank=True)
    resumen_ia = models.TextField(blank=True, editable=False)
    resumen_ia_en = models.DateTimeField(null=True, blank=True, editable=False)
    resumen_ia_huella = models.CharField(max_length=64, blank=True, default="", db_default="", editable=False)
    correo_ia = models.JSONField(_("borrador de correo al cliente"), null=True, blank=True, editable=False)

    objects = ExpedientesManager()

    class Meta:
        ordering = ["-fecha_apertura", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["despacho", "numero"], name="expediente_numero_unico")
        ]

    def texto_busqueda(self):
        return (
            f"{self.numero} {self.titulo} {self.cliente.nombre_completo} {self.cliente.nif} "
            f"{self.organo} {self.autos} {self.parte_contraria}"
        )

    def save(self, *args, **kwargs):
        if self.numero:
            antes = None
            if not kwargs.get("update_fields"):
                antes = Expediente.todos.filter(pk=self.pk).values_list("titulo", flat=True).first()
            with transaction.atomic():
                super().save(*args, **kwargs)
                if antes is not None and antes != self.titulo:
                    # El buscador guarda el título del asunto en sus documentos.
                    actualizar_busqueda(Documento.todos.filter(expediente=self), "cliente", "expediente")
            return
        with transaction.atomic():
            # El bloqueo evita que dos altas simultáneas reciban el mismo número.
            Despacho.bloquear(self.despacho_id)
            prefijo = f"{self.fecha_apertura.year}/"
            usados = Expediente.todos.filter(
                despacho_id=self.despacho_id, numero__startswith=prefijo
            ).values_list("numero", flat=True)
            finales = [int(n.split("/", 1)[1]) for n in usados if n.split("/", 1)[1].isdigit()]
            self.numero = f"{prefijo}{max(finales, default=0) + 1:04d}"
            return super().save(*args, **kwargs)

    @property
    def en_curso(self):
        return self.estado in self.EN_CURSO

    @property
    def es_administrativo(self):
        return self.jurisdiccion == self.Jurisdiccion.ADMINISTRATIVA

    @property
    def proximo_plazo(self):
        """Usa los plazos ya cargados si la vista los ha pedido con prefetch_related."""
        return next((p for p in self.plazos.all() if not p.cumplido_en), None)

    def get_absolute_url(self):
        return reverse("expediente", args=[self.pk])

    def __str__(self):
        return f"{self.numero} · {self.titulo}"


class Actuacion(models.Model):
    """Una línea de la cronología del expediente."""

    class Tipo(models.TextChoices):
        NOTA = "nota", _("Nota")
        LLAMADA = "llamada", _("Llamada")
        REUNION = "reunion", _("Reunión")
        ESCRITO = "escrito", _("Escrito presentado")
        NOTIFICACION = "notificacion", _("Notificación")
        RESOLUCION = "resolucion", _("Resolución")
        VISTA = "vista", _("Vista o juicio")
        CORREO = "correo", _("Correo")

    expediente = models.ForeignKey(Expediente, on_delete=models.CASCADE, related_name="actuaciones")
    tipo = models.CharField(_("tipo"), max_length=15, choices=Tipo.choices, default=Tipo.NOTA)
    titulo = models.CharField(_("título"), max_length=200)
    detalle = models.TextField(_("detalle"), blank=True)
    mensaje = models.JSONField(null=True, blank=True, editable=False)  # Título y detalle traducibles, si la crea la aplicación.
    fecha = models.DateField(_("fecha"), default=timezone.localdate)
    autor = models.ForeignKey(Usuario, on_delete=models.SET_NULL, null=True)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-fecha", "-id"]

    @classmethod
    @en_espanol
    def anotar(cls, expediente, autor, titulo, detalle="", tipo=Tipo.NOTA):
        """Línea que escribe la aplicación. `titulo` y `detalle` son textos `guardable`."""
        return cls.objects.create(
            expediente=expediente, autor=autor, tipo=tipo, titulo=mostrar(titulo)[:200], detalle=mostrar(detalle),
            mensaje={"titulo": titulo, "detalle": detalle},
        )

    @property
    def titulo_visible(self):
        return mostrar(self.mensaje["titulo"]) if self.mensaje else self.titulo

    @property
    def detalle_visible(self):
        return mostrar(self.mensaje["detalle"]) if self.mensaje else self.detalle

    def __str__(self):
        return self.titulo


def ruta_archivo(documento, nombre_original):
    """Nombre interno aleatorio: el original no aparece en la ruta ni se puede adivinar."""
    extension = nombre_original.rsplit(".", 1)[-1].lower()
    return f"despacho-{documento.despacho_id}/{uuid.uuid4().hex}.{extension}"


class Documento(Ficha):
    class Categoria(models.TextChoices):
        ESCRITO = "escrito", _("Escrito")
        RESOLUCION = "resolucion", _("Resolución")
        NOTIFICACION = "notificacion", _("Notificación")
        PRUEBA = "prueba", _("Prueba")
        CONTRATO = "contrato", _("Contrato")
        IDENTIDAD = "identidad", _("Identidad y poderes")
        FACTURA = "factura", _("Factura")
        OTRO = "otro", _("Otro")

    cliente = models.ForeignKey(Cliente, on_delete=models.RESTRICT, related_name="documentos")
    expediente = models.ForeignKey(
        Expediente, on_delete=models.RESTRICT, null=True, blank=True, related_name="documentos",
        verbose_name=_("expediente"),
    )
    nombre = models.CharField(_("nombre"), max_length=200)
    categoria = models.CharField(_("categoría"), max_length=15, choices=Categoria.choices, default=Categoria.OTRO)
    archivo = models.FileField(upload_to=ruta_archivo, max_length=200)
    extension = models.CharField(max_length=5)
    tamano = models.PositiveIntegerField()
    huella = models.CharField(max_length=64, db_index=True)
    texto = models.TextField(blank=True)
    subido_por = models.ForeignKey(Usuario, on_delete=models.SET_NULL, null=True)
    analisis = models.JSONField(null=True, blank=True)
    analizado_en = models.DateTimeField(null=True, blank=True)

    objects = DocumentosManager()

    class Meta:
        ordering = ["-creado", "-id"]
        indexes = [
            models.Index(fields=["despacho", "-creado", "-id"], name="documento_recientes"),
            # Encuentra un trozo de palabra sin leer el texto de todos los documentos.
            GinIndex(OpClass("busqueda", name="gin_trgm_ops"), name="documento_busqueda"),
            models.Index(
                fields=["despacho"], name="documento_por_confirmar",
                condition=models.Q(analisis__contains=CON_PLAZOS_PROPUESTOS),
            ),
        ]

    def texto_busqueda(self):
        expediente = f"{self.expediente.numero} {self.expediente.titulo}" if self.expediente else ""
        return f"{self.nombre} {self.cliente.nombre_completo} {expediente} {self.texto}"

    @property
    def es_imagen(self):
        return self.extension in ("jpg", "jpeg", "png", "webp")

    @property
    def se_ve_en_pantalla(self):
        return self.es_imagen or self.extension == "pdf"

    @property
    def plazos_por_confirmar(self):
        """Plazos propuestos por la IA que nadie ha guardado ni descartado todavía."""
        propuestos = (self.analisis or {}).get("plazos", [])
        return [p for p in propuestos if p.get("estado") == "propuesto"]

    def get_absolute_url(self):
        return reverse("documento", args=[self.pk])

    def __str__(self):
        return self.nombre


class PlazoQuerySet(models.QuerySet):
    def de(self, usuario):
        return self.filter(
            expediente__despacho_id=usuario.despacho_id, expediente__eliminado_en__isnull=True
        ) if usuario.despacho_id else self.none()

    def a_cargo_de(self, persona):
        return self.filter(a_cargo_de(persona, "expediente__responsable"))

    def pendientes(self):
        return self.filter(cumplido_en__isnull=True)


class Plazo(models.Model):
    expediente = models.ForeignKey(Expediente, on_delete=models.CASCADE, related_name="plazos", verbose_name=_("expediente"))
    titulo = models.CharField(_("trámite"), max_length=200)
    vence = models.DateField(_("vence"))
    hora = models.TimeField(_("hora"), null=True, blank=True)  # Solo en juicios, vistas y citas.
    notificado = models.DateField(_("fecha de notificación"), null=True, blank=True)
    explicacion = models.JSONField(default=list, blank=True)
    documento = models.ForeignKey(
        Documento, on_delete=models.SET_NULL, null=True, blank=True, related_name="plazos"
    )
    cita = models.TextField(_("frase del documento"), blank=True)
    creado_por = models.ForeignKey(Usuario, on_delete=models.SET_NULL, null=True)
    cumplido_en = models.DateTimeField(null=True, blank=True)
    creado = models.DateTimeField(auto_now_add=True)

    objects = PlazoQuerySet.as_manager()

    class Meta:
        ordering = ["vence", models.F("hora").asc(nulls_last=True), "id"]

    @property
    def dias_restantes(self):
        return (self.vence - timezone.localdate()).days

    @property
    def urgencia(self):
        if self.cumplido_en:
            return "cumplido"
        if self.dias_restantes < 0:
            return "vencido"
        return "urgente" if self.dias_restantes <= 3 else "normal"

    @property
    def cuanto_queda(self):
        dias = self.dias_restantes
        if self.cumplido_en:
            return _("Cumplido")
        if dias < 0:
            return ngettext("Venció hace %(dias)s día", "Venció hace %(dias)s días", -dias) % {"dias": -dias}
        return {0: _("Vence hoy"), 1: _("Vence mañana")}.get(dias) or _("En %(dias)s días") % {"dias": dias}

    def __str__(self):
        return f"{self.titulo} ({self.vence:%d/%m/%Y})"


class AvisoQuerySet(models.QuerySet):
    def de(self, usuario):
        """Los de una persona, sin los de expedientes que ya están en la papelera."""
        return self.filter(usuario=usuario, expediente__eliminado_en__isnull=True)

    def sin_leer(self):
        return self.filter(leido_en__isnull=True)


class Aviso(models.Model):
    """Lo que enseña la campanita. Solo se crea para la persona responsable del expediente."""

    class Tipo(models.TextChoices):
        ASIGNADO = "asignado", _("Asignación")
        CAMBIO = "cambio", _("Cambio")
        DOCUMENTO = "documento", _("Documento nuevo")
        PLAZO = "plazo", _("Plazo nuevo o cambiado")
        VENCE = "vence", _("Vencimiento")

    usuario = models.ForeignKey(Usuario, on_delete=models.CASCADE, related_name="avisos")
    autor = models.ForeignKey(Usuario, on_delete=models.SET_NULL, null=True, related_name="+")
    tipo = models.CharField(max_length=10, choices=Tipo.choices)
    texto = models.CharField(max_length=300)
    mensaje = models.JSONField(null=True, blank=True)  # Lo mismo, traducible: autor, hecho y detalle.
    hecho = models.CharField(_("lo que se cuenta por correo"), max_length=200, blank=True, default="", db_default="")
    expediente = models.ForeignKey(Expediente, on_delete=models.CASCADE, null=True, blank=True)
    destino = models.CharField(_("parte del expediente que abre"), max_length=40, blank=True)
    plazo = models.ForeignKey(Plazo, on_delete=models.CASCADE, null=True, blank=True)
    creado = models.DateTimeField(auto_now_add=True)
    leido_en = models.DateTimeField(null=True, blank=True)
    enviado_en = models.DateTimeField(_("enviado por correo"), null=True, blank=True)

    objects = AvisoQuerySet.as_manager()

    class Meta:
        ordering = ["-creado", "-id"]
        indexes = [models.Index(fields=["usuario", "-creado", "-id"], name="aviso_recientes")]
        constraints = [
            # La tarea diaria puede repetirse sin avisar dos veces del mismo plazo.
            models.UniqueConstraint(fields=["usuario", "plazo"], name="aviso_plazo_unico")
        ]

    @property
    def visible(self):
        return mostrar(self.mensaje) if self.mensaje else self.texto

    def __str__(self):
        return self.texto


class IntentosAcceso(models.Model):
    """Fallos seguidos al entrar. La clave es una huella: no se guarda lo que se escribió."""

    clave = models.CharField(max_length=64, unique=True)
    fallos = models.PositiveSmallIntegerField(default=0)
    ultimo = models.DateTimeField(default=timezone.now)


class Importacion(models.Model):
    """Una importación guardada como borrador hasta que alguien la confirma."""

    class Tipo(models.TextChoices):
        CLIENTES = "clientes", _("Clientes")
        EXPEDIENTES = "expedientes", _("Expedientes")

    despacho = models.ForeignKey(Despacho, on_delete=models.CASCADE)
    usuario = models.ForeignKey(Usuario, on_delete=models.SET_NULL, null=True)
    tipo = models.CharField(max_length=12, choices=Tipo.choices, default=Tipo.CLIENTES, db_default=Tipo.CLIENTES)
    nombre_archivo = models.CharField(max_length=200)
    columnas = models.JSONField(default=dict)
    filas = models.JSONField(default=list)
    informe = models.JSONField(null=True, blank=True)
    creado = models.DateTimeField(auto_now_add=True)
    confirmada_en = models.DateTimeField(null=True, blank=True)

    objects = DelDespachoQuerySet.as_manager()

    class Meta:
        ordering = ["-creado"]

    def __str__(self):
        return self.nombre_archivo


class Pregunta(models.Model):
    """Pregunta a la IA sobre un expediente. Se guarda para no pagar dos veces la misma respuesta."""

    expediente = models.ForeignKey(Expediente, on_delete=models.CASCADE, related_name="preguntas")
    usuario = models.ForeignKey(Usuario, on_delete=models.SET_NULL, null=True)
    texto = models.CharField(max_length=300)
    consta = models.BooleanField()
    respuesta = models.TextField(blank=True)
    citas = models.JSONField(default=list)  # documento, nombre, frase y si la frase está en el documento.
    parcial = models.BooleanField(default=False)  # No cabían todos los documentos.
    sin_texto = models.JSONField(default=list)  # Nombres de los escaneos que no se han podido leer.
    huella = models.CharField(max_length=64)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-creado"]


class Exportacion(models.Model):
    """Constancia de quién se ha llevado datos de clientes o de expedientes, cuántos y cuáles."""

    despacho = models.ForeignKey(Despacho, on_delete=models.CASCADE)
    usuario = models.ForeignKey(Usuario, on_delete=models.SET_NULL, null=True)
    clientes = models.PositiveIntegerField()
    expedientes = models.PositiveIntegerField(default=0, db_default=0)  # Cero si se exportaron solo clientes.
    datos = models.CharField(max_length=200)
    formato = models.CharField(max_length=4)
    creado = models.DateTimeField(auto_now_add=True)

    objects = DelDespachoQuerySet.as_manager()

    class Meta:
        ordering = ["-creado"]


class CorreoEnviado(models.Model):
    """Cuenta los correos a clientes para aplicar el límite diario. El contenido queda en la cronología."""

    despacho = models.ForeignKey(Despacho, on_delete=models.CASCADE)
    usuario = models.ForeignKey(Usuario, on_delete=models.SET_NULL, null=True)
    expediente = models.ForeignKey(Expediente, on_delete=models.SET_NULL, null=True)
    creado = models.DateTimeField(auto_now_add=True)


class UsoIA(models.Model):
    """Registro de cada consulta a la IA: quién, sobre qué y cuánto ha gastado.

    No se enseña en la aplicación: se consulta en la tabla crm_usoia de la base de datos.
    """

    despacho = models.ForeignKey(Despacho, on_delete=models.CASCADE)
    usuario = models.ForeignKey(Usuario, on_delete=models.SET_NULL, null=True)
    tarea = models.CharField(max_length=20)
    # db_default: una versión anterior de la aplicación, que no conoce la columna, puede seguir guardando.
    modelo = models.CharField(max_length=60, blank=True, default="", db_default="")
    referencia = models.CharField(max_length=250, blank=True)
    tokens_entrada = models.PositiveIntegerField(default=0)
    tokens_salida = models.PositiveIntegerField(default=0)
    coste_usd = models.DecimalField(max_digits=10, decimal_places=6, null=True)  # Vacío si no se conoce el precio.
    correcta = models.BooleanField(default=False)
    creado = models.DateTimeField(auto_now_add=True)

    objects = DelDespachoQuerySet.as_manager()

    class Meta:
        ordering = ["-creado"]

    @classmethod
    def ultimas_24h(cls, despacho_id):
        return cls.objects.filter(
            despacho_id=despacho_id, creado__gte=timezone.now() - timedelta(days=1)
        ).count()
