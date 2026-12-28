"""Datos de demostración. Todo es inventado: personas, empresas, juzgados y documentos.

Las fechas son relativas al día de la carga para que el panel siempre tenga sentido.
"""

import io
from datetime import time, timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext_noop
from docx import Document as Word
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from ..models import (
    Actuacion,
    Aviso,
    Cliente,
    Despacho,
    Documento,
    Expediente,
    Exportacion,
    Importacion,
    Plazo,
    Usuario,
)
from .archivos import crear_documento
from .ia import marcar_plazos
from .idiomas import guardable, mostrar

NOMBRE = "Alameda Abogados (demostración)"
# Dos despachos separados: sirven para comprobar que ninguno ve nada del otro.
DESPACHOS = {
    NOMBRE: (("demo", "Lucía", "Alameda", Usuario.Rol.ADMIN), ("demo.abogado", "Daniel", "Robles", Usuario.Rol.ABOGADO)),
    "Marín y García (demostración)": (
        ("demo2", "Vicente", "Marín", Usuario.Rol.ADMIN), ("demo2.abogado", "Andrea", "García", Usuario.Rol.ABOGADO),
    ),
}
USUARIOS_FIJOS = {usuario for equipo in DESPACHOS.values() for usuario, *_ in equipo}
MESES = ("enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre").split()
AVISO = "Documento ficticio creado para una demostración. No tiene ningún valor legal."


def en_letra(fecha):
    return f"{fecha.day} de {MESES[fecha.month - 1]} de {fecha.year}"


def _pdf(titulo, parrafos):
    salida = io.BytesIO()
    normal = ParagraphStyle("normal", fontName="Times-Roman", fontSize=11.5, leading=17, spaceAfter=9)
    cabecera = ParagraphStyle("cabecera", fontName="Times-Bold", fontSize=14, leading=19, spaceAfter=16)
    pie = ParagraphStyle("pie", fontName="Times-Italic", fontSize=9, textColor="#666666")
    hoja = SimpleDocTemplate(salida, pagesize=A4, leftMargin=2.5 * cm, rightMargin=2.5 * cm,
                             topMargin=2.5 * cm, bottomMargin=2.5 * cm, title=titulo, author="Demostración")
    hoja.build([Paragraph(titulo, cabecera), *[Paragraph(p, normal) for p in parrafos], Spacer(1, 20), Paragraph(AVISO, pie)])
    return salida.getvalue()


def _word(titulo, parrafos):
    documento = Word()
    documento.add_heading(titulo, 1)
    for parrafo in [*parrafos, AVISO]:
        documento.add_paragraph(parrafo)
    salida = io.BytesIO()
    documento.save(salida)
    return salida.getvalue()


def crear_despacho(contrasena, nombre_despacho=NOMBRE):
    """Crea el despacho y sus dos usuarios, o actualiza su contraseña si ya existen."""
    equipo = DESPACHOS[nombre_despacho]
    # Se busca por su usuario fijo, que no cambia aunque se renombre el despacho.
    despacho = (
        Despacho.objects.filter(es_demo=True, usuarios__username=equipo[0][0]).first()
        or Despacho.objects.create(nombre=nombre_despacho, es_demo=True)
    )
    for usuario, nombre, apellidos, rol in equipo:
        persona, _ = Usuario.objects.get_or_create(username=usuario, defaults={"despacho": despacho})
        persona.despacho, persona.rol, persona.is_active = despacho, rol, True
        persona.first_name, persona.last_name = nombre, apellidos
        if not persona.check_password(contrasena):  # Cambiarla cerraría las sesiones abiertas.
            persona.set_password(contrasena)
        persona.save()
    return despacho


