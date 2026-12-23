"""Validación de NIF, NIE y CIF españoles."""

import re

LETRAS = "TRWAGMYFPDXBNJZSQVHLCKE"


def limpiar_nif(valor):
    return re.sub(r"[\s.\-/]", "", str(valor or "")).upper()


def nif_valido(valor):
    nif = limpiar_nif(valor)
    if re.fullmatch(r"\d{8}[A-Z]", nif):
        return LETRAS[int(nif[:8]) % 23] == nif[8]
    if re.fullmatch(r"[XYZ]\d{7}[A-Z]", nif):
        return LETRAS[int(str("XYZ".index(nif[0])) + nif[1:8]) % 23] == nif[8]
    if re.fullmatch(r"[ABCDEFGHJNPQRSUVW]\d{7}[0-9A-J]", nif):
        digitos = [int(d) for d in nif[1:8]]
        impares = sum(sum(divmod(d * 2, 10)) for d in digitos[0::2])
        control = (10 - (sum(digitos[1::2]) + impares) % 10) % 10
        letra = "JABCDEFGHI"[control]
        if nif[0] in "PQRSNW":
            return nif[8] == letra
        if nif[0] in "ABEH":
            return nif[8] == str(control)
        return nif[8] in (letra, str(control))
    return False
