from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel
from typing import Optional
from datetime import datetime
import sqlite3
from db_nube import conectar_bd
import io
import os

from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4, mm
from reportlab.lib.utils import ImageReader
import qrcode

app = FastAPI(title="XJP Multiservicios El Mundo en sus Manos E.I.R.L.")
os.makedirs("static", exist_ok=True)
app.mount("/static", StaticFiles(directory="static"), name="static")

DB_NAME = "xjp_transporte.db"

def get_db():
    return conectar_bd()

def verificar_administrador(usuario: str):
    conn = get_db()
    row = conn.execute(
        "SELECT cargo FROM personal WHERE apellidos_nombres = ? AND activo = 1",
        (usuario.strip().upper(),),
    ).fetchone()
    conn.close()
    if not row or row["cargo"] != "ADMINISTRADOR":
        raise HTTPException(
            status_code=403,
            detail="Solo el ADMINISTRADOR puede anular o postergar pasajes.",
        )

def init_db():
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
    CREATE TABLE IF NOT EXISTS empresa (
        id INTEGER PRIMARY KEY,
        ruc TEXT,
        razon_social TEXT,
        direccion TEXT
    )""")
    cur.execute("""
    INSERT OR IGNORE INTO empresa (id, ruc, razon_social, direccion)
    VALUES (
        1,
        '20601959535',
        'XJP MULTISERVICIOS EL MUNDO EN SUS MANOS E.I.R.L.',
        'JR. SAN FAUSTO 800 - PILLCO MARCA - HUÁNUCO'
    )""")
    cur.execute("""
    CREATE TABLE IF NOT EXISTS oficina (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ciudad TEXT,
        nombre TEXT,
        direccion TEXT
    )""")
    cur.execute("""
    CREATE TABLE IF NOT EXISTS bus (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        flota TEXT,
        placa TEXT UNIQUE,
        marca TEXT DEFAULT 'MERCEDES BENZ',
        capacidad INTEGER DEFAULT 60,
        tuc TEXT DEFAULT 'TUC-2026-001',
        poliza TEXT DEFAULT 'SOAT-RIMAC-2026'
    )""")
    cur.execute("""
    CREATE TABLE IF NOT EXISTS salida (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        origen TEXT,
        destino TEXT,
        fecha_salida TEXT,
        hora_salida TEXT,
        id_bus INTEGER,
        conductor1 TEXT,
        licencia1 TEXT,
        comision_pct REAL DEFAULT 0.0,
        descuento_embarque REAL DEFAULT 0.0,
        estado TEXT DEFAULT 'ABIERTO',
        nro_manifiesto TEXT,
        nro_liquidacion TEXT
    )""")
    cur.execute("""
    CREATE TABLE IF NOT EXISTS comprobante (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        modalidad INTEGER,
        tipo_comprobante TEXT,
        serie TEXT,
        numero INTEGER,
        id_salida INTEGER,
        id_oficina INTEGER,
        usuario_venta TEXT,
        piso INTEGER,
        asiento INTEGER,
        doc_cliente TEXT,
        nombre_cliente TEXT,
        celular TEXT,
        consignado TEXT DEFAULT '',
        destino_final TEXT,
        descripcion TEXT DEFAULT '',
        forma_pago TEXT,
        importe REAL,
        fecha_registro TEXT
    )""")

    if cur.execute("SELECT COUNT(*) FROM bus").fetchone()[0] == 0:
        cur.executemany(
            "INSERT INTO oficina (ciudad, nombre, direccion) VALUES (?, ?, ?)",
            [
                ("HUANUCO", "OF. HUÁNUCO PRINCIPAL", "JR. SAN FAUSTO 800 - PILLCO MARCA"),
                ("LIMA", "OF. LIMA 28 DE JULIO", "AV. 28 DE JULIO 1540 - LA VICTORIA"),
                ("PUCALLPA", "OF. PUCALLPA TERMINAL", "AV. CENTENARIO KM 4.5 - YARINACOCHA"),
            ],
        )
        cur.execute(
            "INSERT INTO bus (flota, placa, marca, capacidad, tuc, poliza) VALUES (?, ?, ?, ?, ?, ?)",
            ("XJP VIP", "C7P967", "MERCEDES BENZ", 60, "152400891", "POL-99887766"),
        )
        cur.execute("""
            INSERT INTO salida (origen, destino, fecha_salida, hora_salida, id_bus, conductor1, licencia1, nro_manifiesto)
            VALUES ('LIMA', 'HUANUCO - PUCALLPA', '27/12/2026', '08:00 PM', 1, 'ATENCIA ÑAUPARI JHONATAN JESUS', 'M46892692', 'MAN-00001')
        """)
    conn.commit()
    conn.close()

init_db()
class NuevaSalida(BaseModel):
    origen: str
    destino: str
    fecha_salida: str
    hora_salida: str
    id_bus: int = 1
    conductor1: str
    licencia1: str

class NuevoBus(BaseModel):
    flota: str
    placa: str
    capacidad: int = 60
    tuc: str = ""
    poliza: str = ""

class VentaPasaje(BaseModel):
    tipo_comprobante: str = "03"
    id_salida: int
    id_oficina: int = 1
    usuario_venta: str = "TARAZONA PARINA JUNIOR GEREMIAS"
    piso: int
    asiento: int
    doc_cliente: str
    nombre_cliente: str
    edad: Optional[str] = ""
    celular: Optional[str] = ""
    destino_final: str
    forma_pago: str = "EFECTIVO"
    importe: float

class VentaEncomienda(BaseModel):
    tipo_comprobante: str = "03"
    id_salida: int
    id_oficina: int = 1
    usuario_venta: str = "TARAZONA PARINA JUNIOR GEREMIAS"
    doc_cliente: str
    nombre_cliente: str
    consignado: str
    destino_final: str
    descripcion: str
    forma_pago: str = "EFECTIVO"
    importe: float
    clave_recojo: Optional[str] = ""

class CierreCuadro(BaseModel):
    comision_pct: float = 0.0
    descuento_embarque: float = 0.0

@app.get("/")
def home():
    return FileResponse("static/index.html")

@app.get("/api/catalogos")
def obtener_catalogos():
    conn = get_db()
    oficinas = [dict(r) for r in conn.execute("SELECT * FROM oficina").fetchall()]
    buses = [dict(r) for r in conn.execute("SELECT * FROM bus").fetchall()]
    salidas = [dict(r) for r in conn.execute(
        "SELECT s.*, b.flota, b.placa FROM salida s LEFT JOIN bus b ON s.id_bus = b.id ORDER BY s.id DESC"
    ).fetchall()]
    conn.close()
    return {"oficinas": oficinas, "buses": buses, "salidas": salidas}

@app.post("/api/buses")
def crear_bus(data: NuevoBus):
    conn = get_db()
    try:
        conn.execute(
            "INSERT INTO bus (flota, placa, capacidad, tuc, poliza) VALUES (?, ?, ?, ?, ?)",
            (data.flota.upper(), data.placa.upper(), data.capacidad, data.tuc, data.poliza),
        )
        conn.commit()
    except sqlite3.IntegrityError:
        conn.close()
        raise HTTPException(status_code=400, detail="La placa ya está registrada")
    conn.close()
    return {"ok": True}

@app.post("/api/salidas")
def crear_salida(data: NuevaSalida):
    conn = get_db()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO salida (origen, destino, fecha_salida, hora_salida, id_bus, conductor1, licencia1) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (data.origen.upper(), data.destino.upper(), data.fecha_salida, data.hora_salida.upper(), data.id_bus, data.conductor1.upper(), data.licencia1.upper()),
    )
    new_id = cur.lastrowid
    cur.execute("UPDATE salida SET nro_manifiesto = ? WHERE id = ?", (f"MAN-{new_id:05d}", new_id))
    conn.commit()
    conn.close()
    return {"ok": True, "id_salida": new_id}

@app.get("/api/salidas/{id_salida}/croquis")
def obtener_croquis(id_salida: int):
    conn = get_db()
    salida = conn.execute(
        """
        SELECT s.*, b.flota, b.placa, b.capacidad, b.nro_pisos, b.mapa_piso2, b.mapa_piso1
        FROM salida s LEFT JOIN bus b ON s.id_bus = b.id WHERE s.id = ?
        """,
        (id_salida,),
    ).fetchone()
    if not salida:
        conn.close()
        raise HTTPException(status_code=404, detail="Salida no encontrada")

    ventas = conn.execute(
        """
        SELECT c.*, o.nombre AS oficina_nombre, COALESCE(o.color, '#f4a261') AS oficina_color
        FROM comprobante c
        LEFT JOIN oficina o ON c.id_oficina = o.id
        WHERE c.id_salida = ? AND c.modalidad = 1
        """,
        (id_salida,),
    ).fetchall()

    tarifas = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM salida_tarifa WHERE id_salida = ?", (id_salida,)
        ).fetchall()
    ]
    conn.close()

    ocupados = {v["asiento"]: dict(v) for v in ventas}
    asientos_map = {}

    def procesar_celdas(mapa_str, piso_num, total_celdas):
        celdas = mapa_str.split(",") if mapa_str else []
        resultado = []
        for idx in range(total_celdas):
            val = (celdas[idx] if idx < len(celdas) else "").strip().upper()
            if not val:
                resultado.append({"tipo": "VACIO"})
                continue
            bloqueado = val.startswith(".")
            limpio = val.lstrip(".-")
            if limpio.isdigit():
                nro = int(limpio)
                if nro in ocupados:
                    v = ocupados[nro]
                    est = "RESERVADO" if v["forma_pago"] == "RESERVA" else "VENDIDO"
                    item = {
                        "tipo": "ASIENTO",
                        "id_comprobante": v["id"],
                        "asiento": nro,
                        "piso": piso_num,
                        "estado": est,
                        "pasajero": v["nombre_cliente"],
                        "dni": v["doc_cliente"],
                        "oficina": v["oficina_nombre"],
                        "color": v["oficina_color"] or "#f4a261",
                        "serie_nro": f"{v['serie']}-{v['numero']:08d}",
                        "destino": v["destino_final"],
                        "importe": v["importe"],
                        "forma_pago": v["forma_pago"],
                        "edad": v.get("edad") or "",
                        "celular": v.get("celular") or "",
                        "vendedor": v.get("usuario_venta") or "",
                        "fecha_registro": v.get("fecha_registro") or "",
                    }
                else:
                    item = {
                        "tipo": "ASIENTO",
                        "asiento": nro,
                        "piso": piso_num,
                        "estado": "BLOQUEADO" if bloqueado else "LIBRE",
                    }
                asientos_map[nro] = item
                resultado.append(item)
            else:
                resultado.append({"tipo": "ICONO", "texto": limpio})
        return resultado

    if salida["mapa_piso2"] or salida["mapa_piso1"]:
        es_un_piso = (salida["nro_pisos"] == 1) if "nro_pisos" in salida.keys() else (not salida["mapa_piso2"])
        celdas_p2 = [] if es_un_piso else procesar_celdas(salida["mapa_piso2"], 2, 60)
        cant_p1 = 75 if (es_un_piso or (salida["mapa_piso1"] and len(salida["mapa_piso1"].split(",")) > 40)) else 40
        celdas_p1 = procesar_celdas(salida["mapa_piso1"], 1, cant_p1)
    else:
        # Si el bus aún no tiene mapa dibujado, usa el estándar 1-48 y 49-60
        celdas_p2 = procesar_celdas(",".join(str(i) for i in range(1, 49)), 2, 48)
        celdas_p1 = procesar_celdas(",".join(str(i) for i in range(49, 61)), 1, 12)

    vendidos = sum(1 for a in asientos_map.values() if a["estado"] == "VENDIDO")
    reservados = sum(1 for a in asientos_map.values() if a["estado"] == "RESERVADO")
    libres = sum(1 for a in asientos_map.values() if a["estado"] == "LIBRE")

    return {
        "salida": dict(salida),
        "tarifas": tarifas,
        "resumen": {"libres": libres, "vendidos": vendidos, "reservados": reservados},
        "celdas_piso2": celdas_p2,
        "celdas_piso1": celdas_p1,
        "asientos": list(asientos_map.values()),
    }

@app.post("/api/pasajes/vender")
def vender_pasaje(data: VentaPasaje):
    conn = get_db()
    salida = conn.execute("SELECT estado FROM salida WHERE id = ?", (data.id_salida,)).fetchone()
    if not salida or salida["estado"] == "CERRADO":
        conn.close()
        raise HTTPException(status_code=400, detail="Salida no disponible o el cuadro ya está CERRADO")

    existe = conn.execute(
        "SELECT id FROM comprobante WHERE id_salida = ? AND asiento = ? AND modalidad = 1",
        (data.id_salida, data.asiento),
    ).fetchone()
    if existe:
        conn.close()
        raise HTTPException(status_code=400, detail=f"El asiento {data.asiento} ya está ocupado")
    # Validar que no se venda por debajo de la tarifa configurada para esa subruta y piso
    tarifa_row = conn.execute(
        "SELECT precio_piso1, precio_piso2 FROM salida_tarifa WHERE id_salida = ? AND UPPER(TRIM(subruta)) = ?",
        (data.id_salida, data.destino_final.strip().upper()),
    ).fetchone()
    if tarifa_row:
        precio_min = float(tarifa_row["precio_piso1"] if data.piso == 1 else tarifa_row["precio_piso2"])
        if precio_min > 0 and float(data.importe) < precio_min:
            conn.close()
            raise HTTPException(
                status_code=400,
                detail=f"El importe mínimo para {data.destino_final.upper()} (Piso {data.piso}) es S/ {precio_min:.2f}. Puede vender a más, pero no a menos.",
            )

    of_row = conn.execute("SELECT serie_pasaje FROM oficina WHERE id = ?", (data.id_oficina,)).fetchone()
    serie_default = of_row["serie_pasaje"] if (of_row and of_row["serie_pasaje"]) else "B001"
    serie = "F001" if data.tipo_comprobante == "01" else serie_default
    ultimo = conn.execute(
        "SELECT COALESCE(MAX(numero), 0) + 1 AS sig FROM comprobante WHERE serie = ?",
        (serie,),
    ).fetchone()["sig"]

    cur = conn.cursor()
    cur.execute(
        """
     INSERT INTO comprobante (
         modalidad, tipo_comprobante, serie, numero, id_salida, id_oficina,
         usuario_venta, piso, asiento, doc_cliente, nombre_cliente, edad,
         celular, destino_final, descripcion, forma_pago, importe, fecha_registro
     ) VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            data.tipo_comprobante, serie, ultimo, data.id_salida, data.id_oficina,
            data.usuario_venta, data.piso, data.asiento, data.doc_cliente,
            data.nombre_cliente.upper(), str(data.edad or "").strip(), data.celular,
            data.destino_final.upper(), f"PASAJE ASIENTO {data.asiento}",
            data.forma_pago, data.importe, datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        ),
    )
    id_comp = cur.lastrowid
    conn.commit()
    conn.close()
    return {"ok": True, "id_comprobante": id_comp, "comprobante": f"{serie}-{ultimo:08d}"}