def vaciar(despacho):
    if not despacho.es_demo:
        raise ValueError("Solo se puede vaciar un despacho de demostración.")
    archivos = list(Documento.todos.filter(despacho=despacho).values_list("archivo", flat=True))
    almacen = Documento._meta.get_field("archivo").storage
    # El registro de la IA se conserva: borrarlo permitiría saltarse el límite diario de consultas.
    Importacion.objects.filter(despacho=despacho).delete()
    for modelo in (Documento, Expediente, Cliente):
        modelo.todos.filter(despacho=despacho).delete()
    despacho.festivos.all().delete()
    Aviso.objects.filter(usuario__despacho=despacho).delete()
    Exportacion.objects.filter(despacho=despacho).delete()
    # Quien prueba los avisos deja aquí su dirección.
    despacho.usuarios.update(email="", puede_editar_plazos=True, idioma="es")
    # Los archivos se borran solo si la base de datos ha confirmado los cambios.
    transaction.on_commit(lambda: [almacen.delete(a) for a in archivos])


def restaurar(despacho):
    """Deja uno de los dos despachos de demostración como al principio."""
    segundo = despacho.usuarios.filter(username="demo2").exists()
    (cargar_segundo if segundo else cargar_datos)(despacho)


def preparar(contrasena, reiniciar=False):
    """Crea los despachos de demostración que falten. Con `reiniciar`, los deja todos como al principio."""
    for nombre, equipo in DESPACHOS.items():
        nuevo = not Usuario.objects.filter(username=equipo[0][0]).exists()
        despacho = crear_despacho(contrasena, nombre)
        if nuevo or reiniciar:
            restaurar(despacho)


@transaction.atomic
def cargar_segundo(despacho):
    """Pocos datos y ningún documento: lo justo para ver que son otros."""
    vaciar(despacho)
    hoy = timezone.localdate()
    vicente, andrea = despacho.usuarios.get(username="demo2"), despacho.usuarios.get(username="demo2.abogado")
    J, E = Expediente.Jurisdiccion, Expediente.Estado
    for nombre, apellidos, nif, titulo, jurisdiccion, responsable, plazo, dias, hora in (
        ("Clara", "Montes Rey", "00000007F", "Reclamación por retraso de un vuelo", J.CIVIL, vicente,
         "Enviar la reclamación a la aerolínea", 3, None),
        ("Hugo", "Lara Pino", "00000008P", "Reparto de una herencia", J.CIVIL, andrea, "Reunión con los herederos", 8, time(17, 0)),
        ("Talleres Alborada SL", "", "B00000026", "Reclamación de salarios de un empleado", J.SOCIAL, andrea,
         "Conciliación laboral", 15, time(9, 45)),
    ):
        cliente = Cliente.objects.create(
            despacho=despacho, nombre=nombre, apellidos=apellidos, nif=nif, ciudad="Málaga", rgpd_firmado=True,
            email=f"{nombre.split()[0].lower()}@example.com", telefono="600 000 010",
            tipo=Cliente.Tipo.PERSONA if apellidos else Cliente.Tipo.EMPRESA,
        )
        expediente = Expediente.objects.create(
            despacho=despacho, cliente=cliente, titulo=titulo, jurisdiccion=jurisdiccion, estado=E.TRAMITE,
            fecha_apertura=hoy - timedelta(days=30), responsable=responsable,
        )
        Actuacion.objects.create(
            expediente=expediente, fecha=hoy - timedelta(days=28), tipo=Actuacion.Tipo.REUNION,
            titulo="Primera reunión", autor=responsable,
        )
        Plazo.objects.create(
            expediente=expediente, titulo=plazo, vence=hoy + timedelta(days=dias), hora=hora, creado_por=responsable
        )


