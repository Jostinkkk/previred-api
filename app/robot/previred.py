"""Robot real de Previred con Playwright.

Los selectores salen de grabar el recorrido a mano con:

    playwright codegen https://www.previred.com

Los que siguen en "TODO" faltan por grabar; el robot avisa cuáles si se usan.
Si Previred cambia su página, solo se tocan los SELECTORES; el resto de la API
no se entera. Lo aprendido del portal está en el README ("Cómo es el portal").
"""
import time
from pathlib import Path

from playwright.sync_api import Error as PWError
from playwright.sync_api import TimeoutError as PWTimeout
from playwright.sync_api import sync_playwright

from .. import config
from .base import ErrorLogin, ErrorRobot, RobotBase

URL_INICIO = "https://www.previred.com/"
URL_PDF = "**/CtrlPdf*"  # servlet que genera los PDF (planillas y certificados)

# Cada selector recibe la página y devuelve un Locator. "TODO" = falta grabarlo.
SELECTORES = {
    # --- Login (se entra con el RUT de la persona, no el de la empresa) ---
    "ir_a_login": lambda p: p.get_by_role("link", name="Ingresar Aquí"),
    "input_rut": lambda p: p.get_by_role("textbox", name="Ingrese su RUT"),
    "input_clave": lambda p: p.get_by_role("textbox", name="Escriba su contraseña"),
    "boton_entrar": lambda p: p.get_by_role("button", name="INGRESAR"),
    # Tras el login Previred pregunta el perfil con tarjetas (<li class="modulo">). Que aparezca = login correcto.
    # "Ingresar" es un <span> que solo se ve al pasar el mouse por la tarjeta, no un botón.
    "perfil_empresa": lambda p: p.locator("li#empresa"),
    "perfil_ingresar": lambda p: p.locator("li#empresa").get_by_text("Ingresar", exact=True),
    # "Administrador de Empresas": aparece si el usuario tiene más de una empresa. Cada fila tiene
    # <button class="ingresar" id="empresa#76111111#00#true"> y también un botón Eliminar: no tocarlo.
    "empresas_ingresar": lambda p: p.locator("button.ingresar[id^='empresa#']"),
    # Página de error con "REINTENTAR": la usan tanto la clave mala como la caída del portal.
    "login_error": lambda p: p.get_by_role("link", name="REINTENTAR"),
    "clave_incorrecta": lambda p: p.get_by_text("USUARIO O CLAVE INCORRECTA"),
    # --- Menú ---
    "menu_remuneraciones": lambda p: p.get_by_text("Remuneraciones", exact=True),
    "menu_imprimir_documentos": lambda p: p.get_by_role("link", name="Imprimir Documentos"),
    # --- Planillas pagadas ---
    "menu_planillas_pagadas": "TODO",
    "select_periodo": "TODO",
    "boton_buscar": "TODO",
    "boton_descargar": "TODO",
    # --- Certificado de cotizaciones por trabajador ---
    "menu_certificados": lambda p: p.get_by_text("Certificados de Cotizaciones"),
    "tipo_consulta": lambda p: p.locator("#seleccion_certificado"),  # "1" = búsqueda por trabajador
    "input_rut_trabajador": lambda p: p.locator("#web_rut2"),
    "agregar_rut": lambda p: p.get_by_text("Agregar RUT"),
    "lista_ruts": lambda p: p.locator("#web_ruts"),  # opciones con value = RUT sin DV
    "quitar_rut": lambda p: p.get_by_text("Quitar RUT"),
    "mes_desde": lambda p: p.locator("#web_mesR0"),  # values "01".."12"
    "mes_hasta": lambda p: p.locator("#web_mesR1"),
    "anio_desde": lambda p: p.locator("#web_anoR0"),  # values "2024", "2025"...
    "anio_hasta": lambda p: p.locator("#web_anoR1"),
    "boton_imprimir_certificado": lambda p: p.get_by_role("button", name="Imprimir Certificado"),
}

TIMEOUT_MS = 30_000
# Tras una respuesta de CtrlPdf que no es PDF, cuánto esperar otra antes de darla por error.
ESPERA_TRAS_ERROR_MS = 10_000


