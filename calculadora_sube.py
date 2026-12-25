import calendar
import json
import threading
import tkinter as tk
from datetime import date, datetime, timedelta
from pathlib import Path
from tkinter import messagebox, ttk
from urllib.error import URLError
from urllib.request import Request, urlopen

# Reemplazá esta URL por tu propio Gist / archivo RAW en GitHub cuando quieras sincronizar en línea
TARIFAS_URL = "https://raw.githubusercontent.com/walkeriorus/reserva_mensual_sube/refs/heads/main/Datos/tarifas.json"

CACHE_FILE = Path(__file__).with_name("tarifas_cache.json")

DEFAULT_DATA = {
    "meta": {
        "origen": "Por defecto (local)",
        "ultima_actualizacion": "Sin sincronizar",
    },
    "parametros": {
        "dias_por_semana": 6,
        "modo_alcance": "completo",  # "completo", "restantes", "manual" o "cobro"
        "dias_manuales": 12,
        "dia_cobro": 5,
        "incluir_hoy": True,
        "incluir_dia_cobro": False,
        "modo": "fijo",  # "fijo" o "tramos"
        "monto_diario_fijo": 8000.0,
        "porcentaje_reserva": 10.0,
        "saldo_actual": 0.0,
    },
    "tarifas": {
        "colectivo": 500.0,
        "tren": 300.0,
        "subte": 800.0,
        "viajes_colectivo_dia": 2,
        "viajes_tren_dia": 2,
        "viajes_subte_dia": 2,
    },
}

MESES_ES = [
    "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
    "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre",
]


def contar_dias_laborales_mes(anio: int, mes: int, dias_por_semana: int = 6) -> int:
    """Cuenta días de lunes a sábado (si dias_por_semana=6) sin descontar feriados."""
    cal = calendar.monthcalendar(anio, mes)
    total = 0
    limite = max(1, min(7, dias_por_semana))
    for semana in cal:
        for idx in range(limite):
            if semana[idx] != 0:
                total += 1
    return total


def contar_dias_restantes_mes(
    anio: int,
    mes: int,
    dias_por_semana: int = 6,
    incluir_hoy: bool = True,
    hoy: date | None = None,
) -> int:
    """Cuenta días restantes del mes elegido según dias_por_semana y si se incluye hoy."""
    hoy = hoy or date.today()
    limite = max(1, min(7, dias_por_semana))

    if (anio, mes) < (hoy.year, hoy.month):
        return 0
    if (anio, mes) > (hoy.year, hoy.month):
        return contar_dias_laborales_mes(anio, mes, limite)

    inicio = hoy if incluir_hoy else (hoy + timedelta(days=1))
    ultimo_dia = calendar.monthrange(anio, mes)[1]
    if inicio.month != mes or inicio.year != anio or inicio.day > ultimo_dia:
        return 0

    total = 0
    actual = inicio
    while actual.month == mes and actual.year == anio:
        if actual.weekday() < limite:
            total += 1
        actual += timedelta(days=1)
    return total