@transaction.atomic
def cargar_datos(despacho):
    vaciar(despacho)
    hoy = timezone.localdate()
    hace = lambda dias: hoy - timedelta(days=dias)  # noqa: E731
    lucia = despacho.usuarios.get(username="demo")
    daniel = despacho.usuarios.get(username="demo.abogado")

    def cliente(nombre, apellidos, nif, telefono, ciudad="Sevilla", **extra):
        correo = f"{nombre.split()[0].lower()}@example.com".replace("á", "a").replace("é", "e").replace("í", "i")
        return Cliente.objects.create(
            despacho=despacho, nombre=nombre, apellidos=apellidos, nif=nif, telefono=telefono,
            email=correo, ciudad=ciudad, **{"rgpd_firmado": True, **extra},
        )

    empresa = {"tipo": Cliente.Tipo.EMPRESA}
    elena = cliente("Elena", "Prado Luna", "00000001R", "600 000 001",
                    direccion="Calle Inventada, 12", notas="Prefiere que la llamen por la tarde.")
    marcos = cliente("Marcos", "Vidal Serra", "00000002W", "600 000 002", "Dos Hermanas")
    reformas = cliente("Reformas Girasol SL", "", "B00000000", "600 000 003", "Alcalá de Guadaíra", **empresa,
                       notas="Contacto: Teresa, de administración.")
    amina = cliente("Amina", "Haddad Ruiz", "00000003A", "600 000 004")
    jorge = cliente("Jorge", "Peña Olmo", "00000004G", "600 000 005", "Utrera")
    panaderia = cliente("Panadería La Espiga SL", "", "B00000018", "600 000 006", "Carmona", **empresa)
    cliente("Nuria", "Campos Gil", "00000005M", "600 000 007", estado=Cliente.Estado.POTENCIAL,
            rgpd_firmado=False, notas="Consulta por una herencia. Pendiente de enviarle presupuesto.")
    cliente("Raúl", "Ibáñez Soto", "00000006Y", "600 000 008", estado=Cliente.Estado.INACTIVO)

    E, J = Expediente.Estado, Expediente.Jurisdiccion

    def expediente(de, titulo, jurisdiccion, estado, dias, responsable, **extra):
        return Expediente.objects.create(
            despacho=despacho, cliente=de, titulo=titulo, jurisdiccion=jurisdiccion, estado=estado,
            fecha_apertura=hace(dias), responsable=responsable, **extra,
        )

    # Se crean de más antiguo a más reciente para que la numeración siga el orden real.
    antiguo = expediente(jorge, "Reclamación por vicios ocultos en vehículo", J.CIVIL, E.CERRADO, 420, daniel,
                         organo="Juzgado de Primera Instancia n.º 3 de Utrera", autos="210/2025",
                         parte_contraria="Automóviles Veleta SL")
    divorcio = expediente(marcos, "Divorcio de mutuo acuerdo", J.FAMILIA, E.TRAMITE, 95, daniel,
                          organo="Juzgado de Primera Instancia n.º 2 de Dos Hermanas", autos="318/2026",
                          descripcion="Matrimonio con un hijo menor. Acuerdo sobre custodia compartida.")
    impago = expediente(reformas, "Reclamación de facturas impagadas a Hotel Miralmar", J.CIVIL, E.TRAMITE, 80, lucia,
                        organo="Juzgado de Primera Instancia n.º 7 de Sevilla", autos="1042/2026",
                        parte_contraria="Hotel Miralmar SA", letrado_contrario="Óscar Nieto Bravo",
                        descripcion="Tres facturas de una reforma por un total de 18.450 euros.")
    despido = expediente(elena, "Despido disciplinario en Distribuciones Azahar", J.SOCIAL, E.TRAMITE, 48, lucia,
                         organo="Juzgado de lo Social n.º 4 de Sevilla", autos="655/2026",
                         parte_contraria="Distribuciones Azahar SL", letrado_contrario="Inés Cobo Marín",
                         descripcion="Dependienta desde 2017. Despedida por supuestas faltas de puntualidad. "
                                     "Sostiene que tenía el cambio de turno autorizado.")
    licencia = expediente(panaderia, "Sanción municipal por ruidos del obrador", J.ADMINISTRATIVA, E.ABIERTO, 20, daniel,
                          organo="Ayuntamiento de Carmona", autos="SAN-77/2026",
                          descripcion="Propuesta de sanción de 1.200 euros. El obrador tiene informe acústico favorable.")
    extranjeria = expediente(amina, "Renovación de autorización de residencia", J.ADMINISTRATIVA, E.ABIERTO, 9, lucia,
                             organo="Oficina de Extranjería de Sevilla")

    T = Actuacion.Tipo

    def anotar(en, dias, tipo, titulo, detalle="", autor=lucia):
        Actuacion.objects.create(expediente=en, fecha=hace(dias), tipo=tipo, titulo=titulo, detalle=detalle, autor=autor)

    anotar(antiguo, 60, T.RESOLUCION, "Acuerdo homologado", "La parte contraria devuelve 2.300 euros.", daniel)
    anotar(divorcio, 90, T.REUNION, "Primera reunión con ambas partes", autor=daniel)
    anotar(divorcio, 40, T.ESCRITO, "Presentada la demanda con el convenio regulador", autor=daniel)
    anotar(impago, 78, T.ESCRITO, "Enviado requerimiento de pago", "Sin respuesta.")
    anotar(impago, 50, T.ESCRITO, "Presentada la demanda")
    anotar(impago, 3, T.NOTIFICACION, "Recibido decreto con la contestación de la contraria",
           "Pendiente de confirmar el plazo que fija.")
    anotar(impago, 1, T.LLAMADA, "Oferta del hotel", "Propone pagar la mitad ahora. Falta hablarlo con Teresa.", daniel)
    anotar(divorcio, 1, T.LLAMADA, "Marcos pregunta por la fecha", "Confirmada la ratificación en el juzgado.")
    anotar(despido, 47, T.REUNION, "Primera reunión con Elena", "Aporta la carta de despido y sus últimas nóminas.")
    anotar(despido, 38, T.VISTA, "Conciliación sin acuerdo", "La empresa mantiene los motivos del despido.")
    anotar(despido, 30, T.ESCRITO, "Presentada la demanda por despido",
           "Se pide la improcedencia. Se aportan los mensajes sobre el cambio de turno.")
    anotar(despido, 12, T.RESOLUCION, "Admitida la demanda y señalado el juicio")
    anotar(despido, 2, T.LLAMADA, "Llamada con Elena", "Falta que envíe la nómina de septiembre. Dos compañeras declararán.")
    anotar(licencia, 18, T.REUNION, "Visita al obrador", "Fotos y copia del informe acústico.", daniel)
    anotar(extranjeria, 8, T.LLAMADA, "Lista de documentos enviada a Amina")

    C = Documento.Categoria

    def guardar(de, nombre, categoria, contenido, dias, extension="pdf", en=None, autor=lucia):
        documento, _ = crear_documento(
            archivo=SimpleUploadedFile(f"{nombre}.{extension}", contenido), cliente=de, expediente=en,
            usuario=autor, categoria=categoria,
        )
        fecha = timezone.now() - timedelta(days=dias)
        Documento.objects.filter(pk=documento.pk).update(creado=fecha)
        return documento

    guardar(elena, "Carta de despido", C.PRUEBA, _pdf("DISTRIBUCIONES AZAHAR SL", [
        f"Sevilla, {en_letra(hace(55))}",
        "A la atención de D.ª Elena Prado Luna:",
        f"Le comunicamos la extinción de su contrato por despido disciplinario, con efectos del {en_letra(hace(55))}.",
        "Los hechos que motivan esta decisión son tres retrasos en la entrada al turno de mañana durante el último mes, "
        "que la empresa considera faltas graves de puntualidad.",
        "Tiene a su disposición la liquidación en las oficinas de la empresa.",
        "Fdo.: Departamento de Personal",
    ]), 47, en=despido)
    guardar(elena, "Mensajes sobre el cambio de turno", C.PRUEBA, (
        "Transcripción de mensajes entre Elena Prado y su encargada (ficticia)\n\n"
        "Encargada: Elena, sin problema, esta semana y la que viene puedes entrar a las 10.\n"
        "Elena: Gracias. ¿Hace falta que lo pida por escrito?\n"
        "Encargada: No, queda autorizado por mí. Ya lo apunto en el cuadrante.\n"
    ).encode(), 46, "txt", despido)
    guardar(elena, "Demanda por despido", C.ESCRITO, _word("AL JUZGADO DE LO SOCIAL", [
        "D.ª Elena Prado Luna, asistida por la letrada D.ª Lucía Alameda, formula demanda por despido contra "
        "Distribuciones Azahar SL.",
        "PRIMERO. La trabajadora presta servicios como dependienta desde el 3 de abril de 2017.",
        "SEGUNDO. La empresa alega tres retrasos. El cambio de horario estaba autorizado por la encargada, como "
        "acreditan los mensajes que se aportan.",
        "SUPLICA que se declare la improcedencia del despido con las consecuencias legales correspondientes.",
    ]), 30, "docx", despido)
    juicio = hoy + timedelta(days=34)
    guardar(elena, "Decreto de admisión y señalamiento", C.RESOLUCION, _pdf("JUZGADO DE LO SOCIAL N.º 4 DE SEVILLA", [
        "Autos 655/2026. Despido. Demandante: Elena Prado Luna. Demandada: Distribuciones Azahar SL.",
        f"DECRETO. En Sevilla, a {en_letra(hace(12))}.",
        f"Se admite a trámite la demanda y se señala el acto de conciliación y juicio para el día {en_letra(juicio)}, a las 10:15 horas.",
        "Se advierte a las partes de que deben concurrir con todos los medios de prueba de que intenten valerse.",
    ]), 12, en=despido)

    guardar(reformas, "Facturas pendientes Hotel Miralmar", C.FACTURA, _pdf("REFORMAS GIRASOL SL", [
        "Relación de facturas pendientes de cobro. Cliente: Hotel Miralmar SA.",
        "Factura 2026-031: 6.150,00 euros. Reforma de recepción.",
        "Factura 2026-038: 6.150,00 euros. Reforma de comedor.",
        "Factura 2026-044: 6.150,00 euros. Remates y pintura.",
        "Total pendiente: 18.450,00 euros.",
    ]), 79, en=impago)
    guardar(reformas, "Contrato de obra", C.CONTRATO, _pdf("CONTRATO DE OBRA", [
        "Entre Reformas Girasol SL, como contratista, y Hotel Miralmar SA, como propiedad.",
        "La propiedad abonará cada certificación en los treinta días siguientes a la recepción de la factura.",
        "El retraso en el pago devengará el interés de demora previsto en la ley.",
    ]), 79, en=impago)

    # Documento con el análisis de ejemplo ya hecho: así se ve la función aunque no haya clave de IA.
    cita = ("Dese traslado a la parte actora para que, en el plazo de DIEZ DÍAS, alegue lo que a su derecho "
            "convenga sobre los documentos aportados")
    decreto = guardar(reformas, "Diligencia de ordenación", C.NOTIFICACION, _pdf(
        "JUZGADO DE PRIMERA INSTANCIA N.º 7 DE SEVILLA", [
            "Autos 1042/2026. Juicio ordinario. Demandante: Reformas Girasol SL. Demandada: Hotel Miralmar SA.",
            f"DILIGENCIA DE ORDENACIÓN. En Sevilla, a {en_letra(hace(4))}.",
            "Por presentado el escrito de contestación a la demanda por la representación de Hotel Miralmar SA, "
            "en el que alega defectos en la obra ejecutada, únase a los autos de su razón.",
            f"{cita}.",
            "Notifíquese esta resolución a las partes.",
        ]), 3, en=impago)
    decreto.analisis = {
        "ejemplo": True, "categoria": "notificacion",
        "resumen": "El juzgado une la contestación de Hotel Miralmar, que alega defectos en la obra. "
                   "Da traslado a Reformas Girasol para que haga alegaciones sobre los documentos aportados.",
        "organo": "Juzgado de Primera Instancia n.º 7 de Sevilla", "autos": "1042/2026",
        "fecha_documento": hace(4).isoformat(),
        "personas": ["Reformas Girasol SL (demandante)", "Hotel Miralmar SA (demandada)"],
        "plazos": marcar_plazos([{
            "tramite": "Alegaciones sobre los documentos de la contraria", "cantidad": 10, "unidad": "habiles", "cita": cita,
        }], decreto.texto),
    }
    decreto.analizado_en = timezone.now() - timedelta(days=3)
    decreto.save()

    guardar(marcos, "Convenio regulador", C.CONTRATO, _word("CONVENIO REGULADOR", [
        "Los cónyuges acuerdan la custodia compartida del hijo menor, por semanas alternas.",
        "La vivienda familiar se pondrá a la venta en el plazo de un año.",
        "Cada progenitor asumirá los gastos ordinarios del periodo en que conviva con el menor.",
    ]), 42, "docx", divorcio, daniel)
    guardar(panaderia, "Propuesta de sanción", C.NOTIFICACION, _pdf("AYUNTAMIENTO DE CARMONA", [
        "Expediente sancionador SAN-77/2026. Interesada: Panadería La Espiga SL.",
        f"En Carmona, a {en_letra(hace(6))}.",
        "Se formula propuesta de resolución con una sanción de 1.200 euros por superar los límites de ruido en horario nocturno.",
        "Se concede a la interesada un plazo de QUINCE DÍAS para formular alegaciones y presentar los documentos que estime pertinentes.",
    ]), 5, en=licencia, autor=daniel)
    guardar(panaderia, "Informe acústico del obrador", C.PRUEBA, _pdf("INFORME DE MEDICIÓN ACÚSTICA", [
        "Emplazamiento: obrador de Panadería La Espiga SL, Carmona.",
        "Resultado: 27 decibelios en el dormitorio colindante, medidos entre las 23:00 y la 1:00 horas.",
        "Conclusión: el nivel medido es inferior al límite nocturno aplicado en este informe ficticio.",
    ]), 18, en=licencia, autor=daniel)
    guardar(amina, "Lista de documentos para la renovación", C.OTRO, (
        "Documentos pendientes para la renovación (ejemplo ficticio)\n"
        "- Copia completa del pasaporte\n- Contrato de trabajo\n- Certificado de empadronamiento\n"
    ).encode(), 8, "txt", extranjeria)
    guardar(jorge, "Autorización de representación", C.IDENTIDAD, _pdf("AUTORIZACIÓN", [
        "D. Jorge Peña Olmo autoriza a Alameda Abogados a representarlo en las gestiones de su asunto.",
    ]), 419)

    def plazo(en, titulo, dias, autor=lucia, cumplido=False, explicacion=(), hora=None):
        Plazo.objects.create(
            expediente=en, titulo=titulo, vence=hoy + timedelta(days=dias), hora=hora, creado_por=autor,
            cumplido_en=timezone.now() - timedelta(days=25) if cumplido else None, explicacion=list(explicacion),
        )

    plazo(extranjeria, "Pedir a Amina el certificado de empadronamiento", -1)
    plazo(despido, "Pedir a Elena la nómina de septiembre", 2)
    plazo(divorcio, "Ratificar el convenio en el juzgado", 6, daniel, hora=time(11, 30))
    plazo(despido, "Preparar la prueba del juicio", 20)
    plazo(despido, "Juicio", 34, hora=time(10, 15))
    plazo(despido, "Presentar la demanda por despido", -30, cumplido=True)

    asignado = guardable(gettext_noop("te ha asignado este expediente"))
    anotado = guardable(gettext_noop("ha añadido una anotación"))

    def avisar(a, autor, hecho, en, horas, detalle="", tipo=Aviso.Tipo.CAMBIO, leido=False):
        detalle = guardable(gettext_noop(": «%(que)s»"), que=detalle) if detalle else ""
        mensaje = guardable("%(autor)s %(hecho)s%(detalle)s", autor=str(autor), hecho=hecho, detalle=detalle)
        cuando = timezone.now() - timedelta(hours=horas)
        aviso = Aviso.objects.create(
            usuario=a, autor=autor, tipo=tipo, mensaje=mensaje, texto=mostrar(mensaje), expediente=en,
            leido_en=cuando if leido else None,
        )
        Aviso.objects.filter(pk=aviso.pk).update(creado=cuando, enviado_en=cuando)  # Son ejemplos: no salen por correo.

    avisar(lucia, daniel, asignado, extranjeria, 210, tipo=Aviso.Tipo.ASIGNADO, leido=True)
    avisar(lucia, daniel, anotado, impago, 20, "Oferta del hotel")
    avisar(daniel, lucia, asignado, licencia, 480, tipo=Aviso.Tipo.ASIGNADO, leido=True)
    avisar(daniel, lucia, anotado, divorcio, 26, "Marcos pregunta por la fecha")

    # El orden de «movimiento reciente» debe parecerse al de un despacho real.
    for minutos, reciente in enumerate((despido, impago, licencia, extranjeria, divorcio, antiguo)):
        Expediente.objects.filter(pk=reciente.pk).update(actualizado=timezone.now() - timedelta(hours=20 * minutos))