@app.post("/api/encomiendas/vender")
def vender_encomienda(data: VentaEncomienda):
    conn = get_db()
    serie = "F002" if data.tipo_comprobante == "01" else "B002"
    ultimo = conn.execute(
        "SELECT COALESCE(MAX(numero), 0) + 1 AS sig FROM comprobante WHERE serie = ?",
        (serie,),
    ).fetchone()["sig"]

    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO comprobante (
            modalidad, tipo_comprobante, serie, numero, id_salida, id_oficina,
            usuario_venta, doc_cliente, nombre_cliente, consignado,
            destino_final, descripcion, forma_pago, importe, clave_recojo, fecha_registro
        ) VALUES (2, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            data.tipo_comprobante, serie, ultimo, data.id_salida, data.id_oficina,
            data.usuario_venta, data.doc_cliente, data.nombre_cliente.upper(),
            data.consignado.upper(), data.destino_final.upper(), data.descripcion.upper(),
            data.forma_pago, data.importe, str(data.clave_recojo or "").strip(),
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        ),
    )
    id_comp = cur.lastrowid
    conn.commit()
    conn.close()
    return {"ok": True, "id_comprobante": id_comp, "comprobante": f"{serie}-{ultimo:08d}"}

@app.delete("/api/comprobantes/{id_comp}")
def anular_comprobante(id_comp: int, usuario: str = ""):
    verificar_administrador(usuario)
    conn = get_db()
    conn.execute("DELETE FROM comprobante WHERE id = ?", (id_comp,))
    conn.commit()
    conn.close()
    return {"ok": True}

@app.post("/api/salidas/{id_salida}/cerrar-cuadro")
def cerrar_cuadro(id_salida: int, datos: CierreCuadro):
    conn = get_db()
    ventas = conn.execute(
        """
        SELECT forma_pago, COUNT(*) AS cantidad, COALESCE(SUM(importe), 0) AS total
        FROM comprobante WHERE id_salida = ? AND modalidad = 1 AND forma_pago != 'RESERVA'
        GROUP BY forma_pago
        """,
        (id_salida,),
    ).fetchall()
    total_bruto = sum(r["total"] for r in ventas)
    comision = round(total_bruto * (datos.comision_pct / 100.0), 2)
    neto = round(total_bruto - comision - datos.descuento_embarque, 2)
    nro_liq = f"LIQ-{id_salida:05d}"

    conn.execute(
        "UPDATE salida SET estado='CERRADO', comision_pct=?, descuento_embarque=?, nro_liquidacion=? WHERE id=?",
        (datos.comision_pct, datos.descuento_embarque, nro_liq, id_salida),
    )
    conn.commit()
    conn.close()
    return {
        "nro_liquidacion": nro_liq,
        "total_bruto": total_bruto,
        "comision": comision,
        "descuento": datos.descuento_embarque,
        "neto_pagar": neto,
    }

