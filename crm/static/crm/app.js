// Mejoras pequeñas. Todo funciona también sin JavaScript, salvo la confirmación en ventana.

// Pide confirmación antes de enviar un formulario con data-confirmar.
const dialogo = document.querySelector("#confirmar");
let pendiente = null;
document.addEventListener("submit", (evento) => {
  const formulario = evento.target;
  if (formulario.dataset.confirmar && !formulario.dataset.confirmado) {
    evento.preventDefault();
    pendiente = { formulario, boton: evento.submitter };
    dialogo.querySelector("p").textContent = formulario.dataset.confirmar;
    dialogo.querySelector("[value=si]").textContent = formulario.dataset.boton || "Eliminar";
    dialogo.showModal();
    return;
  }
  // Evita envíos dobles y avisa de que las operaciones lentas están en marcha.
  const boton = evento.submitter;
  if (boton && formulario.method === "post") {
    setTimeout(() => {
      boton.disabled = true;
      if (boton.dataset.espera) boton.textContent = boton.dataset.espera;
    });
  }
});
dialogo?.addEventListener("close", () => {
  if (dialogo.returnValue === "si" && pendiente) {
    pendiente.formulario.dataset.confirmado = "1";
    pendiente.formulario.requestSubmit(pendiente.boton);
  }
  pendiente = null;
});
// Al volver atrás, el navegador puede restaurar la página con los botones bloqueados.
window.addEventListener("pageshow", (evento) => {
  if (evento.persisted) location.reload();
});

// En el móvil el menú se desplaza: deja a la vista el apartado actual.
document.querySelectorAll(".menu [aria-current], .pestanas [aria-current]").forEach((enlace) => {
  const barra = enlace.parentElement;
  barra.scrollLeft = enlace.offsetLeft - barra.clientWidth / 2 + enlace.offsetWidth / 2;
});

// Dos triángulos avisan de que el menú sigue por ese lado y lo desplazan al tocarlos.
const menu = document.querySelector(".menu");
if (menu) {
  const flechas = document.querySelectorAll(".flecha");
  const revisar = () => {
    const resto = menu.scrollWidth - menu.clientWidth;
    flechas.forEach((flecha) => {
      flecha.hidden = flecha.dataset.mover < 0 ? menu.scrollLeft < 4 : menu.scrollLeft > resto - 4;
    });
  };
  flechas.forEach((flecha) => {
    flecha.addEventListener("click", () => {
      menu.scrollBy({ left: flecha.dataset.mover * menu.clientWidth * 0.6, behavior: "smooth" });
    });
  });
  menu.addEventListener("scroll", revisar, { passive: true });
  new ResizeObserver(revisar).observe(menu);
  document.fonts?.ready.then(revisar);
}

// La campanita pide lo último al abrirse. Sin JavaScript queda el enlace a la página de avisos.
document.querySelector("[data-cargar]")?.addEventListener("toggle", async (evento) => {
  const campana = evento.currentTarget;
  if (!campana.open) return;
  const respuesta = await fetch(campana.dataset.cargar).catch(() => null);
  if (respuesta?.ok && !respuesta.redirected) campana.querySelector("div").innerHTML = await respuesta.text();
});
// Los desplegables de la cabecera se cierran al pulsar fuera o con Escape.
const cerrarMenus = (salvo) => {
  document.querySelectorAll(".persona[open]").forEach((menuAbierto) => {
    if (menuAbierto !== salvo) menuAbierto.open = false;
  });
};
document.addEventListener("click", (evento) => cerrarMenus(evento.target.closest(".persona")));
document.addEventListener("keydown", (evento) => evento.key === "Escape" && cerrarMenus(null));

// Los desplegables con data-enviar aplican el cambio sin pulsar «Filtrar».
document.querySelectorAll("select[data-enviar]").forEach((campo) => {
  campo.addEventListener("change", () => campo.form.requestSubmit());
});

// La tecla «/» lleva al buscador, como en otras aplicaciones.
document.addEventListener("keydown", (evento) => {
  if (evento.key === "/" && !evento.target.closest("input, textarea, select")) {
    evento.preventDefault();
    document.querySelector("#buscador")?.focus();
  }
});

// Avisa del tamaño antes de subir, para no esperar a que lo rechace el servidor.
document.querySelectorAll("input[type=file][data-max-mb]").forEach((campo) => {
  campo.addEventListener("change", () => {
    const maximo = Number(campo.dataset.maxMb);
    const total = [...campo.files].reduce((suma, archivo) => suma + archivo.size, 0);
    campo.setCustomValidity(
      total > maximo * 1024 * 1024 ? `Entre todos superan el máximo de ${maximo} MB. Súbelos en varias veces.` : ""
    );
    campo.reportValidity();
  });
});

// «Abrir en mi correo» lleva lo que hay escrito ahora, aunque no se haya guardado.
document.querySelector("[data-correo]")?.addEventListener("click", (evento) => {
  const { asunto, cuerpo } = document.querySelector("#borrador").elements;
  const texto = encodeURIComponent(cuerpo.value.replace(/\r?\n/g, "\r\n"));
  evento.currentTarget.href =
    `mailto:${evento.currentTarget.dataset.correo}?subject=${encodeURIComponent(asunto.value)}&body=${texto}`;
});
