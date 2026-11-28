"""Validación y normalización de RUT chileno."""


def calcular_dv(cuerpo: str) -> str:
    suma, mult = 0, 2
    for d in reversed(cuerpo):
        suma += int(d) * mult
        mult = 2 if mult == 7 else mult + 1
    r = 11 - suma % 11
    return {11: "0", 10: "K"}.get(r, str(r))


def limpiar_rut(rut: str) -> str:
    """'12.345.678-5' -> '12345678-5'. Lanza ValueError si el DV no cuadra."""
    r = str(rut).replace(".", "").replace("-", "").replace(" ", "").upper()
    if len(r) < 2 or not r[:-1].isdigit():
        raise ValueError(f"RUT inválido: {rut}")
    cuerpo, dv = r[:-1], r[-1]
    if calcular_dv(cuerpo) != dv:
        raise ValueError(f"RUT inválido (dígito verificador): {rut}")
    return f"{int(cuerpo)}-{dv}"