def contar_dias_hasta_cobro(
    anio: int,
    mes: int,
    dias_por_semana: int = 6,
    dia_cobro: int = 5,
    incluir_hoy: bool = True,
    incluir_dia_cobro: bool = False,
    hoy: date | None = None,
) -> tuple[int, int, int, date | None]:
    """
    Calcula días desde el inicio del período elegido hasta el próximo cobro del mes siguiente.
    Retorna: (total_dias, dias_mes_actual, dias_puente, fecha_fin)
    """
    hoy = hoy or date.today()
    limite = max(1, min(7, dias_por_semana))
    dia_cobro = max(1, min(31, dia_cobro))

    if (anio, mes) < (hoy.year, hoy.month):
        return 0, 0, 0, None

    if (anio, mes) == (hoy.year, hoy.month):
        inicio = hoy if incluir_hoy else (hoy + timedelta(days=1))
    else:
        inicio = date(anio, mes, 1)

    if mes == 12:
        prox_anio, prox_mes = anio + 1, 1
    else:
        prox_anio, prox_mes = anio, mes + 1

    ultimo_dia_prox = calendar.monthrange(prox_anio, prox_mes)[1]
    fecha_cobro = date(prox_anio, prox_mes, min(dia_cobro, ultimo_dia_prox))
    fecha_fin = fecha_cobro if incluir_dia_cobro else (fecha_cobro - timedelta(days=1))

    if inicio > fecha_fin:
        return 0, 0, 0, fecha_fin

    dias_mes_actual = 0
    dias_puente = 0
    actual = inicio
    while actual <= fecha_fin:
        if actual.weekday() < limite:
            if actual.year == anio and actual.month == mes:
                dias_mes_actual += 1
            else:
                dias_puente += 1
        actual += timedelta(days=1)

    return dias_mes_actual + dias_puente, dias_mes_actual, dias_puente, fecha_fin


def cargar_cache() -> dict:
    if CACHE_FILE.exists():
        try:
            with CACHE_FILE.open("r", encoding="utf-8") as f:
                data = json.load(f)
            merged = json.loads(json.dumps(DEFAULT_DATA))
            for seccion in ("meta", "parametros", "tarifas"):
                if isinstance(data.get(seccion), dict):
                    merged[seccion].update(data[seccion])
            return merged
        except (OSError, json.JSONDecodeError):
            pass
    return json.loads(json.dumps(DEFAULT_DATA))


def guardar_cache(data: dict) -> None:
    with CACHE_FILE.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


class CalculadoraSubeApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Calculadora Mensual SUBE")
        self.resizable(False, False)
        self.configure(padx=12, pady=10)

        self.data = cargar_cache()
        self._construir_variables()
        self._construir_menu()
        self._construir_ui()
        self._actualizar_estado_alcance()
        self._actualizar_estado_modo()
        self.recalcular()

    def _construir_variables(self) -> None:
        hoy = datetime.now()
        p = self.data["parametros"]
        t = self.data["tarifas"]

        self.var_mes = tk.StringVar(value=MESES_ES[hoy.month - 1])
        self.var_anio = tk.StringVar(value=str(hoy.year))
        self.var_dias_sem = tk.StringVar(value=str(p["dias_por_semana"]))

        modo_alcance = p.get("modo_alcance", "completo")
        if modo_alcance not in ("completo", "restantes", "manual", "cobro"):
            modo_alcance = "completo"
        self.var_modo_alcance = tk.StringVar(value=modo_alcance)
        self.var_dias_manuales = tk.StringVar(value=str(p.get("dias_manuales", 12)))
        self.var_dia_cobro = tk.StringVar(value=str(p.get("dia_cobro", 5)))
        self.var_incluir_hoy = tk.BooleanVar(value=bool(p.get("incluir_hoy", True)))
        self.var_incluir_dia_cobro = tk.BooleanVar(value=bool(p.get("incluir_dia_cobro", False)))

        self.var_modo = tk.StringVar(value=p["modo"])
        self.var_monto_fijo = tk.StringVar(value=f'{p["monto_diario_fijo"]:.0f}')
        self.var_reserva_pct = tk.StringVar(value=f'{p["porcentaje_reserva"]:.0f}')
        self.var_saldo_actual = tk.StringVar(value=f'{p["saldo_actual"]:.0f}')

        self.var_col = tk.StringVar(value=f'{t["colectivo"]:.0f}')
        self.var_tren = tk.StringVar(value=f'{t["tren"]:.0f}')
        self.var_subte = tk.StringVar(value=f'{t["subte"]:.0f}')
        self.var_col_viajes = tk.StringVar(value=str(t["viajes_colectivo_dia"]))
        self.var_tren_viajes = tk.StringVar(value=str(t["viajes_tren_dia"]))
        self.var_subte_viajes = tk.StringVar(value=str(t["viajes_subte_dia"]))

        self.var_estado = tk.StringVar(
            value=f'{self.data["meta"]["origen"]} | Última act.: {self.data["meta"]["ultima_actualizacion"]}'
        )

        # Variables de salida
        self.var_label_dias = tk.StringVar(value="Días a viajar (mes completo):")
        self.var_res_dias = tk.StringVar(value="-")
        self.var_res_desglose = tk.StringVar(value="-")
        self.var_res_diario = tk.StringVar(value="-")
        self.var_res_base = tk.StringVar(value="-")
        self.var_res_colchon = tk.StringVar(value="-")
        self.var_res_total = tk.StringVar(value="-")
        self.var_res_cargar = tk.StringVar(value="-")

        for v in (
            self.var_mes, self.var_anio, self.var_dias_sem,
            self.var_modo_alcance, self.var_dias_manuales, self.var_dia_cobro,
            self.var_incluir_hoy, self.var_incluir_dia_cobro,
            self.var_modo, self.var_monto_fijo, self.var_reserva_pct, self.var_saldo_actual,
            self.var_col, self.var_tren, self.var_subte,
            self.var_col_viajes, self.var_tren_viajes, self.var_subte_viajes,
        ):
            v.trace_add("write", lambda *_: self.recalcular())

    def _construir_menu(self) -> None:
        barra_menu = tk.Menu(self)

        menu_archivo = tk.Menu(barra_menu, tearoff=0)
        menu_archivo.add_command(label="Guardar configuración local", command=self.guardar_manual)
        menu_archivo.add_command(label="Actualizar tarifas desde internet", command=self.actualizar_tarifas_async)
        menu_archivo.add_separator()
        menu_archivo.add_command(label="Salir", command=self.destroy)
        barra_menu.add_cascade(label="Archivo", menu=menu_archivo)

        menu_ayuda = tk.Menu(barra_menu, tearoff=0)
        menu_ayuda.add_command(label="Cómo usar la aplicación", command=self.mostrar_ayuda)
        menu_ayuda.add_separator()
        menu_ayuda.add_command(label="Acerca de", command=self.mostrar_acerca_de)
        barra_menu.add_cascade(label="Ayuda", menu=menu_ayuda)

        self.config(menu=barra_menu)

    def _construir_ui(self) -> None:
        # Barra de estado superior
        frame_estado = ttk.Frame(self)
        frame_estado.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(frame_estado, textvariable=self.var_estado, foreground="#444444").pack(side="left")
        ttk.Button(frame_estado, text="Actualizar tarifas", command=self.actualizar_tarifas_async).pack(side="right")

        # Parámetros del mes
        lf_mes = ttk.LabelFrame(self, text="Período y asistencia", padding=10)
        lf_mes.grid(row=1, column=0, sticky="ew", pady=(0, 8))

        ttk.Label(lf_mes, text="Mes:").grid(row=0, column=0, sticky="w", padx=(0, 6))
        cb_mes = ttk.Combobox(lf_mes, textvariable=self.var_mes, values=MESES_ES, state="readonly", width=12)
        cb_mes.grid(row=0, column=1, padx=(0, 14))

        ttk.Label(lf_mes, text="Año:").grid(row=0, column=2, sticky="w", padx=(0, 6))
        ttk.Entry(lf_mes, textvariable=self.var_anio, width=7).grid(row=0, column=3, padx=(0, 14))

        ttk.Label(lf_mes, text="Días/semana:").grid(row=0, column=4, sticky="w", padx=(0, 6))
        ttk.Spinbox(lf_mes, from_=1, to=7, textvariable=self.var_dias_sem, width=4).grid(row=0, column=5)

        # Fila 1: alcance completo / restantes / manuales
        frame_alcance_1 = ttk.Frame(lf_mes)
        frame_alcance_1.grid(row=1, column=0, columnspan=6, sticky="ew", pady=(8, 0))

        ttk.Radiobutton(
            frame_alcance_1, text="Mes completo", variable=self.var_modo_alcance,
            value="completo", command=self._actualizar_estado_alcance
        ).grid(row=0, column=0, sticky="w", padx=(0, 10))

        ttk.Radiobutton(
            frame_alcance_1, text="Días restantes", variable=self.var_modo_alcance,
            value="restantes", command=self._actualizar_estado_alcance
        ).grid(row=0, column=1, sticky="w", padx=(0, 10))

        ttk.Radiobutton(
            frame_alcance_1, text="Días manuales", variable=self.var_modo_alcance,
            value="manual", command=self._actualizar_estado_alcance
        ).grid(row=0, column=2, sticky="w", padx=(0, 6))

        self.spin_manual = ttk.Spinbox(
            frame_alcance_1, from_=0, to=90, textvariable=self.var_dias_manuales, width=5
        )
        self.spin_manual.grid(row=0, column=3, padx=(0, 14))

        self.chk_viajas_hoy = ttk.Checkbutton(
            frame_alcance_1, text="Viajas hoy?", variable=self.var_incluir_hoy
        )
        self.chk_viajas_hoy.grid(row=0, column=4, sticky="w")

        # Fila 2: hasta próximo cobro
        frame_alcance_2 = ttk.Frame(lf_mes)
        frame_alcance_2.grid(row=2, column=0, columnspan=6, sticky="ew", pady=(6, 0))

        ttk.Radiobutton(
            frame_alcance_2, text="Hasta próximo cobro", variable=self.var_modo_alcance,
            value="cobro", command=self._actualizar_estado_alcance
        ).grid(row=0, column=0, sticky="w", padx=(0, 8))

        ttk.Label(frame_alcance_2, text="Día cobro:").grid(row=0, column=1, sticky="w", padx=(0, 4))
        self.spin_cobro = ttk.Spinbox(
            frame_alcance_2, from_=1, to=31, textvariable=self.var_dia_cobro, width=4
        )
        self.spin_cobro.grid(row=0, column=2, padx=(0, 14))

        self.chk_dia_cobro = ttk.Checkbutton(
            frame_alcance_2, text="Incl. día cobro", variable=self.var_incluir_dia_cobro
        )
        self.chk_dia_cobro.grid(row=0, column=3, sticky="w")

        # Modo de cálculo diario
        lf_modo = ttk.LabelFrame(self, text="Cálculo diario", padding=10)
        lf_modo.grid(row=2, column=0, sticky="ew", pady=(0, 8))

        rb_fijo = ttk.Radiobutton(
            lf_modo, text="Monto diario fijo ($)", variable=self.var_modo,
            value="fijo", command=self._actualizar_estado_modo
        )
        rb_fijo.grid(row=0, column=0, sticky="w", padx=(0, 10))
        self.entry_fijo = ttk.Entry(lf_modo, textvariable=self.var_monto_fijo, width=12)
        self.entry_fijo.grid(row=0, column=1, sticky="w")

        rb_tramos = ttk.Radiobutton(
            lf_modo, text="Por tramos (Colectivo + Tren + Subte)", variable=self.var_modo,
            value="tramos", command=self._actualizar_estado_modo
        )
        rb_tramos.grid(row=1, column=0, columnspan=2, sticky="w", pady=(8, 4))

        self.frame_tramos = ttk.Frame(lf_modo)
        self.frame_tramos.grid(row=2, column=0, columnspan=2, sticky="ew", padx=(18, 0))

        ttk.Label(self.frame_tramos, text="Transporte").grid(row=0, column=0, sticky="w", padx=(0, 10))
        ttk.Label(self.frame_tramos, text="Tarifa ($)").grid(row=0, column=1, padx=(0, 10))
        ttk.Label(self.frame_tramos, text="Viajes/día").grid(row=0, column=2)

        self.widgets_tramos = []
        filas = [
            ("Colectivo", self.var_col, self.var_col_viajes),
            ("Tren", self.var_tren, self.var_tren_viajes),
            ("Subte", self.var_subte, self.var_subte_viajes),
        ]
        for i, (nombre, v_tar, v_via) in enumerate(filas, start=1):
            ttk.Label(self.frame_tramos, text=nombre).grid(row=i, column=0, sticky="w", pady=2)
            e1 = ttk.Entry(self.frame_tramos, textvariable=v_tar, width=10)
            e1.grid(row=i, column=1, padx=(0, 10), pady=2)
            e2 = ttk.Spinbox(self.frame_tramos, from_=0, to=10, textvariable=v_via, width=5)
            e2.grid(row=i, column=2, pady=2)
            self.widgets_tramos.extend([e1, e2])

        # Reserva y saldo
        lf_extra = ttk.LabelFrame(self, text="Reserva y saldo SUBE", padding=10)
        lf_extra.grid(row=3, column=0, sticky="ew", pady=(0, 8))

        ttk.Label(lf_extra, text="Colchón / reserva (%):").grid(row=0, column=0, sticky="w", padx=(0, 8))
        ttk.Entry(lf_extra, textvariable=self.var_reserva_pct, width=8).grid(row=0, column=1, padx=(0, 20))

        ttk.Label(lf_extra, text="Saldo actual SUBE ($):").grid(row=0, column=2, sticky="w", padx=(0, 8))
        ttk.Entry(lf_extra, textvariable=self.var_saldo_actual, width=12).grid(row=0, column=3)

        # Resumen para captura
        lf_res = ttk.LabelFrame(self, text="Resumen mensual (listo para captura)", padding=12)
        lf_res.grid(row=4, column=0, sticky="ew", pady=(0, 6))
        lf_res.columnconfigure(1, weight=1)

        ttk.Label(lf_res, textvariable=self.var_label_dias, font=("Segoe UI", 10)).grid(row=0, column=0, sticky="w", pady=2)
        ttk.Label(lf_res, textvariable=self.var_res_dias, font=("Segoe UI", 10)).grid(row=0, column=1, sticky="e", pady=2)

        self.lbl_desglose_titulo = ttk.Label(lf_res, text="Desglose período:", font=("Segoe UI", 9), foreground="#555555")
        self.lbl_desglose_titulo.grid(row=1, column=0, sticky="w", pady=(0, 4))
        self.lbl_desglose_valor = ttk.Label(lf_res, textvariable=self.var_res_desglose, font=("Segoe UI", 9), foreground="#555555")
        self.lbl_desglose_valor.grid(row=1, column=1, sticky="e", pady=(0, 4))

        etiquetas = [
            ("Gasto diario estimado:", self.var_res_diario, False),
            ("Presupuesto base:", self.var_res_base, False),
            ("Reserva / colchón:", self.var_res_colchon, False),
            ("Total a apartar:", self.var_res_total, True),
            ("A cargar (descontando saldo):", self.var_res_cargar, True),
        ]
        for idx, (texto, var, destacado) in enumerate(etiquetas, start=2):
            fuente = ("Segoe UI", 11, "bold") if destacado else ("Segoe UI", 10)
            ttk.Label(lf_res, text=texto, font=fuente).grid(row=idx, column=0, sticky="w", pady=2)
            ttk.Label(lf_res, textvariable=var, font=fuente).grid(row=idx, column=1, sticky="e", pady=2)

        ttk.Button(self, text="Guardar valores actuales", command=self.guardar_manual).grid(row=5, column=0, sticky="e")

    def _actualizar_estado_alcance(self) -> None:
        alcance = self.var_modo_alcance.get()
        self.spin_manual.configure(state="normal" if alcance == "manual" else "disabled")
        self.chk_viajas_hoy.configure(state="disabled" if alcance == "completo" else "normal")
        estado_cobro = "normal" if alcance == "cobro" else "disabled"
        self.spin_cobro.configure(state=estado_cobro)
        self.chk_dia_cobro.configure(state=estado_cobro)

        if alcance == "cobro":
            self.lbl_desglose_titulo.grid()
            self.lbl_desglose_valor.grid()
        else:
            self.lbl_desglose_titulo.grid_remove()
            self.lbl_desglose_valor.grid_remove()

        self.recalcular()

    def _actualizar_estado_modo(self) -> None:
        es_fijo = self.var_modo.get() == "fijo"
        self.entry_fijo.configure(state="normal" if es_fijo else "disabled")
        estado_tramos = "disabled" if es_fijo else "normal"
        for w in self.widgets_tramos:
            w.configure(state=estado_tramos)
        self.recalcular()

    @staticmethod
    def _a_float(valor: str) -> float:
        try:
            return max(0.0, float(valor.replace(",", ".").strip()))
        except ValueError:
            return 0.0

    @staticmethod
    def _a_int(valor: str) -> int:
        try:
            return max(0, int(valor.strip()))
        except ValueError:
            return 0

    def recalcular(self) -> None:
        mes_nombre = self.var_mes.get()
        mes = MESES_ES.index(mes_nombre) + 1 if mes_nombre in MESES_ES else datetime.now().month
        anio = self._a_int(self.var_anio.get()) or datetime.now().year
        dias_sem = max(1, min(7, self._a_int(self.var_dias_sem.get()) or 6))

        alcance = self.var_modo_alcance.get()
        incluir_hoy = bool(self.var_incluir_hoy.get())
        incluir_cobro = bool(self.var_incluir_dia_cobro.get())

        if alcance == "restantes":
            dias_calc = contar_dias_restantes_mes(anio, mes, dias_sem, incluir_hoy=incluir_hoy)
            self.var_label_dias.set("Días a viajar (restantes):")
            self.var_res_desglose.set("-")
        elif alcance == "manual":
            base_manual = self._a_int(self.var_dias_manuales.get())
            dias_calc = base_manual if incluir_hoy else max(0, base_manual - 1)
            self.var_label_dias.set("Días a viajar (manuales):")
            self.var_res_desglose.set("-")
        elif alcance == "cobro":
            dia_cobro = max(1, min(31, self._a_int(self.var_dia_cobro.get()) or 5))
            dias_calc, d_mes, d_puente, fecha_fin = contar_dias_hasta_cobro(
                anio, mes, dias_sem,
                dia_cobro=dia_cobro,
                incluir_hoy=incluir_hoy,
                incluir_dia_cobro=incluir_cobro,
            )
            corte_txt = fecha_fin.strftime("%d/%m") if fecha_fin else "N/A"
            self.var_label_dias.set("Días a viajar (hasta cobro):")
            self.var_res_desglose.set(f"{d_mes} mes + {d_puente} puente (hasta {corte_txt})")
        else:
            dias_calc = contar_dias_laborales_mes(anio, mes, dias_sem)
            self.var_label_dias.set("Días a viajar (mes completo):")
            self.var_res_desglose.set("-")

        if self.var_modo.get() == "fijo":
            diario = self._a_float(self.var_monto_fijo.get())
        else:
            diario = (
                self._a_float(self.var_col.get()) * self._a_int(self.var_col_viajes.get())
                + self._a_float(self.var_tren.get()) * self._a_int(self.var_tren_viajes.get())
                + self._a_float(self.var_subte.get()) * self._a_int(self.var_subte_viajes.get())
            )

        pct_reserva = self._a_float(self.var_reserva_pct.get())
        saldo = self._a_float(self.var_saldo_actual.get())

        base = dias_calc * diario
        colchon = base * (pct_reserva / 100.0)
        total = base + colchon
        a_cargar = max(0.0, total - saldo)

        self.var_res_dias.set(f"{dias_calc} días")
        self.var_res_diario.set(f"${diario:,.0f}".replace(",", "."))
        self.var_res_base.set(f"${base:,.0f}".replace(",", "."))
        self.var_res_colchon.set(f"${colchon:,.0f}".replace(",", "."))
        self.var_res_total.set(f"${total:,.0f}".replace(",", "."))
        self.var_res_cargar.set(f"${a_cargar:,.0f}".replace(",", "."))

    def guardar_manual(self) -> None:
        self.data["parametros"] = {
            "dias_por_semana": max(1, min(7, self._a_int(self.var_dias_sem.get()) or 6)),
            "modo_alcance": self.var_modo_alcance.get(),
            "dias_manuales": self._a_int(self.var_dias_manuales.get()),
            "dia_cobro": max(1, min(31, self._a_int(self.var_dia_cobro.get()) or 5)),
            "incluir_hoy": bool(self.var_incluir_hoy.get()),
            "incluir_dia_cobro": bool(self.var_incluir_dia_cobro.get()),
            "modo": self.var_modo.get(),
            "monto_diario_fijo": self._a_float(self.var_monto_fijo.get()),
            "porcentaje_reserva": self._a_float(self.var_reserva_pct.get()),
            "saldo_actual": self._a_float(self.var_saldo_actual.get()),
        }
        self.data["tarifas"] = {
            "colectivo": self._a_float(self.var_col.get()),
            "tren": self._a_float(self.var_tren.get()),
            "subte": self._a_float(self.var_subte.get()),
            "viajes_colectivo_dia": self._a_int(self.var_col_viajes.get()),
            "viajes_tren_dia": self._a_int(self.var_tren_viajes.get()),
            "viajes_subte_dia": self._a_int(self.var_subte_viajes.get()),
        }
        ahora = datetime.now().strftime("%Y-%m-%d %H:%M")
        self.data["meta"] = {
            "origen": "Manual / Local",
            "ultima_actualizacion": ahora,
        }
        guardar_cache(self.data)
        self.var_estado.set(f"Manual / Local | Última act.: {ahora}")
        messagebox.showinfo("Guardado", f"Configuración guardada en:\n{CACHE_FILE.name}")

    def actualizar_tarifas_async(self) -> None:
        if not TARIFAS_URL.strip():
            messagebox.showinfo(
                "URL no configurada",
                "Todavía no hay una URL JSON configurada en TARIFAS_URL.\n"
                "La aplicación seguirá usando los valores guardados localmente.",
            )
            return

        self.var_estado.set("Consultando tarifas en línea...")

        def tarea() -> None:
            try:
                req = Request(TARIFAS_URL, headers={"User-Agent": "CalculadoraSUBE/1.0"})
                with urlopen(req, timeout=6) as resp:
                    remoto = json.loads(resp.read().decode("utf-8"))
                self.after(0, lambda: self._aplicar_tarifas_remotas(remoto))
            except (URLError, json.JSONDecodeError, OSError) as exc:
                self.after(0, lambda: self._error_actualizacion(str(exc)))

        threading.Thread(target=tarea, daemon=True).start()

    def _aplicar_tarifas_remotas(self, remoto: dict) -> None:
        tarifas = remoto.get("tarifas", {})
        if isinstance(tarifas, dict):
            if "colectivo" in tarifas:
                self.var_col.set(f'{float(tarifas["colectivo"]):.0f}')
            if "tren" in tarifas:
                self.var_tren.set(f'{float(tarifas["tren"]):.0f}')
            if "subte" in tarifas:
                self.var_subte.set(f'{float(tarifas["subte"]):.0f}')
            self.data["tarifas"].update(tarifas)

        ahora = datetime.now().strftime("%Y-%m-%d %H:%M")
        self.data["meta"] = {
            "origen": "Online (sincronizado)",
            "ultima_actualizacion": ahora,
        }
        guardar_cache(self.data)
        self.var_estado.set(f"Online (sincronizado) | Última act.: {ahora}")

    def _error_actualizacion(self, detalle: str) -> None:
        m = self.data["meta"]
        self.var_estado.set(f'{m["origen"]} | Última act.: {m["ultima_actualizacion"]}')
        messagebox.showwarning(
            "Sin conexión",
            f"No se pudieron descargar las tarifas.\nSe mantienen los datos locales.\n\nDetalle: {detalle}",
        )

    def mostrar_ayuda(self) -> None:
        ventana = tk.Toplevel(self)
        ventana.title("Ayuda - Cómo usar la aplicación")
        ventana.geometry("540x460")
        ventana.resizable(False, False)
        ventana.transient(self)
        ventana.grab_set()

        marco = ttk.Frame(ventana, padding=14)
        marco.pack(fill="both", expand=True)

        ttk.Label(marco, text="Instrucciones de uso", font=("Segoe UI", 12, "bold")).pack(anchor="w", pady=(0, 8))

        frame_texto = ttk.Frame(marco)
        frame_texto.pack(fill="both", expand=True)

        scrollbar = ttk.Scrollbar(frame_texto, orient="vertical")
        texto = tk.Text(
            frame_texto, wrap="word", height=18, font=("Segoe UI", 9),
            relief="solid", borderwidth=1, padx=8, pady=8, yscrollcommand=scrollbar.set
        )
        scrollbar.configure(command=texto.yview)
        scrollbar.pack(side="right", fill="y")
        texto.pack(side="left", fill="both", expand=True)

        instrucciones = (
            "1. PERÍODO Y ALCANCE DE DÍAS\n"
            "   • Elegí Mes, Año y Días/semana (6 por defecto, sin descontar feriados).\n"
            "   • Mes completo: calcula todos los días laborales del mes.\n"
            "   • Días restantes: cuenta desde hoy (o mañana) hasta fin de mes.\n"
            "     (En meses pasados da 0; en meses futuros toma el mes completo.)\n"
            "   • Días manuales: toma el número que cargues en el campo numérico.\n"
            "   • Hasta próximo cobro: calcula desde el inicio del período hasta el día\n"
            "     de cobro estimado del mes siguiente (ajustado si el mes es más corto).\n"
            "     Muestra el desglose de días del mes actual y días puente.\n"
            "   • Viajas hoy?: incluye hoy en Días restantes / Hasta próximo cobro\n"
            "     (si es día laboral) o descuenta 1 en Días manuales si está desmarcado.\n"
            "   • Incl. día cobro: si está marcado, suma también el día de cobro;\n"
            "     si está desmarcado, corta el día anterior.\n\n"
            "2. MODO DE CÁLCULO DIARIO\n"
            "   • Monto diario fijo: carga diaria única (ej. $8.000).\n"
            "   • Por tramos: tarifa y viajes diarios de Colectivo, Tren y Subte.\n\n"
            "3. RESERVA Y SALDO SUBE\n"
            "   • Colchón / reserva (%): margen extra opcional.\n"
            "   • Saldo actual SUBE ($): se descuenta del total a cargar.\n\n"
            "4. GUARDADO, TARIFAS Y CAPTURA\n"
            "   • Guardá con 'Guardar valores actuales' (tarifas_cache.json), que\n"
            "     conserva alcance, día de cobro, tarifas y parámetros.\n"
            "   • 'Actualizar tarifas' consulta TARIFAS_URL; si falla, usa la caché.\n"
            "   • El 'Resumen mensual' queda listo para captura de pantalla."
        )
        texto.insert("1.0", instrucciones)
        texto.configure(state="disabled")

        ttk.Button(marco, text="Cerrar", command=ventana.destroy).pack(anchor="e", pady=(10, 0))

    def mostrar_acerca_de(self) -> None:
        messagebox.showinfo(
            "Acerca de",
            "Calculadora Mensual SUBE (Tkinter / ttk)\n"
            "Cálculo de presupuesto mensual de transporte con caché local y sincronización JSON.",
        )


if __name__ == "__main__":
    app = CalculadoraSubeApp()
    app.mainloop()