def numero_a_letras_soles(monto: float) -> str:
    unidades = ["", "uno", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve",
                "diez", "once", "doce", "trece", "catorce", "quince", "dieciséis", "diecisiete", "dieciocho", "diecinueve"]
    decenas = ["", "", "veinte", "treinta", "cuarenta", "cincuenta", "sesenta", "setenta", "ochenta", "noventa"]
    centenas = ["", "ciento", "doscientos", "trescientos", "cuatrocientos", "quinientos", "seiscientos", "setecientos", "ochocientos", "novecientos"]

    entero = int(monto)
    centavos = int(round((monto - entero) * 100))

    def convertir(n):
        if n == 0:
            return "cero"
        if n == 100:
            return "cien"
        txt = ""
        if n >= 1000:
            miles = n // 1000
            txt += ("mil " if miles == 1 else convertir(miles) + " mil ")
            n %= 1000
        if n >= 100:
            txt += centenas[n // 100] + " "
            n %= 100
        if n >= 20:
            d, u = divmod(n, 10)
            txt += ("veinti" + unidades[u] if (d == 2 and u > 0) else decenas[d] + (" y " + unidades[u] if u > 0 else ""))
        elif n > 0:
            txt += unidades[n]
        return txt.strip()

    return f"{convertir(entero)} con {centavos:02d}/100"

@app.get("/api/pdf/ticket/{id_comp}")
def pdf_ticket(id_comp: int):
    import textwrap
    conn = get_db()
    c = conn.execute(
        """
        SELECT c.*, s.origen, s.destino, s.fecha_salida, s.hora_salida, b.flota, b.placa, o.nombre AS oficina_nombre
        FROM comprobante c
        LEFT JOIN salida s ON c.id_salida = s.id
        LEFT JOIN bus b ON s.id_bus = b.id
        LEFT JOIN oficina o ON c.id_oficina = o.id
        WHERE c.id = ?
        """,
        (id_comp,),
    ).fetchone()
    emp = conn.execute("SELECT * FROM empresa WHERE id = 1").fetchone()
    conn.close()
    if not c:
        raise HTTPException(status_code=404, detail="Comprobante no encontrado")

    razon = emp["razon_social"] if emp else "XJP MULTISERVICIOS EL MUNDO EN SUS MANOS E.I.R.L."
    ruc_emp = emp["ruc"] if emp else "20601959535"
    dir_emp = emp["direccion"] if emp else "JR. SAN FAUSTO 800 - PILLCO MARCA - HUÁNUCO"

    buf = io.BytesIO()
    ancho, alto = 80 * mm, 280 * mm
    p = canvas.Canvas(buf, pagesize=(ancho, alto))
    y = alto - 8 * mm

    # 1. LOGO DE LA EMPRESA (coloca tu imagen en D:\sistema_pasajes_xjp\static\logo.png)
    if os.path.exists("static/logo.png"):
        try:
            p.drawImage("static/logo.png", 10 * mm, y - 16 * mm, width=60 * mm, height=16 * mm, preserveAspectRatio=True, mask="auto")
            y -= 19 * mm
        except Exception:
            pass

    def centro(txt, bold=False, size=7.5, paso=3.8):
        nonlocal y
        p.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        p.drawCentredString(ancho / 2, y, txt)
        y -= paso * mm

    def izq(txt, bold=False, size=7.5, paso=3.6):
        nonlocal y
        p.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        p.drawString(3.5 * mm, y, txt)
        y -= paso * mm

    # 2. CABECERA EMPRESA (partiendo por palabras completas, sin cortar palabras)
    for linea_rs in textwrap.wrap(razon, width=36):
        centro(linea_rs, True, 8.2, 3.8)

    centro(f"RUC: {ruc_emp}", True, 9.5, 4.4)

    for linea_dir in textwrap.wrap(f"DIRECCIÓN FISCAL: {dir_emp}", width=46):
        centro(linea_dir, False, 6.3, 3.1)

    y -= 3 * mm
    titulo_cpe = "FACTURA ELECTRÓNICA" if c["tipo_comprobante"] == "01" else "BOLETA DE VENTA ELECTRÓNICA"
    centro(titulo_cpe, True, 10.0, 5.2)
    centro(f"{c['serie']}-{c['numero']:08d}", True, 12.5, 6.5)

    # 3. DATOS DEL PASAJERO (sin línea arriba, con línea debajo del DNI como en tu foto)
    if c["modalidad"] == 1:
        izq(f"PASAJERO : {c['nombre_cliente'][:36]}", True, 7.4, 3.8)
        edad_val = str(c["edad"] or "").strip()
        edad_txt = f"Edad : {edad_val}" if edad_val else "Edad : --"
        izq(f"DNI : {c['doc_cliente']}        {edad_txt}      PERUANO", False, 7.4, 3.2)
        p.line(3.5 * mm, y + 1.2 * mm, ancho - 3.5 * mm, y + 1.2 * mm)
        y -= 1.5 * mm

        centro("Unidad medida: Servicio   Cantidad: 1", False, 7.5, 3.8)
        centro("SERVICIO DE TRANSPORTE DE PASAJEROS", True, 8.0, 4.2)

        p.setFont("Helvetica", 7.5)
        p.drawString(3.5 * mm, y, f"ORIGEN : {c['origen']}")
        p.drawString(42 * mm, y, "Asiento :")
        p.setFont("Helvetica-Bold", 15)
        p.drawString(55 * mm, y - 1.5 * mm, f"{c['asiento']}")
        p.setFont("Helvetica-Bold", 9.5)
        p.drawString(65 * mm, y - 0.5 * mm, f"- {c['piso']}")
        y -= 4.2 * mm
        izq(f"DESTINO : {c['destino_final']}", False, 7.5, 4.0)
        izq(f"Fecha-Hora de viaje : {c['fecha_salida']} - {c['hora_salida']}", True, 7.6, 4.2)
    else:
        izq(f"REMITENTE  : {c['nombre_cliente'][:34]}", True, 7.4, 3.8)
        izq(f"DNI/RUC    : {c['doc_cliente']}", False, 7.4, 3.8)
        izq(f"CONSIGNADO : {c['consignado'][:34]}", True, 7.4, 3.8)
        izq(f"DESTINO    : {c['destino_final']}", False, 7.4, 3.8)
        izq(f"DETALLE    : {c['descripcion'][:38]}", False, 7.4, 4.0)

    # 4. IMPORTE 100% EXONERADO (PASAJES Y ENCOMIENDAS - LEY AMAZONÍA / IGV)
    exonerado, gravado, igv = c["importe"], 0.00, 0.00

    p.setFont("Helvetica-Bold", 7.5)
    p.drawString(3.5 * mm, y, f"Exonerado : S/ {exonerado:.2f}")
    p.setFont("Helvetica", 6.0)
    p.drawCentredString(56 * mm, y, "Servicios exonerados del Impuesto")
    y -= 3.5 * mm

    p.setFont("Helvetica-Bold", 7.5)
    p.drawString(3.5 * mm, y, f"Gravado   : S/ {gravado:.2f}")
    p.setFont("Helvetica", 6.0)
    p.drawCentredString(56 * mm, y, "General a las Ventas - Ley IGV")
    y -= 3.5 * mm

    p.setFont("Helvetica-Bold", 7.5)
    p.drawString(3.5 * mm, y, f"IGV       : S/ {igv:.2f}")
    y -= 3.8 * mm
    izq(f"IMPORTE   : S/ {c['importe']:.2f}", True, 8.5, 3.8)
    izq(f"SON : {numero_a_letras_soles(c['importe'])}", False, 7.3, 4.5)

    # 5. CÓDIGO QR + DATOS SUNAT
    qr_data = f"{ruc_emp}|{c['tipo_comprobante']}|{c['serie']}|{c['numero']}|{igv:.2f}|{c['importe']:.2f}|{c['fecha_registro'][:10]}|1|{c['doc_cliente']}|"
    qr_img = qrcode.make(qr_data)
    qr_buf = io.BytesIO()
    qr_img.save(qr_buf, format="PNG")
    qr_buf.seek(0)
    p.drawImage(ImageReader(qr_buf), 3.5 * mm, y - 23 * mm, width=23 * mm, height=23 * mm)

    p.setFont("Helvetica-Bold", 7)
    p.drawString(28.5 * mm, y - 3 * mm, f"Forma de pago: {c['forma_pago']}")
    p.setFont("Helvetica", 6)
    p.drawString(28.5 * mm, y - 7.5 * mm, "Representación impresa de CPE")
    p.drawString(28.5 * mm, y - 11 * mm, "Consulte su comprobante en SUNAT")
    p.drawString(28.5 * mm, y - 15 * mm, f"F.H. emisión : {c['fecha_registro']}")
    p.setFont("Helvetica-Bold", 6.3)
    p.drawString(28.5 * mm, y - 19.5 * mm, f"Vendedor(a) : {(c['usuario_venta'] or '')[:24]}")
    y -= 28 * mm

    # 6. CONDICIONES DE SERVICIOS (DIFERENCIADAS PARA PASAJES Y ENCOMIENDAS)
    p.line(3.5 * mm, y + 2.5 * mm, ancho - 3.5 * mm, y + 2.5 * mm)
    y -= 1.5 * mm
    if c["modalidad"] == 1:
        centro("CONDICIONES DE SERVICIOS DE VIAJE", True, 7.6, 3.6)
        condiciones = [
            "1.- El pasajero es responsable de verificar los datos",
            "consignados en el boleto: nombres, fecha, hora,",
            "destino, asiento, precio y vuelto antes de retirarse.",
            "2.- Postergaciones y transferencias admitidas con",
            "anticipación de 3 horas del viaje, válido por un mes.",
            "3.- La empresa no se responsabiliza por la pérdida",
            "de equipajes en el salón de los pasajeros."
        ]
    else:
        centro("CONDICIONES DE SERVICIOS DE ENCOMIENDAS", True, 7.4, 3.6)
        condiciones = [
            "1.- La encomienda solo podrá ser recogida por el",
            "consignado cuyo nombre figura en este documento.",
            "2.- Encomiendas perecibles serán aceptadas para su",
            "recojo hasta 3 días máximo desde su recepción.",
            "3.- Encomiendas no perecibles no retiradas dentro de",
            "los 30 días pasarán a custodia/almacén.",
            "4.- Prohibido enviar dinero en efectivo, valores,",
            "líquidos sin protección o sustancias peligrosas.",
            "5.- Las encomiendas deberán estar bien embaladas",
            "y completamente forradas bajo responsabilidad.",
            "6.- Por pérdida de encomienda se pagará hasta diez",
            "(10) veces el valor del flete cobrado (MTC).",
            "7.- Una vez firmada la guía es improcedente reclamo.",
            "8.- Todo reclamo tiene 30 días calendario para su",
            "presentación; fuera de ese plazo la empresa no se",
            "responsabiliza.",
            "Dichas condiciones se encuentran dentro del ámbito",
            "permitido por el Ministerio de Transportes (MTC)."
        ]
    for linea in condiciones:
        izq(linea, False, 6.0, 2.8)

    # 7. TALÓN DESGLOSABLE DE CONTROL (PASAJE O ENCOMIENDA)
    y -= 4 * mm
    centro("---------------------------------------------------------", False, 7, 3.2)
    centro("CORTE CON LA MANO EN LA LÍNEA", True, 7.5, 4.8)

    if c["modalidad"] == 1:
        izq(f"DE: {c['origen']} A: {c['destino_final']}     {c['flota'] or ''} {c['placa'] or ''}", True, 7.0, 4.4)
        p.setFont("Helvetica-Bold", 11)
        p.drawString(3.5 * mm, y, f"{c['serie']}-{c['numero']:08d}")
        p.setFont("Helvetica-Bold", 9.5)
        p.drawRightString(ancho - 3.5 * mm, y, f"S/ {c['importe']:.2f}")
        y -= 4.8 * mm
        izq(f"PASAJERO : {c['nombre_cliente'][:25]}  ASIENTO: {c['asiento']}", True, 6.8, 3.6)
        izq(f"Fecha-Viaje : {c['fecha_salida']}   Hora-Viaje : {c['hora_salida']}", False, 6.8, 3.6)
        izq(f"Usuario : {(c['usuario_venta'] or '')[:28]}", False, 6.8, 3.6)
    else:
        izq(f"ENCOMIENDA A: {c['destino_final']}   {c['flota'] or ''} {c['placa'] or ''}", True, 7.0, 4.4)
        p.setFont("Helvetica-Bold", 11)
        p.drawString(3.5 * mm, y, f"{c['serie']}-{c['numero']:08d}")
        p.setFont("Helvetica-Bold", 9.5)
        p.drawRightString(ancho - 3.5 * mm, y, f"S/ {c['importe']:.2f}")
        y -= 4.8 * mm
        izq(f"CONSIGNADO : {c['consignado'][:32]}", True, 6.8, 3.6)
        izq(f"DETALLE : {c['descripcion'][:34]}", False, 6.8, 3.6)
        izq(f"Usuario : {(c['usuario_venta'] or '')[:28]}", False, 6.8, 3.6)

    p.showPage()
    p.save()
    buf.seek(0)
    return StreamingResponse(buf, media_type="application/pdf")

# --- MÓDULO DATOS BÁSICOS (EMPRESA) ---
def asegurar_tabla_empresa_completa():
    conn = get_db()
    conn.execute("""
    CREATE TABLE IF NOT EXISTS empresa_config (
        ruc TEXT PRIMARY KEY,
        razon_social TEXT,
        nombre_comercial TEXT,
        direccion TEXT,
        departamento TEXT,
        provincia TEXT,
        distrito TEXT,
        ubigeo TEXT,
        whatsapp TEXT,
        correo TEXT,
        vence_certificado TEXT,
        observaciones TEXT,
        activa INTEGER DEFAULT 0
    )""")
    if conn.execute("SELECT COUNT(*) FROM empresa_config").fetchone()[0] == 0:
        conn.execute("""
        INSERT INTO empresa_config VALUES (
            '20601959535',
            'XJP MULTISERVICIOS EL MUNDO EN SUS MANOS E.I.R.L.',
            'XJP MULTISERVICIOS',
            'JR. SAN FAUSTO NRO. 800',
            'HUANUCO', 'HUANUCO', 'PILLCO MARCA',
            '100111', '984234698', 'xjpmultiservicios@gmail.com',
            '2027-12-31', '', 1
        )""")
    conn.commit()
    conn.close()

asegurar_tabla_empresa_completa()

class EmpresaDatos(BaseModel):
    ruc: str
    razon_social: str
    nombre_comercial: str = ""
    direccion: str = ""
    departamento: str = "HUANUCO"
    provincia: str = "HUANUCO"
    distrito: str = "PILLCO MARCA"
    ubigeo: str = "100111"
    whatsapp: str = ""
    correo: str = ""
    vence_certificado: str = ""
    observaciones: str = ""

@app.get("/api/empresas")
def listar_empresas():
    conn = get_db()
    rows = [dict(r) for r in conn.execute("SELECT * FROM empresa_config ORDER BY activa DESC, razon_social").fetchall()]
    conn.close()
    return rows

@app.post("/api/empresas/guardar")
def guardar_empresa(data: EmpresaDatos):
    conn = get_db()
    conn.execute("UPDATE empresa_config SET activa = 0")
    conn.execute("""
    INSERT OR REPLACE INTO empresa_config (
        ruc, razon_social, nombre_comercial, direccion, departamento,
        provincia, distrito, ubigeo, whatsapp, correo, vence_certificado, observaciones, activa
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
    """, (
        data.ruc.strip(), data.razon_social.upper(), data.nombre_comercial.upper(),
        data.direccion.upper(), data.departamento.upper(), data.provincia.upper(),
        data.distrito.upper(), data.ubigeo.strip(), data.whatsapp.strip(),
        data.correo.strip(), data.vence_certificado.strip(), data.observaciones.upper()
    ))
    conn.execute("UPDATE empresa SET ruc = ?, razon_social = ?, direccion = ? WHERE id = 1",
                 (data.ruc.strip(), data.razon_social.upper(), data.direccion.upper()))
    conn.commit()
    conn.close()
    return {"ok": True}

# --- AMPLIACIÓN DE TRIPULACIÓN Y EDAD PARA MANIFIESTO MTC ---
def asegurar_campos_manifiesto():
    conn = get_db()
    cols_s = [r[1] for r in conn.execute("PRAGMA table_info(salida)").fetchall()]
    for col, tipo in [
        ("conductor2", "TEXT DEFAULT ''"),
        ("licencia2", "TEXT DEFAULT ''"),
        ("conductor3", "TEXT DEFAULT ''"),
        ("licencia3", "TEXT DEFAULT ''"),
        ("ayudante", "TEXT DEFAULT ''"),
    ]:
        if col not in cols_s:
            conn.execute(f"ALTER TABLE salida ADD COLUMN {col} {tipo}")

    cols_c = [r[1] for r in conn.execute("PRAGMA table_info(comprobante)").fetchall()]
    if "edad" not in cols_c:
        conn.execute("ALTER TABLE comprobante ADD COLUMN edad TEXT DEFAULT ''")
    conn.commit()
    conn.close()

asegurar_campos_manifiesto()

class TripulacionDatos(BaseModel):
    conductor1: str = ""
    licencia1: str = ""
    conductor2: str = ""
    licencia2: str = ""
    conductor3: str = ""
    licencia3: str = ""
    ayudante: str = ""

@app.post("/api/salidas/{id_salida}/tripulacion")
def actualizar_tripulacion(id_salida: int, data: TripulacionDatos):
    conn = get_db()
    conn.execute("""
        UPDATE salida SET conductor1=?, licencia1=?, conductor2=?, licencia2=?,
        conductor3=?, licencia3=?, ayudante=? WHERE id=?
    """, (data.conductor1.upper(), data.licencia1.upper(), data.conductor2.upper(),
          data.licencia2.upper(), data.conductor3.upper(), data.licencia3.upper(),
          data.ayudante.upper(), id_salida))
    conn.commit()
    conn.close()
    return {"ok": True}

@app.get("/api/pdf/manifiesto/{id_salida}")
def pdf_manifiesto(id_salida: int):
    conn = get_db()
    s = conn.execute(
        """SELECT s.*, b.flota, b.placa, b.marca, b.capacidad, b.tuc, b.poliza
           FROM salida s LEFT JOIN bus b ON s.id_bus = b.id WHERE s.id = ?""",
        (id_salida,),
    ).fetchone()
    emp = conn.execute("SELECT * FROM empresa WHERE id = 1").fetchone()
    pax_rows = conn.execute(
        "SELECT * FROM comprobante WHERE id_salida = ? AND modalidad = 1",
        (id_salida,),
    ).fetchall()
    conn.close()
    if not s:
        raise HTTPException(status_code=404, detail="Salida no encontrada")

    razon = emp["razon_social"] if emp else "XJP EL MUNDO EN SUS MANOS E.I.R.L."
    ruc_emp = emp["ruc"] if emp else "20601959535"
    dir_emp = emp["direccion"] if emp else "JR. SAN FAUSTO 800 - PILLCO MARCA - HUÁNUCO"

    pax_por_asiento = {int(r["asiento"]): dict(r) for r in pax_rows if r.get("asiento") is not None}
    capacidad = int(s["capacidad"] or 60)
    total_importe = sum(float(r["importe"] or 0) for r in pax_rows if r.get("forma_pago") != "RESERVA")

    buf = io.BytesIO()
    p = canvas.Canvas(buf, pagesize=A4)
    w, h = A4

    # CABECERA SUPERIOR IZQUIERDA (EMPRESA), CENTRO (DOMICILIO) Y DERECHA (RECUADRO RUC)
    import textwrap
    p.setFont("Helvetica-Bold", 10.5)
    titulo_man = "XJP EL MUNDO EN SUS MANOS E.I.R.L." if "20601959535" in ruc_emp else razon
    lineas_emp = textwrap.wrap(titulo_man, width=25)
    p.drawString(30, h - 34, lineas_emp[0])
    if len(lineas_emp) > 1:
        p.drawString(30, h - 47, " ".join(lineas_emp[1:]))

    p.setFont("Helvetica", 6.5)
    dir_txt = f"DOM. FISCAL: {dir_emp}"
    p.drawString(215, h - 34, dir_txt[:42])
    if len(dir_txt) > 42:
        p.drawString(215, h - 43, dir_txt[42:84])

    p.rect(432, h - 56, 138, 34)
    p.setFont("Helvetica-Bold", 8.5)
    p.drawCentredString(501, h - 32, f"RUC: {ruc_emp}")
    p.drawCentredString(501, h - 42, "MANIFIESTO DE USUARIOS")
    p.setFont("Helvetica-Bold", 9.0)
    p.drawCentredString(501, h - 53, f"N° {s['nro_manifiesto'] or f'001-{id_salida:06d}'}")

    # BLOQUE TRIPULACIÓN Y DATOS DEL VIAJE
    y = h - 70
    p.setFont("Helvetica", 7.8)
    p.drawString(30, y, f"PILOTO       : {s['conductor1'] or ''}")
    p.drawString(375, y, f"LICENCIA : {s['licencia1'] or ''}")
    y -= 11
    p.drawString(30, y, f"COPILOTO  : {s['conductor2'] or ''}")
    p.drawString(375, y, f"LICENCIA : {s['licencia2'] or ''}")
    y -= 11
    p.drawString(30, y, f"AYUDANTE : {s['ayudante'] or ''}")
    p.drawString(375, y, f"LICENCIA : {s['licencia3'] or ''}")
    y -= 12
    p.drawString(30, y, f"PLACA        : {s['placa'] or ''}        MARCA : {s['marca'] or ''}")
    p.drawString(320, y, f"TARJETA ÚNICA DE CIRCULACIÓN : {s['tuc'] or ''}")
    y -= 11
    p.drawString(30, y, f"LUGAR ORIGEN : {s['origen'] or ''}")
    p.drawString(225, y, f"LUGAR DESTINO : {s['destino'] or ''}")
    p.drawString(455, y, f"FECHA VIAJE: {s['fecha_salida'] or ''}")
    y -= 11
    p.drawString(30, y, f"CANT. ASIENTOS : {capacidad}     CANT. EMBARCADOS : {len(pax_rows)}     NRO PÓLIZA : {s['poliza'] or ''}")
    p.drawString(455, y, f"HORA VIAJE: {s['hora_salida'] or ''}")

    # TABLA DE 60 ASIENTOS (ENCABEZADOS SIN SUPERPONERSE)
    y -= 14
    p.setFont("Helvetica-Bold", 6.6)
    p.rect(28, y - 3, 542, 13)
    p.drawString(31, y, "Asi")
    p.drawString(52, y, "APELLIDOS Y NOMBRES")
    p.drawString(226, y, "Edad")
    p.drawString(248, y, "N° Documento")
    p.drawString(303, y, "Nro Celular")
    p.drawString(355, y, "DESTINO")
    p.drawString(416, y, "Serie-Nro Boleto")
    p.drawString(480, y, "IMPORTE")
    p.drawString(520, y, "Observac.")

    y -= 11.5
    p.setFont("Helvetica", 6.7)
    for nro in range(1, capacidad + 1):
        p.drawString(32, y, str(nro))
        if nro in pax_por_asiento:
            r = pax_por_asiento[nro]
            p.drawString(52, y, (r["nombre_cliente"] or "")[:33])
            p.drawString(231, y, str(r.get("edad") or ""))
            p.drawString(250, y, str(r["doc_cliente"] or ""))
            p.drawString(305, y, str(r["celular"] or ""))
            p.drawString(358, y, (r["destino_final"] or "")[:13])
            p.drawString(416, y, f"{r['serie']}-{r['numero']:05d}")
            p.drawString(480, y, f"S/   {r['importe']:.2f}")
            if r["forma_pago"] == "RESERVA":
                p.drawString(520, y, "RESERVA")
        y -= 10.2

    # PIE DE PÁGINA CON FIRMAS Y TOTAL
    y_pie = 34
    p.line(55, y_pie + 12, 175, y_pie + 12)
    p.setFont("Helvetica-Bold", 7.5)
    p.drawCentredString(115, y_pie + 2, "V°B° EMPRESA")

    p.line(250, y_pie + 12, 370, y_pie + 12)
    p.drawCentredString(310, y_pie + 2, "CONDUCTOR")

    p.setFont("Helvetica-Bold", 8.5)
    p.drawString(420, y_pie + 2, f"S/    {total_importe:.2f}")
    p.drawString(495, y_pie + 2, "TRANSPORTISTA")

    p.showPage()
    p.save()
    buf.seek(0)
    return StreamingResponse(buf, media_type="application/pdf")

# --- MÓDULO PERSONAL Y CONDUCTORES ---
def asegurar_tabla_personal():
    conn = get_db()
    conn.execute("""
    CREATE TABLE IF NOT EXISTS personal (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        nro_documento TEXT UNIQUE,
        apellidos_nombres TEXT,
        cargo TEXT,
        clave TEXT DEFAULT '1234',
        activo INTEGER DEFAULT 1
    )""")
    if conn.execute("SELECT COUNT(*) FROM personal").fetchone()[0] == 0:
        conn.executemany(
            "INSERT INTO personal (nro_documento, apellidos_nombres, cargo, clave) VALUES (?, ?, ?, ?)",
            [
                ("45310286", "TARAZONA PARINA JUNIOR GEREMIAS", "ADMINISTRADOR", "1234"),
                ("M46892692", "ATENCIA ÑAUPARI JHONATAN JESUS", "CONDUCTOR", ""),
                ("Q42023155", "SOTO BETETA RAUL ALEX", "CONDUCTOR", ""),
                ("43751005", "ALVAREZ BERROSPI YOSSI SOLEDAD", "VENTAS", "1234"),
            ],
        )
    conn.commit()
    conn.close()

asegurar_tabla_personal()

def asegurar_color_personal():
    conn = get_db()
    cols = [r[1] for r in conn.execute("PRAGMA table_info(personal)").fetchall()]
    if "color" not in cols:
        conn.execute("ALTER TABLE personal ADD COLUMN color TEXT DEFAULT '#9d4edd'")
    conn.commit()
    conn.close()

asegurar_color_personal()

class PersonalDatos(BaseModel):
    id: Optional[int] = None
    nro_documento: str
    apellidos_nombres: str
    cargo: str
    clave: Optional[str] = "1234"
    color: Optional[str] = "#9d4edd"

@app.get("/api/personal")
def listar_personal(q: str = ""):
    conn = get_db()
    if q.strip():
        like = f"%{q.strip().upper()}%"
        rows = conn.execute(
            "SELECT * FROM personal WHERE nro_documento LIKE ? OR apellidos_nombres LIKE ? ORDER BY apellidos_nombres",
            (like, like),
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM personal ORDER BY apellidos_nombres").fetchall()
    conn.close()
    return [dict(r) for r in rows]

@app.post("/api/personal/guardar")
def guardar_personal(data: PersonalDatos):
    conn = get_db()
    try:
        if data.id:
            conn.execute(
                "UPDATE personal SET nro_documento=?, apellidos_nombres=?, cargo=?, clave=?, color=? WHERE id=?",
                (data.nro_documento.strip().upper(), data.apellidos_nombres.strip().upper(),
                 data.cargo.upper(), data.clave or "1234", data.color or "#9d4edd", data.id),
            )
        else:
            conn.execute(
                "INSERT INTO personal (nro_documento, apellidos_nombres, cargo, clave, color) VALUES (?, ?, ?, ?, ?)",
                (data.nro_documento.strip().upper(), data.apellidos_nombres.strip().upper(),
                 data.cargo.upper(), data.clave or "1234", data.color or "#9d4edd"),
            )
        conn.commit()
    except sqlite3.IntegrityError:
        conn.close()
        raise HTTPException(status_code=400, detail="Ese Nro de Documento / Licencia ya está registrado")
    conn.close()
    return {"ok": True}

# --- MÓDULO OFICINA - EQUIPO Y COLORES ---
def asegurar_columnas_oficina():
    conn = get_db()
    cols = [r[1] for r in conn.execute("PRAGMA table_info(oficina)").fetchall()]
    nuevas = [
        ("direccion", "TEXT DEFAULT ''"),
        ("telefonos", "TEXT DEFAULT ''"),
        ("cod_local", "TEXT DEFAULT '0000'"),
        ("tipo_oficina", "TEXT DEFAULT 'TERMINAL'"),
        ("color", "TEXT DEFAULT '#f4a261'"),
        ("serie_pasaje", "TEXT DEFAULT 'B001'"),
        ("serie_encomienda", "TEXT DEFAULT 'B002'"),
    ]
    for col, tipo in nuevas:
        if col not in cols:
            conn.execute(f"ALTER TABLE oficina ADD COLUMN {col} {tipo}")

    conn.execute("UPDATE oficina SET color='#9d4edd', serie_pasaje='H001', serie_encomienda='H002', direccion='JR. SAN FAUSTO 800' WHERE id=1")
    conn.execute("UPDATE oficina SET color='#adb5bd', serie_pasaje='L001', serie_encomienda='L002', direccion='AV. 28 DE JULIO 1540' WHERE id=2")
    conn.execute("UPDATE oficina SET color='#ff9f1c', serie_pasaje='P001', serie_encomienda='P002', direccion='AV. CENTENARIO KM 4.5' WHERE id=3")
    conn.commit()
    conn.close()

asegurar_columnas_oficina()

class OficinaDatos(BaseModel):
    id: Optional[int] = None
    ciudad: str
    nombre: str
    direccion: str = ""
    telefonos: str = ""
    cod_local: str = "0000"
    tipo_oficina: str = "TERMINAL"
    color: str = "#f4a261"
    serie_pasaje: str = "B001"
    serie_encomienda: str = "B002"

@app.get("/api/oficinas")
def listar_oficinas(q: str = ""):
    conn = get_db()
    if q.strip():
        like = f"%{q.strip().upper()}%"
        rows = conn.execute(
            "SELECT * FROM oficina WHERE ciudad LIKE ? OR nombre LIKE ? ORDER BY ciudad, nombre",
            (like, like),
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM oficina ORDER BY ciudad, nombre").fetchall()
    conn.close()
    return [dict(r) for r in rows]

@app.post("/api/oficinas/guardar")
def guardar_oficina(data: OficinaDatos):
    conn = get_db()
    if data.id:
        conn.execute(
            """UPDATE oficina SET ciudad=?, nombre=?, direccion=?, telefonos=?, cod_local=?,
               tipo_oficina=?, color=?, serie_pasaje=?, serie_encomienda=? WHERE id=?""",
            (data.ciudad.upper(), data.nombre.upper(), data.direccion.upper(), data.telefonos,
             data.cod_local, data.tipo_oficina.upper(), data.color, data.serie_pasaje.upper(),
             data.serie_encomienda.upper(), data.id),
        )
    else:
        conn.execute(
            """INSERT INTO oficina (ciudad, nombre, direccion, telefonos, cod_local, tipo_oficina, color, serie_pasaje, serie_encomienda)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (data.ciudad.upper(), data.nombre.upper(), data.direccion.upper(), data.telefonos,
             data.cod_local, data.tipo_oficina.upper(), data.color, data.serie_pasaje.upper(),
             data.serie_encomienda.upper()),
        )
    conn.commit()
    conn.close()
    return {"ok": True}

# --- ASIGNACIÓN DE PERSONAL / EQUIPO A CADA OFICINA ---
def asegurar_tabla_oficina_equipo():
    conn = get_db()
    conn.execute("""
    CREATE TABLE IF NOT EXISTS oficina_equipo (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        id_oficina INTEGER,
        id_personal INTEGER,
        nombre_equipo TEXT,
        serie_pasaje TEXT,
        serie_encomienda TEXT
    )""")
    conn.commit()
    conn.close()

asegurar_tabla_oficina_equipo()

class EquipoOficinaDatos(BaseModel):
    id_oficina: int
    id_personal: int
    nombre_equipo: str = "CAJA 1"
    serie_pasaje: str = "B001"
    serie_encomienda: str = "B002"

@app.get("/api/oficinas/{id_oficina}/equipos")
def listar_equipos_oficina(id_oficina: int):
    conn = get_db()
    rows = conn.execute("""
        SELECT oe.*, p.apellidos_nombres, p.cargo, p.nro_documento
        FROM oficina_equipo oe
        LEFT JOIN personal p ON oe.id_personal = p.id
        WHERE oe.id_oficina = ?
    """, (id_oficina,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]

@app.post("/api/oficinas/equipos/asignar")
def asignar_equipo_oficina(data: EquipoOficinaDatos):
    conn = get_db()
    conn.execute("""
        INSERT INTO oficina_equipo (id_oficina, id_personal, nombre_equipo, serie_pasaje, serie_encomienda)
        VALUES (?, ?, ?, ?, ?)
    """, (data.id_oficina, data.id_personal, data.nombre_equipo.upper(), data.serie_pasaje.upper(), data.serie_encomienda.upper()))
    conn.commit()
    conn.close()
    return {"ok": True}

@app.delete("/api/oficinas/equipos/{id_eq}")
def quitar_equipo_oficina(id_eq: int):
    conn = get_db()
    conn.execute("DELETE FROM oficina_equipo WHERE id = ?", (id_eq,))
    conn.commit()
    conn.close()
    return {"ok": True}
# --- MÓDULO PROGRAMACIÓN DE SALIDAS (TARIFAS POR PISO/SUBRUTA Y HORAS POR OFICINA) ---
def asegurar_tablas_programacion():
    conn = get_db()
    cols = [r[1] for r in conn.execute("PRAGMA table_info(salida)").fetchall()]
    for col, tipo in [
        ("como_se_imprime", "TEXT DEFAULT ''"),
        ("tipo_servicio", "TEXT DEFAULT 'VIP'"),
    ]:
        if col not in cols:
            conn.execute(f"ALTER TABLE salida ADD COLUMN {col} {tipo}")

    conn.execute("""
    CREATE TABLE IF NOT EXISTS salida_tarifa (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        id_salida INTEGER,
        subruta TEXT,
        precio_piso1 REAL DEFAULT 90.0,
        precio_piso2 REAL DEFAULT 60.0
    )""")
    conn.execute("""
    CREATE TABLE IF NOT EXISTS salida_hora_oficina (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        id_salida INTEGER,
        id_oficina INTEGER,
        hora_oficina TEXT DEFAULT '08:00 PM'
    )""")
    conn.commit()
    conn.close()

asegurar_tablas_programacion()

class TarifaItem(BaseModel):
    subruta: str
    precio_piso1: float
    precio_piso2: float

class HoraOficinaItem(BaseModel):
    id_oficina: int
    hora_oficina: str

class SalidaCompletaDatos(BaseModel):
    id: Optional[int] = None
    origen: str
    destino: str
    como_se_imprime: str = ""
    tipo_servicio: str = "VIP"
    fecha_salida: str
    hora_salida: str
    id_bus: int
    conductor1: str = ""
    licencia1: str = ""
    tarifas: list[TarifaItem] = []
    horas_oficinas: list[HoraOficinaItem] = []

@app.get("/api/salidas-filtradas")
def filtrar_salidas(fecha: str = "", origen: str = ""):
    conn = get_db()
    sql = """
        SELECT s.*, b.flota, b.placa, b.capacidad
        FROM salida s LEFT JOIN bus b ON s.id_bus = b.id
        WHERE 1=1
    """
    params = []
    if fecha.strip():
        sql += " AND s.fecha_salida = ?"
        params.append(fecha.strip())
    if origen.strip():
        sql += " AND s.origen = ?"
        params.append(origen.strip().upper())
    sql += " ORDER BY s.id DESC"
    rows = [dict(r) for r in conn.execute(sql, params).fetchall()]

    for r in rows:
        hrs = conn.execute("""
            SELECT sho.hora_oficina, o.nombre
            FROM salida_hora_oficina sho LEFT JOIN oficina o ON sho.id_oficina = o.id
            WHERE sho.id_salida = ?
        """, (r["id"],)).fetchall()
        r["resumen_horas"] = " ".join([f"({h['nombre']} {h['hora_oficina']})" for h in hrs])
    conn.close()
    return rows

@app.get("/api/salidas/{id_salida}/detalle")
def detalle_salida(id_salida: int):
    conn = get_db()
    s = conn.execute("SELECT * FROM salida WHERE id = ?", (id_salida,)).fetchone()
    if not s:
        conn.close()
        raise HTTPException(status_code=404, detail="Salida no encontrada")
    tarifas = [dict(r) for r in conn.execute("SELECT * FROM salida_tarifa WHERE id_salida = ?", (id_salida,)).fetchall()]
    horas = [dict(r) for r in conn.execute("""
        SELECT o.id AS id_oficina, o.ciudad, o.nombre, COALESCE(sho.hora_oficina, s.hora_salida) AS hora_oficina
        FROM oficina o
        INNER JOIN salida s ON s.id = ?
        LEFT JOIN salida_hora_oficina sho ON sho.id_oficina = o.id AND sho.id_salida = s.id
        ORDER BY o.ciudad, o.nombre
    """, (id_salida,)).fetchall()]
    conn.close()
    return {"salida": dict(s), "tarifas": tarifas, "horas_oficinas": horas}

@app.post("/api/salidas/guardar-completo")
def guardar_salida_completa(data: SalidaCompletaDatos):
    conn = get_db()
    cur = conn.cursor()
    como_imp = data.como_se_imprime.strip().upper() or data.destino.strip().upper()
    if data.id:
        cur.execute("""
            UPDATE salida SET origen=?, destino=?, como_se_imprime=?, tipo_servicio=?,
            fecha_salida=?, hora_salida=?, id_bus=?, conductor1=?, licencia1=? WHERE id=?
        """, (data.origen.upper(), data.destino.upper(), como_imp, data.tipo_servicio.upper(),
              data.fecha_salida.strip(), data.hora_salida.upper(), data.id_bus,
              data.conductor1.upper(), data.licencia1.upper(), data.id))
        id_sal = data.id
    else:
        cur.execute("""
            INSERT INTO salida (origen, destino, como_se_imprime, tipo_servicio, fecha_salida, hora_salida, id_bus, conductor1, licencia1)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (data.origen.upper(), data.destino.upper(), como_imp, data.tipo_servicio.upper(),
              data.fecha_salida.strip(), data.hora_salida.upper(), data.id_bus,
              data.conductor1.upper(), data.licencia1.upper()))
        id_sal = cur.lastrowid
        cur.execute("UPDATE salida SET nro_manifiesto = ? WHERE id = ?", (f"MAN-{id_sal:05d}", id_sal))

    cur.execute("DELETE FROM salida_tarifa WHERE id_salida = ?", (id_sal,))
    for t in data.tarifas:
        if t.subruta.strip():
            cur.execute("INSERT INTO salida_tarifa (id_salida, subruta, precio_piso1, precio_piso2) VALUES (?, ?, ?, ?)",
                        (id_sal, t.subruta.strip().upper(), t.precio_piso1, t.precio_piso2))

    cur.execute("DELETE FROM salida_hora_oficina WHERE id_salida = ?", (id_sal,))
    for h in data.horas_oficinas:
        cur.execute("INSERT INTO salida_hora_oficina (id_salida, id_oficina, hora_oficina) VALUES (?, ?, ?)",
                    (id_sal, h.id_oficina, h.hora_oficina.strip().upper()))

    conn.commit()
    conn.close()
    return {"ok": True, "id_salida": id_sal}

# --- MÓDULO FLOTA - BUS ---
def asegurar_columnas_bus():
    conn = get_db()
    cols = [r[1] for r in conn.execute("PRAGMA table_info(bus)").fetchall()]
    for col, tipo in [
        ("carroceria", "TEXT DEFAULT 'MARCOPOLO'"),
        ("nro_pisos", "INTEGER DEFAULT 2"),
        ("vence_soat", "TEXT DEFAULT ''"),
        ("activo", "INTEGER DEFAULT 1"),
    ]:
        if col not in cols:
            conn.execute(f"ALTER TABLE bus ADD COLUMN {col} {tipo}")
    conn.commit()
    conn.close()

asegurar_columnas_bus()

class BusCompletoDatos(BaseModel):
    id: Optional[int] = None
    flota: str
    placa: str
    marca: str = "MERCEDES BENZ"
    carroceria: str = "MARCOPOLO"
    nro_pisos: int = 2
    capacidad: int = 60
    tuc: str = ""
    poliza: str = ""
    vence_soat: str = ""

@app.get("/api/buses")
def listar_buses(q: str = ""):
    conn = get_db()
    if q.strip():
        like = f"%{q.strip().upper()}%"
        rows = conn.execute(
            "SELECT * FROM bus WHERE flota LIKE ? OR placa LIKE ? ORDER BY flota, placa",
            (like, like),
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM bus ORDER BY flota, placa").fetchall()
    conn.close()
    return [dict(r) for r in rows]

@app.post("/api/buses/guardar")
def guardar_bus_completo(data: BusCompletoDatos):
    conn = get_db()
    try:
        if data.id:
            conn.execute("""
                UPDATE bus SET flota=?, placa=?, marca=?, carroceria=?, nro_pisos=?,
                capacidad=?, tuc=?, poliza=?, vence_soat=? WHERE id=?
            """, (data.flota.strip().upper(), data.placa.strip().upper(), data.marca.strip().upper(),
                  data.carroceria.strip().upper(), data.nro_pisos, data.capacidad,
                  data.tuc.strip().upper(), data.poliza.strip().upper(), data.vence_soat.strip(), data.id))
        else:
            conn.execute("""
                INSERT INTO bus (flota, placa, marca, carroceria, nro_pisos, capacidad, tuc, poliza, vence_soat)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (data.flota.strip().upper(), data.placa.strip().upper(), data.marca.strip().upper(),
                  data.carroceria.strip().upper(), data.nro_pisos, data.capacidad,
                  data.tuc.strip().upper(), data.poliza.strip().upper(), data.vence_soat.strip()))
        conn.commit()
    except sqlite3.IntegrityError:
        conn.close()
        raise HTTPException(status_code=400, detail="Esa PLACA ya está registrada en otro bus")
    conn.close()
    return {"ok": True}
# --- DISEÑADOR DE CROQUIS PERSONALIZADO POR BUS ---
def asegurar_croquis_bus():
    conn = get_db()
    cols = [r[1] for r in conn.execute("PRAGMA table_info(bus)").fetchall()]
    nuevas = [
        ("propietario", "TEXT DEFAULT 'XJP MULTISERVICIOS'"),
        ("pasaje_pct", "REAL DEFAULT 0.0"),
        ("encomienda_pct", "REAL DEFAULT 0.0"),
        ("vence_poliza", "TEXT DEFAULT ''"),
        ("vence_revision", "TEXT DEFAULT ''"),
        ("estado_bus", "TEXT DEFAULT 'ACTIVO'"),
        ("mapa_piso2", "TEXT DEFAULT ''"),
        ("mapa_piso1", "TEXT DEFAULT ''"),
    ]
    for col, tipo in nuevas:
        if col not in cols:
            conn.execute(f"ALTER TABLE bus ADD COLUMN {col} {tipo}")
    conn.commit()
    conn.close()

asegurar_croquis_bus()

class BusDisenoDatos(BaseModel):
    id: Optional[int] = None
    estado_bus: str = "ACTIVO"
    flota: str
    placa: str
    nro_pisos: int = 2
    marca: str = "MERCEDES BENZ"
    carroceria: str = "MARCOPOLO"
    tuc: str = ""
    propietario: str = ""
    pasaje_pct: float = 0.0
    encomienda_pct: float = 0.0
    poliza: str = ""
    vence_poliza: str = ""
    vence_soat: str = ""
    vence_revision: str = ""
    mapa_piso2: str = ""
    mapa_piso1: str = ""

@app.post("/api/buses/guardar-diseno")
def guardar_bus_diseno(data: BusDisenoDatos):
    conn = get_db()
    # Contar cuántos asientos numéricos tiene el mapa
    celdas = (data.mapa_piso2 + "," + data.mapa_piso1).split(",")
    asientos_num = [c.strip().lstrip(".-") for c in celdas if c.strip().lstrip(".-").isdigit()]
    cap = len(asientos_num) if len(asientos_num) > 0 else 60

    try:
        if data.id:
            conn.execute("""
                UPDATE bus SET estado_bus=?, flota=?, placa=?, nro_pisos=?, marca=?, carroceria=?,
                tuc=?, propietario=?, pasaje_pct=?, encomienda_pct=?, poliza=?, vence_poliza=?,
                vence_soat=?, vence_revision=?, capacidad=?, mapa_piso2=?, mapa_piso1=? WHERE id=?
            """, (data.estado_bus, data.flota.upper(), data.placa.upper(), data.nro_pisos,
                  data.marca.upper(), data.carroceria.upper(), data.tuc.upper(), data.propietario.upper(),
                  data.pasaje_pct, data.encomienda_pct, data.poliza.upper(), data.vence_poliza,
                  data.vence_soat, data.vence_revision, cap, data.mapa_piso2.upper(), data.mapa_piso1.upper(), data.id))
        else:
            conn.execute("""
                INSERT INTO bus (estado_bus, flota, placa, nro_pisos, marca, carroceria, tuc, propietario,
                pasaje_pct, encomienda_pct, poliza, vence_poliza, vence_soat, vence_revision, capacidad, mapa_piso2, mapa_piso1)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (data.estado_bus, data.flota.upper(), data.placa.upper(), data.nro_pisos,
                  data.marca.upper(), data.carroceria.upper(), data.tuc.upper(), data.propietario.upper(),
                  data.pasaje_pct, data.encomienda_pct, data.poliza.upper(), data.vence_poliza,
                  data.vence_soat, data.vence_revision, cap, data.mapa_piso2.upper(), data.mapa_piso1.upper()))
        conn.commit()
    except sqlite3.IntegrityError:
        conn.close()
        raise HTTPException(status_code=400, detail="Esa PLACA ya existe")
    conn.close()
    return {"ok": True}

# --- CONSULTA AUTOMÁTICA DNI / RUC (RENIEC / SUNAT + CACHÉ LOCAL) ---
import urllib.request
import json

def asegurar_tabla_clientes():
    conn = get_db()
    conn.execute("""
    CREATE TABLE IF NOT EXISTS clientes_padron (
        doc TEXT PRIMARY KEY,
        nombre TEXT,
        direccion TEXT DEFAULT ''
    )""")
    conn.commit()
    conn.close()

asegurar_tabla_clientes()

@app.get("/api/consultar-doc/{doc}")
def consultar_documento(doc: str):
    doc = doc.strip()
    conn = get_db()

    # 1. Buscar primero en el padrón local (no gasta peticiones de tu API)
    local = conn.execute("SELECT nombre, direccion FROM clientes_padron WHERE doc = ?", (doc,)).fetchone()
    if local and local["nombre"]:
        conn.close()
        return {"ok": True, "fuente": "LOCAL", "nombre": local["nombre"], "direccion": local["direccion"]}

    # 2. Buscar en comprobantes emitidos anteriormente
    prev = conn.execute("SELECT nombre_cliente FROM comprobante WHERE doc_cliente = ? LIMIT 1", (doc,)).fetchone()
    if prev and prev["nombre_cliente"]:
        conn.execute("INSERT OR REPLACE INTO clientes_padron (doc, nombre) VALUES (?, ?)", (doc, prev["nombre_cliente"]))
        conn.commit()
        conn.close()
        return {"ok": True, "fuente": "HISTORIAL", "nombre": prev["nombre_cliente"], "direccion": ""}

    # 3. Buscar en personal registrado
    pers = conn.execute("SELECT apellidos_nombres FROM personal WHERE nro_documento = ?", (doc,)).fetchone()
    if pers and pers["apellidos_nombres"]:
        conn.close()
        return {"ok": True, "fuente": "PERSONAL", "nombre": pers["apellidos_nombres"], "direccion": ""}

    # 4. Consultar API oficial DECOLECTA (RENIEC / SUNAT)
    API_TOKEN = "sk_23401.h8buYLqMZncVfuhApPob4tCAyJEC3TZ5"
    url = ""
    base_api = "https://api." + "decolecta" + "." + "com/v1"
    if len(doc) == 8:
        url = f"{base_api}/reniec/dni?numero={doc}"
    elif len(doc) == 11:
        url = f"{base_api}/sunat/ruc?numero={doc}"

    if url:
        try:
            req = urllib.request.Request(url, headers={
                "Authorization": f"Bearer {API_TOKEN}",
                "Accept": "application/json",
                "User-Agent": "Mozilla/5.0"
            })
            with urllib.request.urlopen(req, timeout=5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                # Decolecta devuelve full_name / first_name + last_names para DNI, y razon_social para RUC
                nombre = (
                    data.get("full_name")
                    or data.get("razon_social")
                    or data.get("nombre_completo")
                    or f"{data.get('first_last_name', '')} {data.get('second_last_name', '')} {data.get('first_name', '')}".strip()
                )
                direccion = data.get("direccion") or data.get("address") or ""
                if nombre:
                    conn.execute(
                        "INSERT OR REPLACE INTO clientes_padron (doc, nombre, direccion) VALUES (?, ?, ?)",
                        (doc, nombre.upper(), direccion.upper()),
                    )
                    conn.commit()
                    conn.close()
                    return {"ok": True, "fuente": "RENIEC/SUNAT", "nombre": nombre.upper(), "direccion": direccion.upper()}
        except Exception:
            pass

    conn.close()
    return {"ok": False, "nombre": "", "direccion": ""}

# --- MÓDULO DE INICIO DE SESIÓN (LOGIN POR USUARIO Y CLAVE) ---
class LoginDatos(BaseModel):
    usuario: str
    clave: str

@app.post("/api/login")
def iniciar_sesion(data: LoginDatos):
    conn = get_db()
    user = conn.execute(
        """SELECT * FROM personal
           WHERE (nro_documento = ? OR apellidos_nombres = ?)
             AND clave = ?
             AND activo = 1
             AND cargo IN ('ADMINISTRADOR', 'VENTAS')""",
        (data.usuario.strip().upper(), data.usuario.strip().upper(), data.clave.strip()),
    ).fetchone()
    if not user:
        conn.close()
        raise HTTPException(status_code=401, detail="DNI/Usuario o clave incorrectos (o sin permiso de acceso)")

    u_dict = dict(user)
    asig = conn.execute(
        "SELECT id_oficina FROM oficina_equipo WHERE id_personal = ? LIMIT 1",
        (u_dict["id"],),
    ).fetchone()
    u_dict["id_oficina_asignada"] = asig["id_oficina"] if asig else None
    conn.close()
    return {"ok": True, "usuario": u_dict}

# --- ACCIONES SOBRE BOLETO VENDIDO (CAMBIAR ASIENTO, POSTERGAR, MODIFICAR) ---
class EditarPasajeDatos(BaseModel):
    doc_cliente: str
    nombre_cliente: str
    edad: str = ""
    celular: str = ""
    destino_final: str
    forma_pago: str
    importe: float
    usuario: str = ""

class CambiarAsientoDatos(BaseModel):
    nuevo_asiento: int
    nuevo_piso: int = 1

class PostergarDatos(BaseModel):
    id_nueva_salida: Optional[int] = None
    nuevo_asiento: Optional[int] = None
    indefinida: bool = False
    usuario: str = ""

@app.put("/api/pasajes/{id_comp}/modificar")
def modificar_pasaje(id_comp: int, data: EditarPasajeDatos):
    conn = get_db()
    actual = conn.execute("SELECT importe FROM comprobante WHERE id = ?", (id_comp,)).fetchone()
    if not actual:
        conn.close()
        raise HTTPException(status_code=404, detail="Boleto no encontrado")

    # Si cambió el importe, verificar que sea ADMINISTRADOR
    if round(float(data.importe), 2) != round(float(actual["importe"] or 0), 2):
        usr_limpio = data.usuario.split("(")[0].strip().upper()
        row_usr = conn.execute(
            "SELECT cargo FROM personal WHERE UPPER(TRIM(apellidos_nombres)) = ? AND activo = 1",
            (usr_limpio,),
        ).fetchone()
        if not row_usr or str(row_usr["cargo"] or "").strip().upper() != "ADMINISTRADOR":
            conn.close()
            raise HTTPException(
                status_code=403,
                detail="Solo el ADMINISTRADOR puede modificar el precio de un pasaje ya vendido.",
            )

    conn.execute(
        """UPDATE comprobante SET doc_cliente=?, nombre_cliente=?, edad=?,
           celular=?, destino_final=?, forma_pago=?, importe=? WHERE id=?""",
        (data.doc_cliente.strip(), data.nombre_cliente.strip().upper(),
         str(data.edad or "").strip(), data.celular.strip(),
         data.destino_final.strip().upper(), data.forma_pago, data.importe, id_comp),
    )
    conn.commit()
    conn.close()
    return {"ok": True}

@app.post("/api/pasajes/{id_comp}/cambiar-asiento")
def cambiar_asiento_pasaje(id_comp: int, data: CambiarAsientoDatos):
    conn = get_db()
    c = conn.execute("SELECT id_salida FROM comprobante WHERE id = ?", (id_comp,)).fetchone()
    if not c:
        conn.close()
        raise HTTPException(status_code=404, detail="Boleto no encontrado")
    ocupado = conn.execute(
        "SELECT id FROM comprobante WHERE id_salida = ? AND asiento = ? AND modalidad = 1",
        (c["id_salida"], data.nuevo_asiento),
    ).fetchone()
    if ocupado:
        conn.close()
        raise HTTPException(status_code=400, detail=f"El asiento {data.nuevo_asiento} ya está ocupado")
    conn.execute(
        "UPDATE comprobante SET asiento = ?, piso = ?, descripcion = ? WHERE id = ?",
        (data.nuevo_asiento, data.nuevo_piso, f"PASAJE ASIENTO {data.nuevo_asiento}", id_comp),
    )
    conn.commit()
    conn.close()
    return {"ok": True}

@app.post("/api/pasajes/{id_comp}/postergar")
def postergar_pasaje(id_comp: int, data: PostergarDatos):
    verificar_administrador(data.usuario)
    conn = get_db()
    if data.indefinida:
        conn.execute("UPDATE comprobante SET id_salida = 0, asiento = 0, forma_pago = 'POSTERGADO' WHERE id = ?", (id_comp,))
    else:
        ocupado = conn.execute(
            "SELECT id FROM comprobante WHERE id_salida = ? AND asiento = ? AND modalidad = 1",
            (data.id_nueva_salida, data.nuevo_asiento),
        ).fetchone()
        if ocupado:
            conn.close()
            raise HTTPException(status_code=400, detail=f"El asiento {data.nuevo_asiento} ya está ocupado en esa salida")
        conn.execute(
            "UPDATE comprobante SET id_salida = ?, asiento = ?, descripcion = ? WHERE id = ?",
            (data.id_nueva_salida, data.nuevo_asiento, f"PASAJE ASIENTO {data.nuevo_asiento}", id_comp),
        )
    conn.commit()
    conn.close()
    return {"ok": True}

# --- LISTADO Y BÚSQUEDA DE ENCOMIENDAS ---
@app.get("/api/encomiendas")
def listar_encomiendas(q: str = "", fecha: str = ""):
    conn = get_db()
    sql = """
        SELECT c.*, s.origen, s.fecha_salida, s.hora_salida, b.placa, o.nombre AS oficina_nombre
        FROM comprobante c
        LEFT JOIN salida s ON c.id_salida = s.id
        LEFT JOIN bus b ON s.id_bus = b.id
        LEFT JOIN oficina o ON c.id_oficina = o.id
        WHERE c.modalidad = 2
    """
    params = []
    if fecha.strip():
        sql += " AND c.fecha_registro LIKE ?"
        params.append(f"{fecha.strip()}%")
    if q.strip():
        like = f"%{q.strip().upper()}%"
        sql += " AND (c.doc_cliente LIKE ? OR c.nombre_cliente LIKE ? OR c.consignado LIKE ? OR c.serie || '-' || printf('%08d', c.numero) LIKE ?)"
        params.extend([like, like, like, like])
    sql += " ORDER BY c.id DESC LIMIT 100"
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]

# --- SEGURIDAD Y ENTREGA DE ENCOMIENDAS CON CLAVE ---
def asegurar_clave_encomienda():
    conn = get_db()
    cols = [r[1] for r in conn.execute("PRAGMA table_info(comprobante)").fetchall()]
    for col, tipo in [
        ("clave_recojo", "TEXT DEFAULT ''"),
        ("estado_entrega", "TEXT DEFAULT 'PENDIENTE'"),
        ("fecha_entrega", "TEXT DEFAULT ''"),
    ]:
        if col not in cols:
            conn.execute(f"ALTER TABLE comprobante ADD COLUMN {col} {tipo}")
    conn.commit()
    conn.close()

asegurar_clave_encomienda()

class EntregarEncomiendaDatos(BaseModel):
    clave: str
    forma_pago_cobro: Optional[str] = ""

@app.post("/api/encomiendas/{id_comp}/entregar")
def entregar_encomienda_con_clave(id_comp: int, data: EntregarEncomiendaDatos):
    conn = get_db()
    enc = conn.execute(
        "SELECT clave_recojo, estado_entrega, forma_pago, importe FROM comprobante WHERE id = ? AND modalidad = 2",
        (id_comp,),
    ).fetchone()
    if not enc:
        conn.close()
        raise HTTPException(status_code=404, detail="Encomienda no encontrada")
    if enc["estado_entrega"] == "ENTREGADO":
        conn.close()
        raise HTTPException(status_code=400, detail="Esta encomienda ya fue entregada anteriormente")

    clave_guardada = str(enc["clave_recojo"] or "").strip()
    if clave_guardada and data.clave.strip() != clave_guardada:
        conn.close()
        raise HTTPException(status_code=401, detail="CLAVE INCORRECTA — No se puede entregar la encomienda")

    ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    nuevo_pago = enc["forma_pago"]
    if enc["forma_pago"] == "CONTRAENTREGA":
        pago_recibido = (data.forma_pago_cobro or "EFECTIVO").strip().upper()
        nuevo_pago = f"CONTRAENTREGA ({pago_recibido})"

    conn.execute(
        "UPDATE comprobante SET estado_entrega = 'ENTREGADO', fecha_entrega = ?, forma_pago = ? WHERE id = ?",
        (ahora, nuevo_pago, id_comp),
    )
    conn.commit()
    conn.close()
    return {"ok": True, "fecha_entrega": ahora}

# --- REPORTE DE VENTAS POR USUARIO Y UNIDAD/BUS (PASAJES Y ENCOMIENDAS) ---
@app.get("/api/reportes/ventas-usuario")
def reporte_ventas_usuario(usuario_actual: str = "", filtro_vendedor: str = "", fecha: str = ""):
    try:
        usr_limpio = usuario_actual.split("(")[0].strip().upper()
        conn = get_db()

        row_usr = conn.execute(
            "SELECT cargo FROM personal WHERE apellidos_nombres = ? AND activo = 1",
            (usr_limpio,),
        ).fetchone()
        es_admin = bool(row_usr and str(row_usr["cargo"] or "").strip().upper() == "ADMINISTRADOR")

        vendedor_objetivo = filtro_vendedor.split("(")[0].strip().upper() if es_admin else usr_limpio

        params_base = []
        cond_usuario = ""
        if vendedor_objetivo:
            cond_usuario = " AND c.usuario_venta = ?"
            params_base.append(vendedor_objetivo)

        cond_fecha = ""
        if fecha.strip():
            cond_fecha = " AND SUBSTR(CAST(c.fecha_registro AS TEXT), 1, 10) = ?"
            params_base.append(fecha.strip()[:10])

        params_tuple = tuple(params_base)

        # 1. Pasajes agrupados por Bus/Unidad y Salida
        sql_pasajes = f"""
            SELECT
                COALESCE(b.flota, 'SIN FLOTA') || ' - ' || COALESCE(b.placa, 'SIN PLACA') AS unidad,
                COALESCE(s.origen, '') || ' -> ' || COALESCE(s.destino, '') || ' (' || COALESCE(s.fecha_salida, '') || ' ' || COALESCE(s.hora_salida, '') || ')' AS viaje,
                COALESCE(c.usuario_venta, 'SIN USUARIO') AS vendedor,
                COUNT(*) AS cantidad,
                COALESCE(SUM(CASE WHEN c.forma_pago = 'EFECTIVO' THEN c.importe ELSE 0 END), 0) AS efectivo,
                COALESCE(SUM(CASE WHEN c.forma_pago != 'EFECTIVO' THEN c.importe ELSE 0 END), 0) AS digital_otros,
                COALESCE(SUM(c.importe), 0) AS total
            FROM comprobante c
            LEFT JOIN salida s ON c.id_salida = s.id
            LEFT JOIN bus b ON s.id_bus = b.id
            WHERE c.modalidad = 1
              AND c.forma_pago NOT IN ('RESERVA', 'POSTERGADO')
              {cond_usuario}
              {cond_fecha}
            GROUP BY b.flota, b.placa, s.origen, s.destino, s.fecha_salida, s.hora_salida, c.usuario_venta
            ORDER BY b.flota, b.placa, s.fecha_salida, s.hora_salida
        """
        pasajes_bus = [dict(r) for r in conn.execute(sql_pasajes, params_tuple).fetchall()]

        # 2. Encomiendas agrupadas por Bus/Unidad y Vendedor
        sql_enc = f"""
            SELECT
                COALESCE(b.flota, 'ENCOMIENDA') || ' - ' || COALESCE(b.placa, 'AGENCIA') AS unidad,
                COALESCE(c.usuario_venta, 'SIN USUARIO') AS vendedor,
                COUNT(*) AS cantidad,
                COALESCE(SUM(CASE WHEN c.forma_pago = 'EFECTIVO' THEN c.importe ELSE 0 END), 0) AS efectivo,
                COALESCE(SUM(CASE WHEN SUBSTR(c.forma_pago, 1, 13) = 'CONTRAENTREGA' THEN c.importe ELSE 0 END), 0) AS contraentrega,
                COALESCE(SUM(CASE WHEN c.forma_pago != 'EFECTIVO' AND SUBSTR(c.forma_pago, 1, 13) != 'CONTRAENTREGA' THEN c.importe ELSE 0 END), 0) AS digital_otros,
                COALESCE(SUM(c.importe), 0) AS total
            FROM comprobante c
            LEFT JOIN salida s ON c.id_salida = s.id
            LEFT JOIN bus b ON s.id_bus = b.id
            WHERE c.modalidad = 2
              {cond_usuario}
              {cond_fecha}
            GROUP BY b.flota, b.placa, c.usuario_venta
            ORDER BY b.flota, b.placa
        """
        encomiendas = [dict(r) for r in conn.execute(sql_enc, params_tuple).fetchall()]

        vendedores = []
        if es_admin:
            vendedores = [
                r["apellidos_nombres"]
                for r in conn.execute(
                    "SELECT apellidos_nombres FROM personal WHERE cargo IN ('ADMINISTRADOR', 'VENTAS') AND activo = 1 ORDER BY apellidos_nombres"
                ).fetchall()
            ]

        conn.close()
        total_pasajes = round(sum(float(x["total"] or 0) for x in pasajes_bus), 2)
        total_encomiendas = round(sum(float(x["total"] or 0) for x in encomiendas), 2)

        return {
            "es_admin": es_admin,
            "vendedor_mostrado": vendedor_objetivo or "TODOS LOS USUARIOS",
            "vendedores": vendedores,
            "pasajes_bus": pasajes_bus,
            "encomiendas": encomiendas,
            "totales": {
                "pasajes": total_pasajes,
                "encomiendas": total_encomiendas,
                "general": round(total_pasajes + total_encomiendas, 2),
            },
        }
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Error SQL: {str(e)}")
