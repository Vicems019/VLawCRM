// Mejoras pequeñas. Todo funciona también sin JavaScript, salvo la confirmación en ventana.

// Pide confirmación antes de enviar si hay un data-confirmar.
const dialogo = document.querySelector("#confirmar");
const eliminar = dialogo?.querySelector("[value=si]").textContent; // Los textos llegan ya traducidos en la página.
let pendiente = null;
document.addEventListener("submit", (evento) => {
  const formulario = evento.target;
  // La pregunta puede estar en el formulario entero o solo en uno de sus botones.
  const pregunta = evento.submitter?.dataset.confirmar ? evento.submitter : formulario;
  if (pregunta.dataset.confirmar && !formulario.dataset.confirmado) {
    evento.preventDefault();
    pendiente = { formulario, boton: evento.submitter };
    dialogo.querySelector("p").textContent = pregunta.dataset.confirmar;
    dialogo.querySelector("[value=si]").textContent = pregunta.dataset.boton || eliminar;
    dialogo.showModal();
    return;
  }
  // Evita envíos dobles y avisa de que las operaciones lentas están en marcha.
  const boton = evento.submitter;
  if (boton && formulario.method === "post" && !("descarga" in formulario.dataset)) {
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
    campo.setCustomValidity(total > maximo * 1024 * 1024 ? campo.dataset.maxTexto : "");
    campo.reportValidity();
  });
});

// Listas con casillas: buscar sin perder lo marcado, marcar lo que se ve y contar.
const buscarEnLista = document.querySelector("[data-filtra]");
if (buscarEnLista) {
  const filas = [...document.querySelectorAll(`${buscarEnLista.dataset.filtra} li`)];
  const casillas = filas.map((fila) => fila.querySelector("input"));
  const todos = document.querySelector("[data-todos]");
  const cuenta = document.querySelector("[data-cuenta]");
  const etiqueta = todos.nextElementSibling;
  const marcarTodo = etiqueta.textContent;
  const plano = (texto) => texto.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
  const textos = filas.map((fila) => plano(fila.textContent));
  const contar = () => {
    const marcadas = casillas.filter((casilla) => casilla.checked).length;
    cuenta.textContent = cuenta.dataset.cuenta.replace("MARCADOS", marcadas).replace("TOTAL", filas.length);
    const visibles = casillas.filter((_, i) => !filas[i].hidden);
    todos.checked = visibles.length > 0 && visibles.every((casilla) => casilla.checked);
  };
  buscarEnLista.addEventListener("input", () => {
    const buscado = plano(buscarEnLista.value.trim());
    filas.forEach((fila, i) => (fila.hidden = !textos[i].includes(buscado)));
    // Con una búsqueda puesta solo se marcan los encontrados, y el texto lo dice.
    etiqueta.textContent = buscado ? buscarEnLista.dataset.encontrados : marcarTodo;
    contar();
  });
  buscarEnLista.addEventListener("keydown", (evento) => evento.key === "Enter" && evento.preventDefault());
  todos.addEventListener("change", () => {
    casillas.forEach((casilla, i) => {
      if (!filas[i].hidden) casilla.checked = todos.checked;
    });
    contar();
  });
  casillas.forEach((casilla) => casilla.addEventListener("change", contar));
  contar();
}