class RobotPrevired(RobotBase):
    def _revisar_selectores(self, *claves: str) -> None:
        faltan = [c for c in claves if SELECTORES.get(c, "TODO") == "TODO"]
        if faltan:
            raise ErrorRobot(
                "Faltan selectores en app/robot/previred.py: " + ", ".join(faltan)
                + ". Grábalos con: playwright codegen https://www.previred.com"
            )

    def _loc(self, clave: str):
        return SELECTORES[clave](self.page)

    def _captura_error(self, nombre: str) -> None:
        """Guarda captura de pantalla y HTML de la página para depurar cuando algo falla."""
        try:
            self.page.screenshot(path=str(self.carpeta / f"error_{nombre}.png"), full_page=True)
            (self.carpeta / f"error_{nombre}.html").write_text(self.page.content(), encoding="utf-8")
        except Exception:
            pass

    def login(self) -> None:
        self._pw = sync_playwright().start()
        self.browser = self._pw.chromium.launch(headless=config.HEADLESS)
        self.context = self.browser.new_context(accept_downloads=True, locale="es-CL")
        self.page = self.context.new_page()
        self.page.set_default_timeout(TIMEOUT_MS)
        try:
            self.page.goto(URL_INICIO)
            self._loc("ir_a_login").click()
            self._loc("input_rut").fill(self.rut.replace("-", ""))
            self._loc("input_clave").fill(self.clave)
            self._loc("boton_entrar").click()
            ok, err = self._loc("perfil_empresa"), self._loc("login_error")
            ok.or_(err).first.wait_for()
            if err.count() and err.first.is_visible():
                if self._loc("clave_incorrecta").count():
                    raise ErrorLogin("Previred rechazó el RUT o la clave")
                self._captura_error("login")  # otra página de error (ej. "no lo podemos Atender")
                raise ErrorRobot("Previred mostró una página de error al entrar (se puede reintentar)")
            ok.hover()
            self._loc("perfil_ingresar").click()
            menu, empresas = self._loc("menu_remuneraciones"), self._loc("empresas_ingresar")
            menu.or_(empresas).first.wait_for()
            if not menu.is_visible():
                self._elegir_empresa()
                menu.wait_for()
        except (ErrorLogin, ErrorRobot):
            self.cerrar()
            raise
        except (PWTimeout, PWError) as e:
            self._captura_error("login")
            self.cerrar()
            raise ErrorRobot(f"No se pudo completar el login: {e}") from e

    def _elegir_empresa(self) -> None:
        """Pantalla "Administrador de Empresas": entra a la fila de self.rut_empresa."""
        botones = self._loc("empresas_ingresar")
        # id = "empresa#<RUT sin DV>#00#true"
        disponibles = {b.get_attribute("id").split("#")[1]: b for b in botones.all()}
        if self.rut_empresa:
            boton = disponibles.get(self.rut_empresa.split("-")[0])
        else:
            boton = next(iter(disponibles.values())) if len(disponibles) == 1 else None
        if boton is None:
            lista = ", ".join(sorted(disponibles)) or "ninguna"
            pedida = f"La empresa {self.rut_empresa} no está" if self.rut_empresa else "Hay varias empresas"
            raise ErrorRobot(f"{pedida} en esta cuenta de Previred. Empresas disponibles (RUT sin DV): {lista}. "
                             "Indica rut_empresa al crear la conexión.")
        boton.click()

    def cerrar(self) -> None:
        for attr in ("context", "browser"):
            obj = getattr(self, attr, None)
            if obj:
                try:
                    obj.close()
                except Exception:
                    pass
        if getattr(self, "_pw", None):
            self._pw.stop()
            self._pw = None

    def _ir_a_imprimir(self, menu: str) -> None:
        self._loc("menu_remuneraciones").click()
        self._loc("menu_imprimir_documentos").click()
        self._loc(menu).click()

    def _capturar_pdf(self, boton, nombre: str) -> Path:
        """Previred no descarga los PDF: el botón hace un POST a CtrlPdf y lo muestra en una
        ventana emergente. Si esa URL se vuelve a pedir (botón descargar del visor = GET),
        Previred responde una página de error. Por eso guardamos la respuesta del POST original."""
        # El clic puede generar varias peticiones a CtrlPdf (en el portal real la primera responde
        # solo el texto "/CtrlPdf"). Se guardan todas y se espera la que trae el PDF.
        respuestas: list[dict] = []

        def interceptar(route):
            resp = route.fetch()  # mismo método, formulario y cookies que el clic
            req = route.request
            respuestas.append({"metodo": req.method, "url": req.url, "estado": resp.status,
                               "tipo": resp.headers.get("content-type", ""), "cuerpo": resp.body()})
            route.fulfill(response=resp)  # la ventana igual lo muestra (útil con HEADLESS=false)

        def pdf():
            return next((r["cuerpo"] for r in respuestas if r["cuerpo"].startswith(b"%PDF")), None)

        self.context.route(URL_PDF, interceptar)
        try:
            boton.click()
            limite = time.monotonic() + TIMEOUT_MS * 2 / 1000
            ultima, vistas = time.monotonic(), 0
            while pdf() is None and time.monotonic() < limite:
                if len(respuestas) != vistas:
                    ultima, vistas = time.monotonic(), len(respuestas)
                elif respuestas and time.monotonic() - ultima > ESPERA_TRAS_ERROR_MS / 1000:
                    break  # llegó algo que no es PDF y no vino nada más
                self.page.wait_for_timeout(200)  # deja correr los eventos de Playwright
        finally:
            self.context.unroute(URL_PDF, interceptar)
            for p in self.context.pages:
                if p != self.page:
                    p.close()
        datos = pdf()
        if datos is None:
            stem = Path(nombre).stem
            error = self.carpeta / f"error_{stem}.htm"
            error.write_bytes(respuestas[-1]["cuerpo"] if respuestas else b"")
            (self.carpeta / f"error_{stem}_peticiones.txt").write_text("\n".join(
                f'{r["metodo"]} {r["url"]} -> {r["estado"]} {r["tipo"]} ({len(r["cuerpo"])} bytes)'
                for r in respuestas) or "Ninguna petición a CtrlPdf", encoding="utf-8")
            raise ErrorRobot(f"Previred no entregó el PDF ({nombre}); respondió una página de error: {error.name}")
        destino = self.carpeta / nombre
        destino.write_bytes(datos)
        return destino

    def planilla_pagada(self, periodo: str) -> list[Path]:
        self._revisar_selectores("menu_planillas_pagadas", "select_periodo", "boton_buscar", "boton_descargar")
        anio, mes = periodo.split("-")
        try:
            self._ir_a_imprimir("menu_planillas_pagadas")
            # TODO: ajustar al formato real del selector de período (puede ser 2 selects: mes y año)
            self._loc("select_periodo").select_option(f"{mes}/{anio}")
            self._loc("boton_buscar").click()
            return [self._capturar_pdf(self._loc("boton_descargar"), f"planilla_{periodo}.pdf")]
        except (PWTimeout, PWError) as e:
            self._captura_error(f"planilla_{periodo}")
            raise ErrorRobot(f"Falló la descarga de la planilla {periodo}: {e}") from e

    def certificado_trabajador(self, rut_trabajador: str, periodo: str, hasta: str | None = None) -> list[Path]:
        """Un PDF por trabajador, del mes `periodo` al mes `hasta` (o solo `periodo`)."""
        self._revisar_selectores("anio_desde", "anio_hasta")
        anio, mes = periodo.split("-")
        anio_h, mes_h = (hasta or periodo).split("-")
        try:
            if not self._loc("input_rut_trabajador").is_visible():  # entre RUT se queda en el formulario
                self._ir_a_imprimir("menu_certificados")
                self._loc("tipo_consulta").select_option("1")
            # El formulario acepta varios RUT en una lista; la dejamos solo con este.
            lista = self._loc("lista_ruts")
            for valor in lista.locator("option").evaluate_all("os => os.map(o => o.value)"):
                lista.select_option(valor)
                self._loc("quitar_rut").click()
            self._loc("input_rut_trabajador").fill(rut_trabajador.replace("-", ""))
            self._loc("agregar_rut").click()
            self._loc("mes_desde").select_option(mes)
            self._loc("anio_desde").select_option(anio)
            self._loc("mes_hasta").select_option(mes_h)
            self._loc("anio_hasta").select_option(anio_h)
            nombre = f"certificado_{rut_trabajador}_{self._nombre_periodo(periodo, hasta)}.pdf"
            return [self._capturar_pdf(self._loc("boton_imprimir_certificado"), nombre)]
        except (PWTimeout, PWError) as e:
            self._captura_error(f"cert_{rut_trabajador}")
            raise ErrorRobot(f"Falló el certificado de {rut_trabajador}: {e}") from e
