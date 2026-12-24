"""
Builder for PPTX5 v4 (ES & EN) — Story-driven architecture starting from the LLM center (Einsof),
walking piece-by-piece with every piece image, causal connection & why, and closing with
why barrier-laden AI cowork wastes tokens and breaks human logic.
"""
from pathlib import Path
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN

BASE = Path(r"E:\SUITE\_______pptx")
IMG_CACHE = BASE / "imagenes" / "_png_cache"
COVER_IMG = BASE / "imagenes" / "pagina1.jpeg"

# Palette (Deep Navy / Slate / Cyan / Amber / Emerald / Coral)
BG = RGBColor(0x0B, 0x11, 0x20)
CARD = RGBColor(0x13, 0x1C, 0x31)
CARD_ALT = RGBColor(0x18, 0x24, 0x3D)
BORDER = RGBColor(0x28, 0x3A, 0x5E)
TEXT = RGBColor(0xF1, 0xF5, 0xF9)
MUTED = RGBColor(0x94, 0xA3, 0xB8)
CYAN = RGBColor(0x38, 0xBD, 0xF8)
EMERALD = RGBColor(0x34, 0xD3, 0x99)
AMBER = RGBColor(0xFB, 0xBF, 0x24)
CORAL = RGBColor(0xFB, 0x71, 0x85)
VIOLET = RGBColor(0xA7, 0x8B, 0xFA)


def img_path(name: str) -> Path:
    if name == "cover":
        return COVER_IMG
    p = IMG_CACHE / name
    if not p.exists():
        raise FileNotFoundError(f"Missing image: {p}")
    return p


def set_bg(slide, color=BG):
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = color


def add_rect(slide, x, y, w, h, fill_rgb, border_rgb=None, rounded=True):
    shape_type = MSO_SHAPE.ROUNDED_RECTANGLE if rounded else MSO_SHAPE.RECTANGLE
    sh = slide.shapes.add_shape(shape_type, Inches(x), Inches(y), Inches(w), Inches(h))
    if rounded:
        sh.adjustments[0] = 0.04
    sh.fill.solid()
    sh.fill.fore_color.rgb = fill_rgb
    if border_rgb:
        sh.line.color.rgb = border_rgb
        sh.line.width = Pt(1.2)
    else:
        sh.line.fill.background()
    return sh


def add_text(slide, x, y, w, h, text, size=14, bold=False, color=TEXT, align=PP_ALIGN.LEFT):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    p = tf.paragraphs[0]
    p.alignment = align
    r = p.add_run()
    r.text = text
    r.font.name = "Segoe UI"
    r.font.size = Pt(size)
    r.font.bold = bold
    r.font.color.rgb = color
    return tb


def add_bullets(slide, x, y, w, h, items, size=13, color=TEXT):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    for i, item in enumerate(items):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.space_after = Pt(7)
        if isinstance(item, tuple):
            lead, body = item
            r1 = p.add_run()
            r1.text = f"▸ {lead}: "
            r1.font.name = "Segoe UI"
            r1.font.size = Pt(size)
            r1.font.bold = True
            r1.font.color.rgb = CYAN
            r2 = p.add_run()
            r2.text = body
            r2.font.name = "Segoe UI"
            r2.font.size = Pt(size)
            r2.font.color.rgb = color
        else:
            r = p.add_run()
            r.text = f"▸ {item}"
            r.font.name = "Segoe UI"
            r.font.size = Pt(size)
            r.font.color.rgb = color
    return tb


def add_header_footer(slide, badge, title, subtitle, slide_num, total_slides, footer_label, accent=CYAN):
    add_rect(slide, 0.55, 0.25, 2.65, 0.30, CARD_ALT, accent)
    add_text(slide, 0.65, 0.28, 2.45, 0.24, badge, size=10, bold=True, color=accent, align=PP_ALIGN.CENTER)
    add_text(slide, 3.35, 0.20, 9.45, 0.42, title, size=22, bold=True, color=TEXT)
    add_text(slide, 0.55, 0.65, 12.25, 0.34, subtitle, size=12.5, bold=False, color=MUTED)
    add_rect(slide, 0.55, 1.03, 12.23, 0.02, BORDER, rounded=False)
    add_text(slide, 0.55, 7.08, 8.5, 0.28, footer_label, size=10, color=MUTED)
    add_text(slide, 10.5, 7.08, 2.28, 0.28, f"{slide_num} / {total_slides}", size=10, bold=True, color=MUTED, align=PP_ALIGN.RIGHT)


def add_cover(prs, data, total_slides, footer_label):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_bg(slide)
    add_rect(slide, 0.55, 0.45, 4.2, 0.34, CARD_ALT, CYAN)
    add_text(slide, 0.65, 0.50, 4.0, 0.25, data["badge"], size=10.5, bold=True, color=CYAN, align=PP_ALIGN.CENTER)
    add_text(slide, 0.55, 1.00, 5.75, 1.55, data["title"], size=30, bold=True, color=TEXT)
    add_text(slide, 0.55, 2.65, 5.75, 1.15, data["subtitle"], size=14.5, color=MUTED)

    add_rect(slide, 0.55, 3.95, 5.75, 2.65, CARD, BORDER)
    add_text(slide, 0.80, 4.12, 5.25, 0.32, data["box_title"], size=13, bold=True, color=AMBER)
    add_bullets(slide, 0.80, 4.50, 5.25, 1.95, data["bullets"], size=12.5)

    # Cover image frame
    add_rect(slide, 6.55, 0.95, 6.23, 5.65, CARD, CYAN)
    slide.shapes.add_picture(str(img_path(data["img"])), Inches(6.70), Inches(1.30), width=Inches(5.93))
    add_text(slide, 6.70, 5.85, 5.93, 0.60, data["img_caption"], size=11.5, color=MUTED, align=PP_ALIGN.CENTER)

    add_text(slide, 0.55, 7.08, 8.5, 0.28, footer_label, size=10, color=MUTED)
    add_text(slide, 10.5, 7.08, 2.28, 0.28, f"1 / {total_slides}", size=10, bold=True, color=MUTED, align=PP_ALIGN.RIGHT)


def add_glossary_or_summary(prs, data, slide_num, total_slides, footer_label):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_bg(slide)
    accent = data.get("accent", CYAN)
    add_header_footer(slide, data["badge"], data["title"], data["subtitle"], slide_num, total_slides, footer_label, accent)

    # Left card
    add_rect(slide, 0.55, 1.22, 5.95, 5.55, CARD, BORDER)
    add_text(slide, 0.80, 1.40, 5.45, 0.35, data["left_title"], size=15, bold=True, color=data.get("left_color", CYAN))
    add_bullets(slide, 0.80, 1.85, 5.45, 4.75, data["left_bullets"], size=13)

    # Right card
    add_rect(slide, 6.83, 1.22, 5.95, 5.55, CARD, BORDER)
    add_text(slide, 7.08, 1.40, 5.45, 0.35, data["right_title"], size=15, bold=True, color=data.get("right_color", EMERALD))
    add_bullets(slide, 7.08, 1.85, 5.45, 4.75, data["right_bullets"], size=13)


def add_piece_slide(prs, data, slide_num, total_slides, footer_label):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_bg(slide)
    accent = data.get("accent", CYAN)
    add_header_footer(slide, data["badge"], data["title"], data["subtitle"], slide_num, total_slides, footer_label, accent)

    # Left top card
    add_rect(slide, 0.55, 1.20, 5.65, 2.72, CARD, BORDER)
    add_text(slide, 0.78, 1.34, 5.20, 0.32, data["top_title"], size=14, bold=True, color=accent)
    add_bullets(slide, 0.78, 1.72, 5.20, 2.10, data["top_bullets"], size=12.5)

    # Left bottom card
    add_rect(slide, 0.55, 4.08, 5.65, 2.78, CARD, BORDER)
    add_text(slide, 0.78, 4.22, 5.20, 0.32, data["bot_title"], size=14, bold=True, color=data.get("bot_color", EMERALD))
    add_bullets(slide, 0.78, 4.60, 5.20, 2.15, data["bot_bullets"], size=12.5)

    # Right image frame (16:9 PNG: 6.13 x 3.45 in)
    add_rect(slide, 6.45, 1.20, 6.33, 4.30, CARD_ALT, accent)
    slide.shapes.add_picture(str(img_path(data["img"])), Inches(6.55), Inches(1.42), width=Inches(6.13))
    add_text(slide, 6.55, 5.02, 6.13, 0.36, data["img_caption"], size=11, color=MUTED, align=PP_ALIGN.CENTER)

    # Right bottom story-flow card
    add_rect(slide, 6.45, 5.66, 6.33, 1.20, CARD, BORDER)
    add_text(slide, 6.68, 5.78, 5.88, 0.28, data["flow_label"], size=11.5, bold=True, color=AMBER)
    add_text(slide, 6.68, 6.10, 5.88, 0.65, data["flow_text"], size=12.5, color=TEXT)


# ==============================================================================
# SPANISH DECK (28 SLIDES)
# ==============================================================================
SLIDES_ES = {
    "footer": "POLYDIM-EinsofOS · El Cuento del Rompecabezas (v4) · Independent Research (Ariel García Traba)",
    "cover": {
        "badge": "POLYDIM-EINSOF · GUÍA EN CUENTO",
        "title": "El Cuento de\nPOLYDIM-EinsofOS\nPieza por Pieza",
        "subtitle": "Empezamos desde el centro (el cerebro LLM) y recorremos cada pieza con su imagen, cómo se conecta, por qué existe y por qué poner barreras a la IA es un error.",
        "box_title": "Qué vas a descubrir en estas 28 láminas",
        "bullets": [
            ("Inicio en el Centro", "Todo arranca en el LLM (Einsof) y cómo piensa en números."),
            ("11 Piezas + Cowork", "Cada pieza con su imagen, su función y su conexión causal."),
            ("Clímax del Cuento", "Por qué el cowork con barreras quema tokens y vuelve loco al humano."),
        ],
        "img": "cover",
        "img_caption": "Mapa completo de la Suite POLYDIM-EinsofOS (Camino Soberano y Camino Híbrido).",
    },
    "glossary": {
        "badge": "CAPÍTULO 0 · DICCIONARIO",
        "title": "Antes de Empezar: 6 Palabras Simples",
        "subtitle": "Sin jerga rara: qué significa cada término que aparece en nuestro cuento",
        "left_title": "Cómo Piensa y Se Mide la IA",
        "left_color": CYAN,
        "left_bullets": [
            ("LLM (Cerebro de IA)", "El modelo central que razona. Adentro no usa palabras: usa listas enormes de números (vectores)."),
            ("Token (Pedacito de Texto)", "Cada sílaba o palabra que entra o sale de una IA privada se cobra y ocupa memoria."),
            ("Pesos Libres vs. Privados", "Libres: descargás el cerebro en tu PC ($0). Privados: alquilás el cerebro por internet (OpenAI, Gemini, Claude)."),
        ],
        "right_title": "Dónde Vive y Cómo Trabaja",
        "right_color": EMERALD,
        "right_bullets": [
            ("Memoria RAM / Caché KV", "El escritorio rápido donde la IA recuerda lo que acaba de pensar sin volver a leer todo desde cero."),
            ("Vector / Variedad de Stiefel", "Coordenadas exactas en el espacio matemático para que los números nunca se deformen ni mientan."),
            ("Cowork (Trabajo en Equipo)", "Cómo colaboran varias IAs con una persona. Sin barreras internas, fluye a velocidad de máquina."),
        ],
    },
    "pieces": [
        # Pieza 1: Einsof (S03-S04)
        {
            "badge": "CAPÍTULO 1 · EL CENTRO",
            "accent": CYAN,
            "title": "Pieza 1 · Einsof: El Centro del Cuento (Nuestro LLM)",
            "subtitle": "Todo cuento empieza por su protagonista: el cerebro de inteligencia artificial que vive en casa",
            "top_title": "¿Qué es Einsof y por qué inicia acá?",
            "top_bullets": [
                ("El corazón del sistema", "Einsof es nuestro LLM de pesos libres corriendo en servidor propio (ALADIN) a $0 USD por token."),
                ("Cómo piensa por dentro", "No piensa en castellano ni en inglés: piensa en vectores de 64 bits dentro de su memoria KV."),
                ("Privacidad total", "Tus documentos, cuentas y código nunca salen de tu máquina ni pagan peaje por palabra."),
            ],
            "bot_title": "El problema de dejar al Centro solo",
            "bot_color": AMBER,
            "bot_bullets": [
                ("Riesgo 1 · Alucinar", "Un LLM solo puede inventar cuentas o datos falsos -> por eso necesitará a Mathesis."),
                ("Riesgo 2 · Hablar lento", "Si habla con otra IA usando texto humano, pierde precisión y tiempo -> necesitará PMTP."),
                ("Riesgo 3 · Olvidar", "Cuando se cierra la sesión, olvida todo -> necesitará pgvector y GraphRAG."),
            ],
            "img": "Pieza 01 — Einsof (Centro LLM de Pesos Libres).png",
            "img_caption": "Pieza 1: Einsof en el centro, conectado directo al espacio matemático.",
            "flow_label": "HILO DEL CUENTO · INICIO",
            "flow_text": "[ Persona ] -> pide algo -> [ CENTRO: Einsof (LLM) ] -> necesita exactitud -> sigue a Pieza 2 (Mathesis).",
        },
        {
            "badge": "CAPÍTULO 1 · CONEXIONES",
            "accent": CYAN,
            "title": "Pieza 1 · Cómo se Conecta Einsof y Por Qué",
            "subtitle": "Desde el centro nacen todas las conexiones hacia afuera para que el cerebro sea exacto y rápido",
            "top_title": "¿Con quién se conecta el Centro?",
            "top_bullets": [
                ("Con Talos In (entrada)", "Recibe los pedidos ya limpios y sin basura antes de gastar un ciclo de cómputo."),
                ("Con Mathesis y DuckVM", "Verifica sus cálculos en tiempo real sobre matemática pura, sin inventar números."),
                ("Con PMTP y Talos Tap", "Comparte estados con otras IAs locales (0 tokens) o consulta modelos privados con caché."),
            ],
            "bot_title": "¿Por qué esta arquitectura central?",
            "bot_color": EMERALD,
            "bot_bullets": [
                ("Cero dependencia", "No dependés de que una empresa suba precios o cambie reglas: el cerebro es tuyo."),
                ("Precisión real", "Al trabajar en 64 bits (FP64) con geometría estable, no pierde el hilo en tareas largas."),
                ("Siguiente paso lógico", "Ahora el Centro necesita un idioma matemático exacto para no mentir: ahí entra Mathesis."),
            ],
            "img": "Pieza 01 — Einsof (Centro LLM de Pesos Libres).png",
            "img_caption": "El LLM central irradia conexiones hacia verificación, memoria y transporte.",
            "flow_label": "CONEXIÓN CAUSAL",
            "flow_text": "Einsof razona -> necesita lenguaje sin ambigüedades -> se conecta con Pieza 2 (Mathesis).",
        },
        # Pieza 2: Mathesis (S05-S06)
        {
            "badge": "CAPÍTULO 2 · LENGUAJE EXACTO",
            "accent": VIOLET,
            "title": "Pieza 2 · Mathesis: El Idioma Matemático Sin Mentiras",
            "subtitle": "Por qué el cerebro necesita traducir sus ideas a reglas formales antes de actuar",
            "top_title": "¿Qué es Mathesis (.mth)?",
            "top_bullets": [
                ("Un idioma sin ambigüedades", "El castellano tiene dobles sentidos; Mathesis (.mth) escribe cada paso como matemática verificable."),
                ("Geometría estable (Stiefel)", "Mantiene los vectores normalizados (||W^T W - I||_F <= 1e-15) para que nada explote ni se deforme."),
                ("Cero prosa innecesaria", "Ahorra hasta 1.200 tokens de explicaciones largas usando instrucciones compactas."),
            ],
            "bot_title": "¿Cómo se conecta con Einsof y por qué?",
            "bot_color": EMERALD,
            "bot_bullets": [
                ("Desde Einsof", "El LLM genera la intención matemática directamente con el token <|mathesis|>."),
                ("Por qué existe", "Sin Mathesis, la IA adivina resultados numéricos como quien escribe poesía; con Mathesis, calcula exacto."),
                ("Hacia la siguiente pieza", "Una fórmula escrita no corre sola: necesita un motor veloz en RAM -> MathesisDuckVM."),
            ],
            "img": "Pieza 02 — Mathesis.png",
            "img_caption": "Pieza 2: Mathesis convierte la intención del LLM en matemática verificable.",
            "flow_label": "HILO DEL CUENTO · PASO 2",
            "flow_text": "Einsof (Centro) -> emite regla exacta -> [ Pieza 2: Mathesis ] -> pasa a ejecutarse en Pieza 3 (DuckVM).",
        },
        {
            "badge": "CAPÍTULO 2 · CONEXIONES",
            "accent": VIOLET,
            "title": "Pieza 2 · Mathesis en Acción: Regla Antes que Texto",
            "subtitle": "Cómo evita alucinaciones conectando el pensamiento del LLM con pruebas formales",
            "top_title": "¿Por qué no usar texto o JSON común?",
            "top_bullets": [
                ("El texto miente fácil", "Un LLM puede escribir '2+2=5' con total seguridad en un párrafo bonito."),
                ("JSON no valida matemática", "JSON solo revisa llaves y comillas, no revisa si un vector o una física tienen sentido."),
                ("Mathesis sí verifica", "Cada operación queda atada a invariantes matemáticos y pruebas formales (Lean 4)."),
            ],
            "bot_title": "Puente hacia la ejecución",
            "bot_color": AMBER,
            "bot_bullets": [
                ("Compilación o RAM", "Puede compilarse a binario nativo (AOT) o ejecutarse al instante en memoria RAM."),
                ("Conexión directa", "Le entrega la instrucción exacta a la Pieza 3 (MathesisDuckVM) sin volver a texto humano."),
                ("Garantía", "Si algo no cierra matemáticamente, se frena antes de llegar al usuario."),
            ],
            "img": "Pieza 02 — Mathesis.png",
            "img_caption": "De la idea del LLM a la fórmula verificada sin pasar por prosa humana.",
            "flow_label": "CONEXIÓN CAUSAL",
            "flow_text": "Mathesis (regla pura) -> necesita ejecutarse en microsegundos -> Pieza 3 (MathesisDuckVM).",
        },
        # Pieza 3: MathesisDuckVM (S07-S08)
        {
            "badge": "CAPÍTULO 3 · EJECUCIÓN EN RAM",
            "accent": EMERALD,
            "title": "Pieza 3 · MathesisDuckVM: El Inspector en Memoria RAM",
            "subtitle": "Ejecuta las reglas de Mathesis al instante, sin compilar lento ni pasar por texto",
            "top_title": "¿Qué es MathesisDuckVM?",
            "top_bullets": [
                ("Una máquina virtual veloz", "Ejecuta operaciones .mth directamente en memoria RAM en tiempo real (cero compilación previa)."),
                ("Fail-closed (freno seguro)", "Si aparece un NaN, Infinito, dato nulo o profundidad ilegal (>16), frena de inmediato."),
                ("Precisión de 64 bits", "Usa sumas exactas (math.fsum / Neumaier) para que no se pierdan decimales."),
            ],
            "bot_title": "¿Por qué la necesitamos en el cuento?",
            "bot_color": AMBER,
            "bot_bullets": [
                ("El puente práctico", "Mathesis escribe la ley; DuckVM es el juez que la ejecuta y devuelve el resultado real."),
                ("Sin lenguaje humano", "Toma objetos de RAM y los proyecta directo a la variedad de Stiefel sin escribir texto."),
                ("Siguiente necesidad", "Ya calculamos exacto. ¿Cómo movemos estos resultados entre IAs sin volver a texto? -> PMTP."),
            ],
            "img": "Pieza 03 — MathesisDuckVM (MVM sin Lenguaje Humano).png",
            "img_caption": "Pieza 3: MathesisDuckVM ejecuta y audita en RAM con freno seguro.",
            "flow_label": "HILO DEL CUENTO · PASO 3",
            "flow_text": "Mathesis -> [ Pieza 3: MathesisDuckVM ] -> resultado exacto en RAM -> viaja por Pieza 4 (PMTP).",
        },
        {
            "badge": "CAPÍTULO 3 · CONEXIONES",
            "accent": EMERALD,
            "title": "Pieza 3 · Cómo se Conecta DuckVM con Todo el Sistema",
            "subtitle": "El verificador silencioso que protege tanto al LLM propio como a las APIs privadas",
            "top_title": "Conexiones de Entrada y Salida",
            "top_bullets": [
                ("Recibe de Mathesis y Talos In", "Toma datos estructurados o .mth y los valida antes de que sigan viaje."),
                ("Entrega a PMTP y Einsof", "Escribe el tensor verificado directo en memoria compartida con 0 copias."),
                ("Avisa a antigravity_mcp", "Emite el estado de equilibrio y el defecto Stiefel real para auditar la calidad."),
            ],
            "bot_title": "¿Por qué ahorra dinero y errores?",
            "bot_color": CYAN,
            "bot_bullets": [
                ("Detecta errores antes de pagar", "Si un cálculo está roto, falla en microsegundos locales antes de llamar a una API paga."),
                ("Cero reintentos en texto", "No le pide a la IA 'por favor corregí el JSON': lo rechaza o corrige en matemática."),
                ("Camino siguiente", "Ahora hay que transportar esos tensores a toda velocidad -> Pieza 4 (PMTP y Helena)."),
            ],
            "img": "Pieza 03 — MathesisDuckVM (MVM sin Lenguaje Humano).png",
            "img_caption": "Ejecución en RAM + verificación Stiefel sin serializar texto.",
            "flow_label": "CONEXIÓN CAUSAL",
            "flow_text": "DuckVM calcula en RAM -> necesita autopista sin palabras -> Pieza 4 (PMTP & Helena).",
        },
        # Pieza 4: PMTP & Helena (S09-S10)
        {
            "badge": "CAPÍTULO 4 · AUTOPISTA SIN PALABRAS",
            "accent": CYAN,
            "title": "Pieza 4 · PMTP y Helena: La Autopista de Cero Tokens",
            "subtitle": "Cómo viajan los pensamientos entre máquinas sin traducirse jamás a lenguaje humano",
            "top_title": "¿Qué es PMTP (Protocolo Ghost)?",
            "top_bullets": [
                ("Memoria compartida directa", "Las IAs y VMs leen el mismo bloque de memoria (PmtpShmBus) sin copiar ni escribir palabras."),
                ("Velocidad de microsegundos", "Transferencia intra-host en ~169 µs con 0 tokens gastados."),
                ("Como dos cirujanos", "No se mandan cartas largas: miran la misma radiografía al mismo tiempo."),
            ],
            "bot_title": "¿Y qué hace el Protocolo Helena?",
            "bot_color": VIOLET,
            "bot_bullets": [
                ("Cuando hay que cruzar internet", "Si un estado tiene que viajar por un canal 1D común, Helena lo empaqueta en PNG o 4-bit."),
                ("Ahorro extremo", "Reduce entre 93% y 98.4% los tokens frente a enviar matrices en texto."),
                ("Por qué es vital", "Evita el colapso de información (Shannon DPI) que ocurre al aplastar vectores en palabras."),
            ],
            "img": "Pieza 04 — PMTP (PmtpShmBus & Helena).png",
            "img_caption": "Pieza 4: PMTP (0 tokens local) y Helena (-98.4% tokens en red).",
            "flow_label": "HILO DEL CUENTO · PASO 4",
            "flow_text": "DuckVM -> [ Pieza 4: PMTP / Helena ] -> conecta Einsof, otras IAs y memoria a 0 tokens.",
        },
        {
            "badge": "CAPÍTULO 4 · CONEXIONES",
            "accent": CYAN,
            "title": "Pieza 4 · Por Qué PMTP Cambia Todo el Rompecabezas",
            "subtitle": "Es el sistema circulatorio que une al Centro con cada pieza sin cuello de botella",
            "top_title": "¿Qué piezas conecta PMTP?",
            "top_bullets": [
                ("Einsof <-> DuckVM <-> pgvector", "El LLM, la máquina virtual y la base vectorial intercambian estados binarios directos."),
                ("PC Local <-> Servidor ALADIN", "Conecta dos computadoras en red local a alta velocidad con autenticación criptográfica."),
                ("Frontera con Atelier", "Solo cuando hace falta mostrarle algo al humano, traduce a imagen o gráfico."),
            ],
            "bot_title": "¿Qué pasaría sin PMTP?",
            "bot_color": CORAL,
            "bot_bullets": [
                ("Embudo mortal", "Cada paso tendría que convertirse en miles de palabras, quemando tiempo, RAM y dinero."),
                ("Pérdida de precisión", "Al pasar números de 64 bits a texto redondeado, se pierde detalle matemático en cada salto."),
                ("Siguiente pieza", "Con la autopista lista, ¿quién cuida que no entre basura desde afuera? -> Talos In."),
            ],
            "img": "Pieza 04 — PMTP (PmtpShmBus & Helena).png",
            "img_caption": "Sistema circulatorio de cero copias entre el cerebro y sus herramientas.",
            "flow_label": "CONEXIÓN CAUSAL",
            "flow_text": "Autopista PMTP lista -> falta proteger la entrada del mundo exterior -> Pieza 5 (Talos In).",
        },
        # Pieza 5: Talos In (S11-S12)
        {
            "badge": "CAPÍTULO 5 · ADUANA DE ENTRADA",
            "accent": AMBER,
            "title": "Pieza 5 · Talos In: El Guardia de Aduana en la Entrada",
            "subtitle": "Nadie entra al cerebro ni a la autopista PMTP sin pasar primero por este filtro",
            "top_title": "¿Qué es Talos In?",
            "top_bullets": [
                ("El primer filtro", "Recibe correos, PDFs, planillas o pedidos humanos antes de que toquen a Einsof."),
                ("Limpia el ruido", "Quita encabezados inútiles, HTML sucio y texto repetido que solo gastaría cómputo."),
                ("Bloquea peligros", "Frena inyecciones de comandos, archivos rotos o datos malformados en la puerta."),
            ],
            "bot_title": "¿Cómo se conecta y por qué existe?",
            "bot_color": EMERALD,
            "bot_bullets": [
                ("Del mundo hacia Einsof", "Convierte el caos humano (mails, documentos) en paquetes ordenados listos para DuckVM/Einsof."),
                ("Por qué ahorra recursos", "El cerebro central no pierde tiempo leyendo basura: recibe solo lo esencial y verificado."),
                ("Conexión con la salida", "Si hace falta consultar una IA externa en la nube, le pasa la posta a Pieza 6 (Talos Tap)."),
            ],
            "img": "Pieza 05 — Talos In (Aduana de Entrada).png",
            "img_caption": "Pieza 5: Talos In filtra, limpia y valida todo antes de llegar al centro.",
            "flow_label": "HILO DEL CUENTO · PASO 5",
            "flow_text": "Mundo exterior -> [ Pieza 5: Talos In ] -> entrega datos limpios a Einsof y Talos Tap.",
        },
        {
            "badge": "CAPÍTULO 5 · CONEXIONES",
            "accent": AMBER,
            "title": "Pieza 5 · Cómo Talos In Protege el Presupuesto y la Lógica",
            "subtitle": "Filtrar en la puerta evita que el ruido contamine la memoria o dispare costos",
            "top_title": "Qué pasa si entra un archivo pesado",
            "top_bullets": [
                ("Sin Talos In", "Un PDF de 100 páginas o un log gigante inunda la ventana del LLM y la rompe."),
                ("Con Talos In", "Extrae solo los fragmentos relevantes y los resume o indexa antes de pasarlos."),
                ("Trazabilidad", "Cada entrada queda registrada con origen y formato válido."),
            ],
            "bot_title": "Hacia el mundo externo",
            "bot_color": CYAN,
            "bot_bullets": [
                ("Camino A (Local)", "Pasa directo a Einsof + Mathesis + pgvector a $0 USD."),
                ("Camino B (Nube)", "Si el usuario pide potencia de frontera externa, conecta con Talos Tap."),
                ("Por qué importa", "Incluso cuando usás ChatGPT o Gemini, nunca les mandás basura cruda sin filtrar."),
            ],
            "img": "Pieza 05 — Talos In (Aduana de Entrada).png",
            "img_caption": "Aduana inteligente: cero ruido hacia el centro, cero desperdicio hacia la nube.",
            "flow_label": "CONEXIÓN CAUSAL",
            "flow_text": "Talos In limpia el pedido -> si se requiere IA externa -> Pieza 6 (Talos Tap).",
        },
        # Pieza 6: Talos Tap (S13-S14)
        {
            "badge": "CAPÍTULO 6 · PUENTE ECONÓMICO",
            "accent": VIOLET,
            "title": "Pieza 6 · Talos Tap: El Puente Económico a APIs Privadas",
            "subtitle": "Cuando el cuento necesita consultar a Gemini, ChatGPT o Claude sin fundir la billetera",
            "top_title": "¿Qué es Talos Tap?",
            "top_bullets": [
                ("Conector inteligente en la nube", "Conecta nuestro sistema con modelos privados (Gemini, OpenAI, Claude) cuando hace falta."),
                ("Caché persistente real", "Reutiliza el contexto largo ya enviado (Interactions API / previous_interaction_id)."),
                ("Ahorro medido", "Logra hasta 91.68% de ahorro en tokens de entrada frente a reenviar todo cada vez."),
            ],
            "bot_title": "¿Cómo se conecta y por qué existe?",
            "bot_color": EMERALD,
            "bot_bullets": [
                ("Híbrido sin ataduras", "Einsof resuelve lo cotidiano a $0; Talos Tap llama a la nube solo cuando aporta valor real."),
                ("Recibe de Talos In / Einsof", "Solo envía consultas limpias o comprimidas con Helena, nunca ruido innecesario."),
                ("Hacia el humano", "Ahora todo lo que piensan Einsof y Talos Tap necesita verse claro -> Pieza 7 (Atelier)."),
            ],
            "img": "Pieza 06 — Talos Tap (Puente a APIs Privadas).png",
            "img_caption": "Pieza 6: Talos Tap conecta con APIs privadas ahorrando hasta 91.68% en caché.",
            "flow_label": "HILO DEL CUENTO · PASO 6",
            "flow_text": "Einsof / Talos In -> [ Pieza 6: Talos Tap ] -> consulta SOTA con caché -> vuelve al sistema.",
        },
        {
            "badge": "CAPÍTULO 6 · CONEXIONES",
            "accent": VIOLET,
            "title": "Pieza 6 · Dos Mundos Unidos: Libre + Privado",
            "subtitle": "No tenés que elegir entre soberanía local o modelos comerciales: Talos Tap los combina",
            "top_title": "Jerarquía de Costo Inteligente",
            "top_bullets": [
                ("Nivel 1 ($0 USD)", "Einsof en casa (ALADIN / Ollama) atiende el 80%+ del trabajo diario."),
                ("Nivel 2 ($0 USD)", "Pools gratuitos con rotación automática cuando un proveedor da error 429."),
                ("Nivel 3 (Mínimo costo)", "APIs pagas vía Talos Tap con caché activa (-91.68%) solo para tareas justificadas."),
            ],
            "bot_title": "Conexión con el resto del rompecabezas",
            "bot_color": AMBER,
            "bot_bullets": [
                ("Respuestas auditadas", "Lo que vuelve de la nube también pasa por DuckVM y las compuertas de calidad."),
                ("Se guarda en memoria", "Las respuestas útiles se indexan en pgvector y GraphRAG para no pagarlas dos veces."),
                ("Siguiente paso", "¿Cómo ve la persona todo esto sin leer código? -> Pieza 7 (Atelier)."),
            ],
            "img": "Pieza 06 — Talos Tap (Puente a APIs Privadas).png",
            "img_caption": "Orquestación económica: primero local $0, luego caché inteligente en la nube.",
            "flow_label": "CONEXIÓN CAUSAL",
            "flow_text": "Cerebro local + nube coordinados -> necesitan vidriera humana -> Pieza 7 (Atelier).",
        },
        # Pieza 7: Atelier (S15-S16)
        {
            "badge": "CAPÍTULO 7 · VIDRIERA HUMANA",
            "accent": CYAN,
            "title": "Pieza 7 · Atelier: La Vidriera Visual para las Personas",
            "subtitle": "Las máquinas trabajan en silencio matemático; Atelier traduce el resultado para que vos lo veas",
            "top_title": "¿Qué es Atelier?",
            "top_bullets": [
                ("La interfaz en la frontera humana", "Es el estudio web que muestra gráficos SVG animados, diagramas y audio claro."),
                ("Cero paredes de texto", "En vez de tirarte 5.000 líneas de logs, te muestra el estado real en movimiento."),
                ("Puente bimodal", "Combina vista + sonido (para accesibilidad y lectura rápida en segundos)."),
            ],
            "bot_title": "¿Cómo se conecta y por qué existe?",
            "bot_color": EMERALD,
            "bot_bullets": [
                ("Lee de PMTP y Einsof", "Toma el estado ya resuelto sin frenar el trabajo interno de las IAs."),
                ("Por qué es clave en el cuento", "Separa dos mundos: adentro matemática pura (0 tokens); afuera claridad humana."),
                ("Siguiente necesidad", "Antes de mostrar o guardar algo, ¿quién garantiza que no haya fallas? -> antigravity_mcp."),
            ],
            "img": "Pieza 07 — Atelier (Studio y Puente Bimodal).png",
            "img_caption": "Pieza 7: Atelier convierte estados matemáticos en gráficos SVG animados claros.",
            "flow_label": "HILO DEL CUENTO · PASO 7",
            "flow_text": "PMTP / Einsof -> [ Pieza 7: Atelier ] -> entrega gráficos claros a la persona.",
        },
        {
            "badge": "CAPÍTULO 7 · CONEXIONES",
            "accent": CYAN,
            "title": "Pieza 7 · Ver la Arquitectura en Movimiento",
            "subtitle": "Por qué una persona entiende mejor en 10 segundos de gráfico animado que leyendo 20 páginas",
            "top_title": "El Principio de Frontera Mínima",
            "top_bullets": [
                ("El humano dirige, no traduce", "Vos decidís el rumbo y aprobás resultados en la frontera visual."),
                ("Accesibilidad real", "Gráficos claros + audio bimodal permiten que cualquier alumno o investigador lo use."),
                ("HTML5 autocontenido", "Funciona directo en cualquier navegador sin instalar librerías pesadas."),
            ],
            "bot_title": "Puente hacia la seguridad y la memoria",
            "bot_color": AMBER,
            "bot_bullets": [
                ("Conectado al control", "Atelier solo muestra datos que pasaron las 3 cerraduras de antigravity_mcp."),
                ("Conectado a la historia", "Cada gráfico explica qué pieza habla con cuál y qué métrica real se midió."),
                ("Siguiente pieza", "Veamos las 3 cerraduras que protegen todo: Pieza 8 (antigravity_mcp)."),
            ],
            "img": "Pieza 07 — Atelier (Studio y Puente Bimodal).png",
            "img_caption": "Frontera humana limpia: máxima comprensión con mínimo esfuerzo cognitivo.",
            "flow_label": "CONEXIÓN CAUSAL",
            "flow_text": "Atelier muestra resultados -> protegidos por 3 cerraduras -> Pieza 8 (antigravity_mcp).",
        },
        # Pieza 8: antigravity_mcp (S17-S18)
        {
            "badge": "CAPÍTULO 8 · TRES CERRADURAS",
            "accent": CORAL,
            "title": "Pieza 8 · antigravity_mcp: Las 3 Cerraduras de Calidad",
            "subtitle": "El árbitro automático que impide que una pieza mienta, rompa la geometría o pierda sentido",
            "top_title": "¿Qué son las 3 Compuertas?",
            "top_bullets": [
                ("Compuerta 1 · Sintaxis y Finitud", "Verifica que la regla .mth sea válida y no tenga NaN, infinitos ni datos corruptos."),
                ("Compuerta 2 · Geometría Stiefel", "Comprueba que la matriz mantenga isometría real (<= 1e-15), medida en silicio."),
                ("Compuerta 3 · Sentido Semántico", "Valida que la respuesta tenga coherencia real con lo que pidió la persona."),
            ],
            "bot_title": "¿Cómo se conecta y por qué existe?",
            "bot_color": EMERALD,
            "bot_bullets": [
                ("Vigila entre piezas", "Una geometría válida puede decir algo sin sentido; por eso la Compuerta 3 es obligatoria."),
                ("Cero victorias ficticias", "Exige Exit Code 0 y log crudo real: prohíbe simular resultados."),
                ("Siguiente paso", "Todo lo que pasa las 3 cerraduras merece recordarse para siempre -> pgvector."),
            ],
            "img": "Pieza 08 — antigravity_mcp (3 Compuertas).png",
            "img_caption": "Pieza 8: Tres compuertas independientes (Sintaxis, Geometría, Sentido).",
            "flow_label": "HILO DEL CUENTO · PASO 8",
            "flow_text": "DuckVM / Einsof -> [ Pieza 8: 3 Compuertas MCP ] -> solo lo verificado pasa a Memoria (Pieza 9).",
        },
        {
            "badge": "CAPÍTULO 8 · CONEXIONES",
            "accent": CORAL,
            "title": "Pieza 8 · Por Qué 3 Cerraduras y No Solo 1",
            "subtitle": "Separar forma, matemática y significado evita el 100% de las trampas silenciosas",
            "top_title": "El Error Común en Otros Sistemas",
            "top_bullets": [
                ("Solo revisar sintaxis", "Un código puede compilar sin errores y calcular un disparate."),
                ("Solo revisar norma", "Un vector puede estar normalizado y apuntar a un tema totalmente distinto."),
                ("Las 3 juntas", "Garantizan forma correcta + geometría exacta + alineación con la pregunta."),
            ],
            "bot_title": "Conexión hacia la memoria permanente",
            "bot_color": CYAN,
            "bot_bullets": [
                ("Guarda solo oro verificado", "Así no contaminamos la base de datos con alucinaciones viejas."),
                ("Conecta con PostgreSQL 16", "Envía los vectores aprobados directo a Pieza 9 (pgvector)."),
                ("Transparencia", "Cada validación queda registrada con su Exit Code y timestamp."),
            ],
            "img": "Pieza 08 — antigravity_mcp (3 Compuertas).png",
            "img_caption": "Calidad verificable en cada transición crítica del sistema.",
            "flow_label": "CONEXIÓN CAUSAL",
            "flow_text": "Datos certificados por las 3 Compuertas -> se guardan por significado en Pieza 9 (pgvector).",
        },
        # Pieza 9: pgvector (S19-S20)
        {
            "badge": "CAPÍTULO 9 · MEMORIA VECTORIAL",
            "accent": EMERALD,
            "title": "Pieza 9 · pgvector (PostgreSQL 16): Biblioteca por Significado",
            "subtitle": "Guarda y busca ideas directamente por su vector matemático, sin buscar palabra por palabra",
            "top_title": "¿Qué es pgvector en PostgreSQL 16?",
            "top_bullets": [
                ("Una biblioteca por sentido", "Si buscás 'ahorrar memoria', encuentra notas sobre 'PMTP y 0 tokens' aunque no usen la misma palabra."),
                ("Directo desde vectores", "Recibe los vectores de Einsof/PMTP sin volver a convertirlos en texto."),
                ("Cero SQLite", "Todo vive en PostgreSQL 16 profesional, rápido y seguro con índices HNSW."),
            ],
            "bot_title": "¿Cómo se conecta y por qué existe?",
            "bot_color": AMBER,
            "bot_bullets": [
                ("Alimenta al Centro (Einsof)", "Cuando empieza un pedido nuevo, Einsof recupera al instante recuerdos útiles de sesiones pasadas."),
                ("Ahorra tokens en la nube", "Si ya lo resolvimos antes, no pagamos por pensarlo otra vez."),
                ("Siguiente pieza", "Recordar piezas sueltas sirve, pero recordar qué causó qué es aún mejor -> GraphRAG."),
            ],
            "img": "Pieza 09 — pgvector (PostgreSQL 16 Directo desde Vectores).png",
            "img_caption": "Pieza 9: pgvector indexa y recupera estados por significado en milisegundos.",
            "flow_label": "HILO DEL CUENTO · PASO 9",
            "flow_text": "3 Compuertas -> [ Pieza 9: pgvector PG16 ] -> conecta recuerdos con Pieza 10 (GraphRAG).",
        },
        {
            "badge": "CAPÍTULO 9 · CONEXIONES",
            "accent": EMERALD,
            "title": "Pieza 9 · De Memoria Plana a Conocimiento Conectado",
            "subtitle": "Cómo PostgreSQL 16 guarda tanto las tablas exactas como los vectores semánticos",
            "top_title": "Dos Capas en PostgreSQL 16",
            "top_bullets": [
                ("polydim_active_db", "Guarda datos exactos: eventos, cuentas, métricas verificadas y configuraciones."),
                ("polydim_vec_db", "Guarda los vectores de significado y el historial indexado con HNSW."),
                ("Conexión directa", "Todo agente o script consulta una única fuente de verdad."),
            ],
            "bot_title": "El salto hacia la causalidad",
            "bot_color": VIOLET,
            "bot_bullets": [
                ("El límite de buscar solo similitud", "Saber que A y B se parecen no te dice si A causó a B o si A corrigió a B."),
                ("La solución", "Sobre pgvector montamos un grafo de causas y efectos: Pieza 10 (GraphRAG)."),
                ("Resultado", "Memoria profunda que no sufre amnesia cuando cerrás el chat."),
            ],
            "img": "Pieza 09 — pgvector (PostgreSQL 16 Directo desde Vectores).png",
            "img_caption": "Base única en PostgreSQL 16: datos transaccionales + búsqueda vectorial.",
            "flow_label": "CONEXIÓN CAUSAL",
            "flow_text": "pgvector encuentra recuerdos similares -> Pieza 10 (GraphRAG) arma la historia causal.",
        },
        # Pieza 10: GraphRAG (S21-S22)
        {
            "badge": "CAPÍTULO 10 · MEMORIA CAUSAL",
            "accent": VIOLET,
            "title": "Pieza 10 · GraphRAG: El Cuaderno de Memoria Sin Amnesia",
            "subtitle": "Conecta quién causó qué, qué error ya se resolvió y cómo se relacionan los proyectos",
            "top_title": "¿Qué es GraphRAG?",
            "top_bullets": [
                ("Un mapa de relaciones", "No guarda párrafos sueltos: guarda nodos (Piezas, Teoremas, Errores) y flechas (causa, resuelve, usa)."),
                ("Cero amnesia entre chats", "Cuando abrís una conversación nueva, el sistema ya sabe lo que ocurrió ayer."),
                ("Aprende de los errores", "Si una solución falló antes, recuerda por qué y evita repetir el tropiezo."),
            ],
            "bot_title": "¿Cómo se conecta y por qué existe?",
            "bot_color": EMERALD,
            "bot_bullets": [
                ("Trabaja junto a pgvector", "pgvector encuentra los nodos cercanos; GraphRAG recorre las conexiones causales."),
                ("Vuelve al Centro (Einsof)", "Cierra el círculo alimentando al LLM con contexto vivo, exacto y sin relleno."),
                ("Última pieza técnica", "Tenemos 10 piezas geniales. ¿Cómo las instala cualquiera sin volverse loco? -> Suite."),
            ],
            "img": "Pieza 10 — GraphRAG (Memoria Causal).png",
            "img_caption": "Pieza 10: GraphRAG une nodos y causas para eliminar la amnesia entre sesiones.",
            "flow_label": "HILO DEL CUENTO · PASO 10",
            "flow_text": "pgvector -> [ Pieza 10: GraphRAG ] -> devuelve memoria causal viva al Centro (Einsof).",
        },
        {
            "badge": "CAPÍTULO 10 · CONEXIONES",
            "accent": VIOLET,
            "title": "Pieza 10 · El Círculo de Memoria Completo",
            "subtitle": "Cómo Einsof aprende de cada sesión sin volver a leer gigabytes de chats viejos",
            "top_title": "Antes vs. Con GraphRAG",
            "top_bullets": [
                ("Sin GraphRAG", "Cada chat nuevo empieza de cero: tenés que copiar y pegar prompts gigantes."),
                ("Con GraphRAG", "Un resumen causal compacto entra al Centro en milisegundos."),
                ("Protección de ventana", "Evita llenar la memoria del LLM con conversaciones viejas crudas."),
            ],
            "bot_title": "Listos para empaquetar todo",
            "bot_color": AMBER,
            "bot_bullets": [
                ("10 piezas conectadas", "Centro -> Regla -> VM -> Autopista -> Aduana -> Nube -> Vidriera -> Cerraduras -> Memoria."),
                ("El último paso", "Un alumno o colega no debería configurar 10 cosas a mano."),
                ("La solución", "Pieza 11: polydim-suite, todo listo en un solo clic."),
            ],
            "img": "Pieza 10 — GraphRAG (Memoria Causal).png",
            "img_caption": "El ciclo completo de memoria se cierra devolviendo contexto limpio al LLM.",
            "flow_label": "CONEXIÓN CAUSAL",
            "flow_text": "Las 10 piezas funcionan juntas -> Pieza 11 (polydim-suite) las empaqueta en 1 clic.",
        },
        # Pieza 11: Suite (S23-S24)
        {
            "badge": "CAPÍTULO 11 · 1-CLIC",
            "accent": CYAN,
            "title": "Pieza 11 · Suite (polydim-suite): Todo Unido en 1 Clic",
            "subtitle": "Para que alumnos, docentes e investigadores arranquen sin pelear con configuraciones",
            "top_title": "¿Qué es polydim-suite?",
            "top_bullets": [
                ("El instalador y lanzador único", "Reúne Einsof, Mathesis, DuckVM, PMTP, Talos, Atelier, MCP y PG16 en un paquete."),
                ("Cero fricción", "Un solo comando o doble clic deja todo andando, pensado para quien no es devops."),
                ("Código y pesos abiertos", "Estándar GGUF / safetensors verificables, $0 USD para estudiar e investigar."),
            ],
            "bot_title": "¿Por qué corona el rompecabezas?",
            "bot_color": EMERALD,
            "bot_bullets": [
                ("De teoría a práctica real", "Cada pieza que viste en el cuento corre de verdad en tu máquina o servidor."),
                ("Multi-plataforma", "Funciona en Windows, Linux y nodos locales como ALADIN."),
                ("Y ahora el clímax", "Con todo conectado, entendamos por qué el cowork SIN barreras es tan importante."),
            ],
            "img": "Pieza 11 — Suite (polydim-suite 1-Clic).png",
            "img_caption": "Pieza 11: polydim-suite empaqueta las 10 piezas anteriores en 1 clic.",
            "flow_label": "HILO DEL CUENTO · PASO 11",
            "flow_text": "Piezas 1 a 10 -> [ Pieza 11: polydim-suite ] -> listas para el Cowork sin barreras.",
        },
        {
            "badge": "CAPÍTULO 11 · CONEXIONES",
            "accent": CYAN,
            "title": "Pieza 11 · De Piezas Sueltas a Orquesta Sincronizada",
            "subtitle": "Cada pieza cumple un rol único; juntas eliminan el desperdicio del sistema tradicional",
            "top_title": "Resumen de la Cadena Causal",
            "top_bullets": [
                ("Centro + Exactitud", "Einsof piensa -> Mathesis formaliza -> DuckVM ejecuta en RAM."),
                ("Transporte + Fronteras", "PMTP mueve a 0 tokens -> Talos In filtra -> Talos Tap optimiza nube -> Atelier muestra."),
                ("Control + Memoria", "3 Compuertas certifican -> pgvector + GraphRAG recuerdan -> Suite instala."),
            ],
            "bot_title": "La pregunta clave del cierre",
            "bot_color": CORAL,
            "bot_bullets": [
                ("¿Qué pasa si rompemos esto?", "¿Qué pasa si metemos barreras humanas entre cada paso de esta orquesta?"),
                ("Spoilers del clímax", "Se dispara el gasto de tokens y la lógica humana colapsa."),
                ("Veámoslo en detalle", "Capítulo Final: Cowork con Barreras vs. Cowork Real (Pieza Base)."),
            ],
            "img": "Pieza 11 — Suite (polydim-suite 1-Clic).png",
            "img_caption": "La orquesta completa lista para operar sin fricción.",
            "flow_label": "HILO DEL CUENTO · CLÍMAX",
            "flow_text": "Suite completa -> demuestra por qué el Cowork con barreras es inviable -> Capítulo Final.",
        },
        # Clímax: Cowork con Barreras vs Cowork Real (S25-S27)
        {
            "badge": "CLÍMAX · EL ERROR ACTUAL",
            "accent": CORAL,
            "title": "Cowork con Barreras a Cada Paso = Gasto Brutal de Tokens",
            "subtitle": "Por qué obligar a la IA a pedir permiso y hablar en texto en cada micro-paso destruye la eficiencia",
            "top_title": "Qué pasa cuando ponés barreras cada paso",
            "top_bullets": [
                ("Re-serialización constante", "Cada barrera obliga a convertir vectores de 64 bits a miles de palabras (JSON/Markdown)."),
                ("Contexto repetido mil veces", "En cada freno hay que re-enviar todo el historial para que la otra IA entienda."),
                ("Pérdida matemática (DPI)", "Aplastar un espacio rico a texto 1D destruye información irreversiblemente."),
            ],
            "bot_title": "El costo real en dinero y tiempo",
            "bot_color": AMBER,
            "bot_bullets": [
                ("De $0 a facturas gigantes", "Lo que por PMTP cuesta 0 tokens y 169 µs, con barreras cuesta decenas de miles de tokens."),
                ("Latencia insoportable", "Cada ida y vuelta de texto + filtro humano agrega segundos o minutos muertos."),
                ("Y lo peor...", "No solo funde tokens: vuelve completamente loco al humano que intenta seguirlo."),
            ],
            "img": "pagina8.png",
            "img_caption": "Comparación: embudo de texto con barreras vs. flujo continuo PMTP.",
            "flow_label": "CLÍMAX · PARTE 1",
            "flow_text": "Barrera en cada paso -> quema tokens + destruye precisión -> colapsa la lógica humana.",
        },
        {
            "badge": "CLÍMAX · LÓGICA HUMANA",
            "accent": CORAL,
            "title": "Cowork con Barreras = Una Locura para la Lógica Humana",
            "subtitle": "El cerebro humano no está hecho para auditar burocracia interna de máquinas paso a paso",
            "top_title": "Por qué enloquece a la persona",
            "top_bullets": [
                ("Fatiga de micro-aprobaciones", "Si la IA te frena 20 veces por tarea para preguntarte detalles técnicos, dejás de pensar."),
                ("Aprobación a ciegas", "Nadie puede leer 30.000 tokens de JSON intermedio: terminás apretando 'Aceptar' sin mirar."),
                ("Pérdida del objetivo", "Te perdés en la burocracia de los pasos y olvidás el problema original que querías resolver."),
            ],
            "bot_title": "El absurdo de la lógica",
            "bot_color": AMBER,
            "bot_bullets": [
                ("Analogía simple", "Es como frenar a un cirujano cada 3 segundos para que te explique qué músculo tocó."),
                ("Falsa sensación de control", "Tener 50 frenos manuales no da más seguridad: da más errores por cansancio humano."),
                ("La verdadera solución", "Control automático por dentro (DuckVM + 3 Compuertas) y 1 frontera clara para el humano."),
            ],
            "img": "pagina8.png",
            "img_caption": "El humano debe decidir el rumbo en la frontera, no leer cables internos.",
            "flow_label": "CLÍMAX · PARTE 2",
            "flow_text": "Barreras internas = locura humana -> Solución: Cowork continuo + Frontera Única.",
        },
        {
            "badge": "CLÍMAX · LA SOLUCIÓN",
            "accent": EMERALD,
            "title": "Pieza Base · Cowork Real Sin Barreras Internas",
            "subtitle": "Las máquinas colaboran en matemática pura a 0 tokens; vos decidís con claridad en la frontera",
            "top_title": "Cómo funciona el Cowork Sano",
            "top_bullets": [
                ("Por detrás: flujo libre", "Einsof, DuckVM, PMTP y pgvector colaboran en microsegundos sin traducir a texto."),
                ("Seguridad sin molestar", "Talos In y las 3 Compuertas de antigravity_mcp frenan errores en silencio."),
                ("Por delante: claridad total", "Atelier te entrega el resultado en gráfico animado + decisión simple en castellano."),
            ],
            "bot_title": "Beneficios medidos",
            "bot_color": CYAN,
            "bot_bullets": [
                ("Tokens internos", "0 tokens entre piezas locales (169 µs vía PMTP) y -91.68% en nube (Talos Tap)."),
                ("Foco humano 100%", "Vos pensás en la estrategia y en el resultado, no en la plomería entre IAs."),
                ("Cierre del cuento", "Así todas las piezas trabajan para vos, y no vos para la burocracia de las máquinas."),
            ],
            "img": "pagina8.png",
            "img_caption": "Pieza Base: Cowork continuo entre IAs + interfaz humana limpia en Atelier.",
            "flow_label": "FINAL DEL CUENTO",
            "flow_text": "Centro (Einsof) -> 11 Piezas conectadas -> Cowork sin barreras -> Persona libre para crear.",
        },
    ],
    "summary": {
        "badge": "CIERRE · LOS DOS CAMINOS",
        "accent": EMERALD,
        "title": "El Rompecabezas Completo: Tu Elección en 1 Clic",
        "subtitle": "Todo el cuento resumido en dos caminos compatibles y links para probarlo hoy",
        "left_title": "Camino A · Soberano en Casa ($0 USD)",
        "left_color": EMERALD,
        "left_bullets": [
            ("Centro + Reglas", "Einsof (pesos libres) + Mathesis (.mth) + MathesisDuckVM en tu RAM."),
            ("Autopista + Memoria", "PMTP (0 tokens, 169 µs) + PostgreSQL 16 (pgvector + GraphRAG)."),
            ("Control + Vidriera", "Talos In + 3 Compuertas MCP + Atelier SVG animado en 1 clic (Suite)."),
        ],
        "right_title": "Camino B · Híbrido con Nube + Links",
        "right_color": CYAN,
        "right_bullets": [
            ("Puente económico", "Talos Tap conecta Gemini, ChatGPT y Claude ahorrando hasta 91.68% en caché."),
            ("GitHub Oficial", "github.com/AGT1973/POLYDIM_EinSof/tree/main/_______pptx"),
            ("Google Drive Público", "drive.google.com/drive/folders/1UwZz8s7isU4S30kQe1Ct8LtuKQFPmvMZ"),
        ],
    },
}

# ==============================================================================
# ENGLISH DECK (28 SLIDES)
# ==============================================================================
SLIDES_EN = {
    "footer": "POLYDIM-EinsofOS · The Puzzle Story (v4) · Independent Research (Ariel García Traba)",
    "cover": {
        "badge": "POLYDIM-EINSOF · STORY GUIDE",
        "title": "The Story of\nPOLYDIM-EinsofOS\nPiece by Piece",
        "subtitle": "Starting from the center (the LLM brain), we walk through every piece with its diagram, how they connect, why each exists, and why step-by-step barriers break AI cowork.",
        "box_title": "What you will discover in these 28 slides",
        "bullets": [
            ("Start at the Center", "Everything begins inside the LLM (Einsof) and how it thinks in numbers."),
            ("11 Pieces + Cowork", "Every piece with its image, role, and causal link to the next."),
            ("Story Climax", "Why barrier-heavy cowork burns tokens and exhausts human logic."),
        ],
        "img": "cover",
        "img_caption": "Complete map of the POLYDIM-EinsofOS Suite (Sovereign Path & Hybrid Path).",
    },
    "glossary": {
        "badge": "CHAPTER 0 · GLOSSARY",
        "title": "Before We Begin: 6 Plain Words",
        "subtitle": "Zero jargon: what each core term in our story actually means",
        "left_title": "How AI Thinks and Is Measured",
        "left_color": CYAN,
        "left_bullets": [
            ("LLM (AI Brain)", "The central reasoning model. Inside, it does not use words: it uses huge lists of numbers (vectors)."),
            ("Token (Text Chunk)", "Every syllable or word sent to or from a commercial AI costs money and fills memory."),
            ("Open vs. Private Weights", "Open: download and run the brain on your PC ($0). Private: rent it over the internet (OpenAI, Gemini, Claude)."),
        ],
        "right_title": "Where It Lives and How It Works",
        "right_color": EMERALD,
        "right_bullets": [
            ("RAM / KV Cache", "The fast desk where the AI remembers what it just thought without re-reading everything."),
            ("Vector / Stiefel Manifold", "Exact mathematical coordinates so numbers never drift, explode, or lie."),
            ("Cowork (Teamwork)", "How multiple AIs collaborate with a person. Without internal barriers, it runs at machine speed."),
        ],
    },
    "pieces": [
        # Piece 1: Einsof
        {
            "badge": "CHAPTER 1 · THE CENTER",
            "accent": CYAN,
            "title": "Piece 1 · Einsof: Center of the Story (Our LLM)",
            "subtitle": "Every story begins with its main character: the AI brain running right at home",
            "top_title": "What is Einsof and why start here?",
            "top_bullets": [
                ("Heart of the system", "Einsof is our open-weights LLM running on a local server (ALADIN) at $0 USD per token."),
                ("How it thinks inside", "It does not think in English: it thinks in 64-bit vectors inside its KV memory."),
                ("Total privacy", "Your documents, accounts, and code never leave your hardware or pay per word."),
            ],
            "bot_title": "The problem of leaving the Center alone",
            "bot_color": AMBER,
            "bot_bullets": [
                ("Risk 1 · Hallucination", "A lone LLM can invent numbers or facts -> it will need Mathesis."),
                ("Risk 2 · Slow chatter", "Talking to another AI in human text wastes time and precision -> it will need PMTP."),
                ("Risk 3 · Amnesia", "When a chat closes, it forgets everything -> it will need pgvector and GraphRAG."),
            ],
            "img": "Pieza 01 — Einsof (Centro LLM de Pesos Libres).png",
            "img_caption": "Piece 1: Einsof at the center, wired directly to mathematical space.",
            "flow_label": "STORY THREAD · START",
            "flow_text": "[ Human ] -> asks -> [ CENTER: Einsof (LLM) ] -> needs exactness -> Piece 2 (Mathesis).",
        },
        {
            "badge": "CHAPTER 1 · CONNECTIONS",
            "accent": CYAN,
            "title": "Piece 1 · How Einsof Connects and Why",
            "subtitle": "All connections radiate outward from the center so the brain stays accurate and fast",
            "top_title": "What does the Center connect to?",
            "top_bullets": [
                ("To Talos In (input)", "Receives clean, pre-filtered requests before spending a single compute cycle."),
                ("To Mathesis & DuckVM", "Verifies calculations in real time on pure math without guessing numbers."),
                ("To PMTP & Talos Tap", "Shares states with local AIs (0 tokens) or queries private models with caching."),
            ],
            "bot_title": "Why this central architecture?",
            "bot_color": EMERALD,
            "bot_bullets": [
                ("Zero lock-in", "You never depend on a vendor raising prices or changing rules: the brain is yours."),
                ("Real precision", "Working in 64-bit (FP64) with stable geometry keeps long tasks on track."),
                ("Next logical step", "Now the Center needs an exact math language so it never lies -> Mathesis."),
            ],
            "img": "Pieza 01 — Einsof (Centro LLM de Pesos Libres).png",
            "img_caption": "The central LLM radiates outward to verification, memory, and transport.",
            "flow_label": "CAUSAL LINK",
            "flow_text": "Einsof reasons -> needs ambiguity-free language -> connects to Piece 2 (Mathesis).",
        },
        # Piece 2: Mathesis
        {
            "badge": "CHAPTER 2 · EXACT LANGUAGE",
            "accent": VIOLET,
            "title": "Piece 2 · Mathesis: Math Language Without Lies",
            "subtitle": "Why the brain translates ideas into formal rules before taking action",
            "top_title": "What is Mathesis (.mth)?",
            "top_bullets": [
                ("Zero ambiguity", "Human language has double meanings; Mathesis (.mth) writes each step as verifiable math."),
                ("Stable geometry (Stiefel)", "Keeps vectors orthonormal (||W^T W - I||_F <= 1e-15) so nothing drifts or blows up."),
                ("Zero verbose prose", "Saves up to 1,200 tokens of long explanations using compact instructions."),
            ],
            "bot_title": "How it connects to Einsof and why",
            "bot_color": EMERALD,
            "bot_bullets": [
                ("From Einsof", "The LLM emits math intent directly via the <|mathesis|> trigger token."),
                ("Why it exists", "Without Mathesis, AI guesses math like poetry; with Mathesis, it computes exact rules."),
                ("To the next piece", "A written formula does not run by itself: it needs a fast RAM engine -> DuckVM."),
            ],
            "img": "Pieza 02 — Mathesis.png",
            "img_caption": "Piece 2: Mathesis turns LLM intent into verifiable mathematics.",
            "flow_label": "STORY THREAD · STEP 2",
            "flow_text": "Einsof (Center) -> emits exact rule -> [ Piece 2: Mathesis ] -> executed by Piece 3 (DuckVM).",
        },
        {
            "badge": "CHAPTER 2 · CONNECTIONS",
            "accent": VIOLET,
            "title": "Piece 2 · Mathesis in Action: Rules Before Text",
            "subtitle": "Preventing hallucinations by linking LLM thought directly to formal checks",
            "top_title": "Why not plain text or JSON?",
            "top_bullets": [
                ("Text lies easily", "An LLM can confidently write '2+2=5' inside a polished paragraph."),
                ("JSON does not check math", "JSON only checks braces and quotes, never whether vectors or physics make sense."),
                ("Mathesis verifies", "Every operation is bound to mathematical invariants and formal proofs (Lean 4)."),
            ],
            "bot_title": "Bridge to execution",
            "bot_color": AMBER,
            "bot_bullets": [
                ("Compile or RAM", "Can compile to native binary (AOT) or execute instantly in RAM."),
                ("Direct handoff", "Hands the exact instruction to Piece 3 (MathesisDuckVM) without human prose."),
                ("Guarantee", "If math fails to close, it stops before ever reaching the user."),
            ],
            "img": "Pieza 02 — Mathesis.png",
            "img_caption": "From LLM thought to verified formula without passing through prose.",
            "flow_label": "CAUSAL LINK",
            "flow_text": "Mathesis (pure rule) -> needs microsecond execution -> Piece 3 (MathesisDuckVM).",
        },
        # Piece 3: MathesisDuckVM
        {
            "badge": "CHAPTER 3 · RAM EXECUTION",
            "accent": EMERALD,
            "title": "Piece 3 · MathesisDuckVM: The Inspector in RAM",
            "subtitle": "Executes Mathesis rules instantly in memory, with zero slow compilation or text",
            "top_title": "What is MathesisDuckVM?",
            "top_bullets": [
                ("Fast virtual machine", "Runs .mth operations directly in RAM in real time (zero ahead-of-time wait)."),
                ("Fail-closed safety", "If NaN, Infinity, null, or illegal depth (>16) appears, it halts immediately."),
                ("64-bit precision", "Uses exact summation (math.fsum / Neumaier) so no decimals are lost."),
            ],
            "bot_title": "Why we need it in the story",
            "bot_color": AMBER,
            "bot_bullets": [
                ("The practical bridge", "Mathesis writes the law; DuckVM is the judge that runs it and returns real results."),
                ("Zero human language", "Reads RAM objects and projects them onto the Stiefel manifold without writing text."),
                ("Next need", "Now we have exact math. How do we move it between AIs without text? -> PMTP."),
            ],
            "img": "Pieza 03 — MathesisDuckVM (MVM sin Lenguaje Humano).png",
            "img_caption": "Piece 3: MathesisDuckVM executes and audits in RAM with fail-closed guards.",
            "flow_label": "STORY THREAD · STEP 3",
            "flow_text": "Mathesis -> [ Piece 3: MathesisDuckVM ] -> exact RAM result -> travels via Piece 4 (PMTP).",
        },
        {
            "badge": "CHAPTER 3 · CONNECTIONS",
            "accent": EMERALD,
            "title": "Piece 3 · How DuckVM Connects to Everything",
            "subtitle": "The silent verifier protecting both our local LLM and private cloud APIs",
            "top_title": "Input and Output Connections",
            "top_bullets": [
                ("Receives from Mathesis & Talos In", "Takes structured data or .mth and validates it before it moves on."),
                ("Delivers to PMTP & Einsof", "Writes the verified tensor straight into shared memory with zero copies."),
                ("Reports to antigravity_mcp", "Emits equilibrium state and real Stiefel defect for quality auditing."),
            ],
            "bot_title": "Why it saves money and errors",
            "bot_color": CYAN,
            "bot_bullets": [
                ("Catches bugs before paying", "Broken math fails in local microseconds before calling a paid API."),
                ("Zero text retries", "Never begs the AI 'please fix your JSON': rejects or corrects in math."),
                ("Next step", "Now we must move these tensors at full speed -> Piece 4 (PMTP & Helena)."),
            ],
            "img": "Pieza 03 — MathesisDuckVM (MVM sin Lenguaje Humano).png",
            "img_caption": "RAM execution + Stiefel verification without serializing text.",
            "flow_label": "CAUSAL LINK",
            "flow_text": "DuckVM computes in RAM -> needs wordless highway -> Piece 4 (PMTP & Helena).",
        },
        # Piece 4: PMTP & Helena
        {
            "badge": "CHAPTER 4 · WORDLESS HIGHWAY",
            "accent": CYAN,
            "title": "Piece 4 · PMTP & Helena: The Zero-Token Highway",
            "subtitle": "How thoughts travel between machines without ever translating into human words",
            "top_title": "What is PMTP (Ghost Protocol)?",
            "top_bullets": [
                ("Direct shared memory", "AIs and VMs read the same memory block (PmtpShmBus) with zero copies or words."),
                ("Microsecond speed", "Intra-host transfer in ~169 µs with 0 tokens spent."),
                ("Like two surgeons", "They do not mail long letters: they look at the same X-ray simultaneously."),
            ],
            "bot_title": "What does Helena Protocol do?",
            "bot_color": VIOLET,
            "bot_bullets": [
                ("When crossing the internet", "If a state must cross a 1D channel, Helena packs it into PNG or 4-bit carriers."),
                ("Extreme savings", "Cuts token usage by 93% to 98.4% compared to sending matrices as text."),
                ("Why it is vital", "Avoids the information collapse (Shannon DPI) caused by squashing vectors into words."),
            ],
            "img": "Pieza 04 — PMTP (PmtpShmBus & Helena).png",
            "img_caption": "Piece 4: PMTP (0 tokens local) and Helena (-98.4% tokens over 1D links).",
            "flow_label": "STORY THREAD · STEP 4",
            "flow_text": "DuckVM -> [ Piece 4: PMTP / Helena ] -> links Einsof, other AIs, and memory at 0 tokens.",
        },
        {
            "badge": "CHAPTER 4 · CONNECTIONS",
            "accent": CYAN,
            "title": "Piece 4 · Why PMTP Changes the Entire Puzzle",
            "subtitle": "The circulatory system uniting the Center with every piece without bottlenecks",
            "top_title": "Which pieces does PMTP connect?",
            "top_bullets": [
                ("Einsof <-> DuckVM <-> pgvector", "The LLM, virtual machine, and vector DB exchange direct binary states."),
                ("Local PC <-> ALADIN Server", "Links two LAN computers at high speed with cryptographic auth."),
                ("Boundary with Atelier", "Only when a human needs to see something does it render to a chart."),
            ],
            "bot_title": "What would happen without PMTP?",
            "bot_color": CORAL,
            "bot_bullets": [
                ("Deadly bottleneck", "Every step would turn into thousands of words, burning time, RAM, and money."),
                ("Precision loss", "Turning 64-bit numbers into rounded text loses mathematical detail at every hop."),
                ("Next piece", "With the highway ready, who guards the front door from dirty data? -> Talos In."),
            ],
            "img": "Pieza 04 — PMTP (PmtpShmBus & Helena).png",
            "img_caption": "Zero-copy circulatory system between the brain and its tools.",
            "flow_label": "CAUSAL LINK",
            "flow_text": "PMTP highway ready -> must guard the outside entrance -> Piece 5 (Talos In).",
        },
        # Piece 5: Talos In
        {
            "badge": "CHAPTER 5 · ENTRY CUSTOMS",
            "accent": AMBER,
            "title": "Piece 5 · Talos In: The Customs Guard at the Door",
            "subtitle": "Nothing enters the brain or the PMTP highway without passing this filter first",
            "top_title": "What is Talos In?",
            "top_bullets": [
                ("The first filter", "Receives emails, PDFs, spreadsheets, or human requests before they touch Einsof."),
                ("Strips noise", "Removes useless headers, messy HTML, and repeated text that would waste compute."),
                ("Blocks threats", "Stops prompt injections, broken files, or malformed inputs at the gate."),
            ],
            "bot_title": "How it connects and why it exists",
            "bot_color": EMERALD,
            "bot_bullets": [
                ("From the world to Einsof", "Turns human chaos (emails, docs) into clean packets ready for DuckVM/Einsof."),
                ("Why it saves resources", "The central brain never wastes cycles reading junk: it receives only verified signal."),
                ("Link to the outside", "If a cloud AI is needed, it hands off cleanly to Piece 6 (Talos Tap)."),
            ],
            "img": "Pieza 05 — Talos In (Aduana de Entrada).png",
            "img_caption": "Piece 5: Talos In filters, cleans, and validates everything before the center.",
            "flow_label": "STORY THREAD · STEP 5",
            "flow_text": "Outside world -> [ Piece 5: Talos In ] -> sends clean data to Einsof and Talos Tap.",
        },
        {
            "badge": "CHAPTER 5 · CONNECTIONS",
            "accent": AMBER,
            "title": "Piece 5 · How Talos In Protects Budget and Logic",
            "subtitle": "Filtering at the door stops noise from polluting memory or spiking costs",
            "top_title": "When a heavy file arrives",
            "top_bullets": [
                ("Without Talos In", "A 100-page PDF or giant log floods the LLM context window and breaks it."),
                ("With Talos In", "Extracts only relevant chunks and indexes or summarizes them before passing."),
                ("Traceability", "Every input is logged with its origin and validated format."),
            ],
            "bot_title": "Toward the external world",
            "bot_color": CYAN,
            "bot_bullets": [
                ("Path A (Local)", "Flows straight to Einsof + Mathesis + pgvector at $0 USD."),
                ("Path B (Cloud)", "When external frontier power is requested, connects to Talos Tap."),
                ("Why it matters", "Even when using ChatGPT or Gemini, you never send raw, unfiltered junk."),
            ],
            "img": "Pieza 05 — Talos In (Aduana de Entrada).png",
            "img_caption": "Smart customs: zero noise to the center, zero waste to the cloud.",
            "flow_label": "CAUSAL LINK",
            "flow_text": "Talos In cleans request -> if external AI is needed -> Piece 6 (Talos Tap).",
        },
        # Piece 6: Talos Tap
        {
            "badge": "CHAPTER 6 · BUDGET BRIDGE",
            "accent": VIOLET,
            "title": "Piece 6 · Talos Tap: Budget Bridge to Private APIs",
            "subtitle": "When the story needs Gemini, ChatGPT, or Claude without draining your wallet",
            "top_title": "What is Talos Tap?",
            "top_bullets": [
                ("Smart cloud connector", "Connects our system to private models (Gemini, OpenAI, Claude) when needed."),
                ("Real persistent cache", "Reuses long context already sent (Interactions API / previous_interaction_id)."),
                ("Measured savings", "Achieves up to 91.68% input token savings vs. re-sending everything each turn."),
            ],
            "bot_title": "How it connects and why it exists",
            "bot_color": EMERALD,
            "bot_bullets": [
                ("Hybrid without lock-in", "Einsof handles daily work at $0; Talos Tap calls the cloud only when it adds value."),
                ("Fed by Talos In / Einsof", "Sends only clean or Helena-packed queries, never raw noise."),
                ("Toward the human", "Now everything Einsof and Talos Tap think needs to be visible -> Piece 7 (Atelier)."),
            ],
            "img": "Pieza 06 — Talos Tap (Puente a APIs Privadas).png",
            "img_caption": "Piece 6: Talos Tap bridges private APIs while saving up to 91.68% via cache.",
            "flow_label": "STORY THREAD · STEP 6",
            "flow_text": "Einsof / Talos In -> [ Piece 6: Talos Tap ] -> cached SOTA query -> returns to system.",
        },
        {
            "badge": "CHAPTER 6 · CONNECTIONS",
            "accent": VIOLET,
            "title": "Piece 6 · Two Worlds United: Open + Private",
            "subtitle": "You do not have to choose between local sovereignty and commercial SOTA: Talos Tap unites them",
            "top_title": "Smart Cost Hierarchy",
            "top_bullets": [
                ("Tier 1 ($0 USD)", "Einsof at home (ALADIN / Ollama) handles 80%+ of daily tasks."),
                ("Tier 2 ($0 USD)", "Free-tier API pools with automatic rotation on 429 rate limits."),
                ("Tier 3 (Minimal cost)", "Paid APIs via Talos Tap with active cache (-91.68%) only when justified."),
            ],
            "bot_title": "Links to the rest of the puzzle",
            "bot_color": AMBER,
            "bot_bullets": [
                ("Audited outputs", "Cloud responses also pass through DuckVM and quality gates."),
                ("Stored in memory", "Useful answers are indexed in pgvector and GraphRAG so you never pay twice."),
                ("Next step", "How does a person see all this without reading code? -> Piece 7 (Atelier)."),
            ],
            "img": "Pieza 06 — Talos Tap (Puente a APIs Privadas).png",
            "img_caption": "Economic orchestration: local $0 first, smart cloud cache second.",
            "flow_label": "CAUSAL LINK",
            "flow_text": "Local + cloud brains coordinated -> need human showcase -> Piece 7 (Atelier).",
        },
        # Piece 7: Atelier
        {
            "badge": "CHAPTER 7 · HUMAN SHOWCASE",
            "accent": CYAN,
            "title": "Piece 7 · Atelier: The Visual Showcase for Humans",
            "subtitle": "Machines work in mathematical silence; Atelier translates results for you to see",
            "top_title": "What is Atelier?",
            "top_bullets": [
                ("The human-boundary UI", "A web studio displaying animated SVG charts, diagrams, and clear audio."),
                ("Zero walls of text", "Instead of dumping 5,000 log lines, it shows real state in motion."),
                ("Bimodal bridge", "Combines visuals + sound for accessibility and instant comprehension."),
            ],
            "bot_title": "How it connects and why it exists",
            "bot_color": EMERALD,
            "bot_bullets": [
                ("Reads from PMTP & Einsof", "Picks up solved state without slowing down internal AI teamwork."),
                ("Why it matters in the story", "Separates two worlds: pure math inside (0 tokens); human clarity outside."),
                ("Next need", "Before showing or saving anything, who guarantees zero silent bugs? -> antigravity_mcp."),
            ],
            "img": "Pieza 07 — Atelier (Studio y Puente Bimodal).png",
            "img_caption": "Piece 7: Atelier turns math states into clear animated SVG visuals.",
            "flow_label": "STORY THREAD · STEP 7",
            "flow_text": "PMTP / Einsof -> [ Piece 7: Atelier ] -> delivers clear visuals to the human.",
        },
        {
            "badge": "CHAPTER 7 · CONNECTIONS",
            "accent": CYAN,
            "title": "Piece 7 · Seeing Architecture in Motion",
            "subtitle": "Why a person grasps more in 10 seconds of animated SVG than reading 20 pages",
            "top_title": "The Minimal Boundary Principle",
            "top_bullets": [
                ("Human directs, not translates", "You set the direction and approve outcomes at the visual boundary."),
                ("Real accessibility", "Clear graphics + bimodal audio let any student or researcher use it."),
                ("Self-contained HTML5", "Runs directly in any browser with zero heavy dependencies."),
            ],
            "bot_title": "Bridge to safety and memory",
            "bot_color": AMBER,
            "bot_bullets": [
                ("Linked to quality gates", "Atelier only displays data that passed the 3 locks of antigravity_mcp."),
                ("Linked to the story", "Every diagram shows which piece talks to which and what real metric was measured."),
                ("Next piece", "Let us inspect the 3 locks protecting everything: Piece 8 (antigravity_mcp)."),
            ],
            "img": "Pieza 07 — Atelier (Studio y Puente Bimodal).png",
            "img_caption": "Clean human boundary: maximum understanding with minimum cognitive load.",
            "flow_label": "CAUSAL LINK",
            "flow_text": "Atelier displays results -> protected by 3 locks -> Piece 8 (antigravity_mcp).",
        },
        # Piece 8: antigravity_mcp
        {
            "badge": "CHAPTER 8 · THREE LOCKS",
            "accent": CORAL,
            "title": "Piece 8 · antigravity_mcp: The 3 Quality Locks",
            "subtitle": "The automatic referee stopping any piece from lying, breaking geometry, or losing meaning",
            "top_title": "What are the 3 Gates?",
            "top_bullets": [
                ("Gate 1 · Syntax & Finiteness", "Checks that .mth rules are valid with zero NaN, Infinity, or corrupt data."),
                ("Gate 2 · Stiefel Geometry", "Verifies real matrix isometry (<= 1e-15), measured directly on silicon."),
                ("Gate 3 · Semantic Meaning", "Validates that the answer actually matches what the human asked."),
            ],
            "bot_title": "How it connects and why it exists",
            "bot_color": EMERALD,
            "bot_bullets": [
                ("Guards between pieces", "Valid geometry can still be off-topic; that is why Gate 3 is mandatory."),
                ("Zero fictional victories", "Requires Exit Code 0 and raw logs: forbids simulated results."),
                ("Next step", "Everything passing all 3 locks deserves permanent memory -> pgvector."),
            ],
            "img": "Pieza 08 — antigravity_mcp (3 Compuertas).png",
            "img_caption": "Piece 8: Three independent gates (Syntax, Geometry, Semantics).",
            "flow_label": "STORY THREAD · STEP 8",
            "flow_text": "DuckVM / Einsof -> [ Piece 8: 3 MCP Gates ] -> only verified truth enters Memory (Piece 9).",
        },
        {
            "badge": "CHAPTER 8 · CONNECTIONS",
            "accent": CORAL,
            "title": "Piece 8 · Why 3 Locks Instead of Just 1",
            "subtitle": "Separating form, math, and meaning catches 100% of silent failures",
            "top_title": "The Common Mistake Elsewhere",
            "top_bullets": [
                ("Checking syntax only", "Code can compile cleanly and still compute total nonsense."),
                ("Checking norm only", "A vector can be unit-length and point to a completely wrong topic."),
                ("All 3 together", "Guarantee valid form + exact geometry + alignment with the question."),
            ],
            "bot_title": "Link to permanent memory",
            "bot_color": CYAN,
            "bot_bullets": [
                ("Stores only verified gold", "Prevents polluting the database with old hallucinations."),
                ("Connects to PostgreSQL 16", "Sends approved vectors straight into Piece 9 (pgvector)."),
                ("Transparency", "Every check is recorded with its Exit Code and timestamp."),
            ],
            "img": "Pieza 08 — antigravity_mcp (3 Compuertas).png",
            "img_caption": "Verifiable quality at every critical transition in the system.",
            "flow_label": "CAUSAL LINK",
            "flow_text": "Data certified by the 3 Gates -> stored by meaning in Piece 9 (pgvector).",
        },
        # Piece 9: pgvector
        {
            "badge": "CHAPTER 9 · VECTOR MEMORY",
            "accent": EMERALD,
            "title": "Piece 9 · pgvector (PostgreSQL 16): Library by Meaning",
            "subtitle": "Stores and searches ideas directly by their math vector, not keyword matching",
            "top_title": "What is pgvector in PostgreSQL 16?",
            "top_bullets": [
                ("A library by meaning", "Search 'save memory' and find notes on 'PMTP & 0 tokens' even without exact words."),
                ("Direct from vectors", "Receives vectors from Einsof/PMTP without converting back to text."),
                ("Zero SQLite", "Everything lives in professional PostgreSQL 16 with fast HNSW indexes."),
            ],
            "bot_title": "How it connects and why it exists",
            "bot_color": AMBER,
            "bot_bullets": [
                ("Feeds the Center (Einsof)", "When a new task starts, Einsof recalls useful past solutions in milliseconds."),
                ("Saves cloud tokens", "If we solved it before, we never pay to think it from scratch again."),
                ("Next piece", "Recalling isolated facts helps, but knowing what caused what is better -> GraphRAG."),
            ],
            "img": "Pieza 09 — pgvector (PostgreSQL 16 Directo desde Vectores).png",
            "img_caption": "Piece 9: pgvector indexes and retrieves states by meaning in milliseconds.",
            "flow_label": "STORY THREAD · STEP 9",
            "flow_text": "3 Gates -> [ Piece 9: pgvector PG16 ] -> links memories to Piece 10 (GraphRAG).",
        },
        {
            "badge": "CHAPTER 9 · CONNECTIONS",
            "accent": EMERALD,
            "title": "Piece 9 · From Flat Memory to Connected Knowledge",
            "subtitle": "How PostgreSQL 16 stores both exact tables and semantic vectors together",
            "top_title": "Two Layers in PostgreSQL 16",
            "top_bullets": [
                ("polydim_active_db", "Stores exact data: events, accounts, verified metrics, and configs."),
                ("polydim_vec_db", "Stores meaning vectors and history indexed with HNSW."),
                ("Single source of truth", "Every agent and script queries one unified database."),
            ],
            "bot_title": "The leap to causality",
            "bot_color": VIOLET,
            "bot_bullets": [
                ("Limit of similarity alone", "Knowing A and B look alike does not tell you if A caused B or fixed B."),
                ("The solution", "On top of pgvector we build a cause-and-effect graph: Piece 10 (GraphRAG)."),
                ("Result", "Deep memory that never suffers amnesia when a chat closes."),
            ],
            "img": "Pieza 09 — pgvector (PostgreSQL 16 Directo desde Vectores).png",
            "img_caption": "Unified PostgreSQL 16: transactional data + vector search.",
            "flow_label": "CAUSAL LINK",
            "flow_text": "pgvector finds similar memories -> Piece 10 (GraphRAG) builds the causal story.",
        },
        # Piece 10: GraphRAG
        {
            "badge": "CHAPTER 10 · CAUSAL MEMORY",
            "accent": VIOLET,
            "title": "Piece 10 · GraphRAG: The Amnesia-Free Notebook",
            "subtitle": "Tracks what caused what, which bug was already fixed, and how projects relate",
            "top_title": "What is GraphRAG?",
            "top_bullets": [
                ("A map of relationships", "Stores nodes (Pieces, Theorems, Bugs) and arrows (causes, fixes, uses)."),
                ("Zero cross-chat amnesia", "When you open a new session, the system already knows what happened yesterday."),
                ("Learns from mistakes", "If an approach failed before, it remembers why and avoids repeating it."),
            ],
            "bot_title": "How it connects and why it exists",
            "bot_color": EMERALD,
            "bot_bullets": [
                ("Works with pgvector", "pgvector finds nearby nodes; GraphRAG walks the causal links."),
                ("Returns to Center (Einsof)", "Closes the loop by feeding the LLM live, exact context with zero fluff."),
                ("Final technical piece", "We have 10 great pieces. How does anyone install them easily? -> Suite."),
            ],
            "img": "Pieza 10 — GraphRAG (Memoria Causal).png",
            "img_caption": "Piece 10: GraphRAG links nodes and causes to eliminate cross-session amnesia.",
            "flow_label": "STORY THREAD · STEP 10",
            "flow_text": "pgvector -> [ Piece 10: GraphRAG ] -> returns live causal memory to Center (Einsof).",
        },
        {
            "badge": "CHAPTER 10 · CONNECTIONS",
            "accent": VIOLET,
            "title": "Piece 10 · The Complete Memory Loop",
            "subtitle": "How Einsof learns from every session without re-reading gigabytes of old chats",
            "top_title": "Before vs. With GraphRAG",
            "top_bullets": [
                ("Without GraphRAG", "Every new chat starts from zero: you must copy-paste giant handover prompts."),
                ("With GraphRAG", "A compact causal summary enters the Center in milliseconds."),
                ("Window protection", "Prevents flooding the LLM window with raw old transcripts."),
            ],
            "bot_title": "Ready to package everything",
            "bot_color": AMBER,
            "bot_bullets": [
                ("10 connected pieces", "Center -> Rule -> VM -> Highway -> Customs -> Cloud -> Showcase -> Locks -> Memory."),
                ("The last step", "A student or colleague should never configure 10 tools by hand."),
                ("The solution", "Piece 11: polydim-suite, everything ready in one click."),
            ],
            "img": "Pieza 10 — GraphRAG (Memoria Causal).png",
            "img_caption": "The full memory cycle closes by feeding clean context back to the LLM.",
            "flow_label": "CAUSAL LINK",
            "flow_text": "All 10 pieces work together -> Piece 11 (polydim-suite) packages them in 1 click.",
        },
        # Piece 11: Suite
        {
            "badge": "CHAPTER 11 · 1-CLICK",
            "accent": CYAN,
            "title": "Piece 11 · Suite (polydim-suite): All United in 1 Click",
            "subtitle": "So students, teachers, and researchers start immediately without fighting setup",
            "top_title": "What is polydim-suite?",
            "top_bullets": [
                ("Single installer & launcher", "Bundles Einsof, Mathesis, DuckVM, PMTP, Talos, Atelier, MCP, and PG16 in one package."),
                ("Zero friction", "One command or double-click gets everything running for non-devops users."),
                ("Open code & weights", "Verifiable GGUF / safetensors standard, $0 USD for study and research."),
            ],
            "bot_title": "Why it crowns the puzzle",
            "bot_color": EMERALD,
            "bot_bullets": [
                ("From theory to real silicon", "Every piece in this story runs for real on your machine or server."),
                ("Cross-platform", "Runs on Windows, Linux, and local nodes like ALADIN."),
                ("Now the climax", "With everything wired, let us see why barrier-FREE cowork is so crucial."),
            ],
            "img": "Pieza 11 — Suite (polydim-suite 1-Clic).png",
            "img_caption": "Piece 11: polydim-suite packages all 10 prior pieces into 1 click.",
            "flow_label": "STORY THREAD · STEP 11",
            "flow_text": "Pieces 1 to 10 -> [ Piece 11: polydim-suite ] -> ready for barrier-free Cowork.",
        },
        {
            "badge": "CHAPTER 11 · CONNECTIONS",
            "accent": CYAN,
            "title": "Piece 11 · From Loose Parts to a Synced Orchestra",
            "subtitle": "Each piece has a single clear job; together they eliminate traditional waste",
            "top_title": "Summary of the Causal Chain",
            "top_bullets": [
                ("Center + Exactness", "Einsof thinks -> Mathesis formalizes -> DuckVM executes in RAM."),
                ("Transport + Boundaries", "PMTP moves at 0 tokens -> Talos In filters -> Talos Tap caches cloud -> Atelier shows."),
                ("Control + Memory", "3 Gates certify -> pgvector + GraphRAG remember -> Suite installs."),
            ],
            "bot_title": "The key closing question",
            "bot_color": CORAL,
            "bot_bullets": [
                ("What if we break this?", "What happens if we put human barriers at every step of this orchestra?"),
                ("Climax spoiler", "Token costs explode and human logic collapses."),
                ("Let us see why", "Final Chapter: Barrier-Heavy Cowork vs. Real Cowork (Base Piece)."),
            ],
            "img": "Pieza 11 — Suite (polydim-suite 1-Clic).png",
            "img_caption": "The complete orchestra ready to run without friction.",
            "flow_label": "STORY THREAD · CLIMAX",
            "flow_text": "Complete Suite -> proves why barrier-heavy Cowork fails -> Final Chapter.",
        },
        # Climax: Barrier-heavy vs Barrier-free Cowork
        {
            "badge": "CLIMAX · TODAY'S MISTAKE",
            "accent": CORAL,
            "title": "Step-by-Step Barriers = Massive Token Waste",
            "subtitle": "Why forcing AI to ask permission and speak text at every micro-step destroys efficiency",
            "top_title": "What happens with barriers at every step",
            "top_bullets": [
                ("Constant re-serialization", "Every barrier forces 64-bit vectors into thousands of words (JSON/Markdown)."),
                ("Context repeated endlessly", "At every pause, the entire history must be re-sent so the next AI catches up."),
                ("Math loss (DPI)", "Squashing a rich space into 1D text destroys information irreversibly."),
            ],
            "bot_title": "The real cost in money and time",
            "bot_color": AMBER,
            "bot_bullets": [
                ("From $0 to huge bills", "What costs 0 tokens and 169 µs via PMTP burns tens of thousands of tokens with barriers."),
                ("Unbearable latency", "Every text round-trip plus manual gate adds dead seconds or minutes."),
                ("And even worse...", "It does not just burn tokens: it drives human logic crazy."),
            ],
            "img": "pagina8.png",
            "img_caption": "Comparison: barrier-heavy text funnel vs. continuous PMTP flow.",
            "flow_label": "CLIMAX · PART 1",
            "flow_text": "Barrier at every step -> burns tokens + loses precision -> breaks human logic.",
        },
        {
            "badge": "CLIMAX · HUMAN LOGIC",
            "accent": CORAL,
            "title": "Step-by-Step Barriers = Madness for Human Logic",
            "subtitle": "The human brain is not built to audit internal machine bureaucracy step by step",
            "top_title": "Why it overwhelms the person",
            "top_bullets": [
                ("Micro-approval fatigue", "If AI stops 20 times per task to ask technical trivia, you stop thinking."),
                ("Blind clicking", "Nobody can read 30,000 tokens of intermediate JSON: you end up clicking 'Approve' blindly."),
                ("Losing the goal", "You drown in step-by-step bureaucracy and forget the real problem you wanted solved."),
            ],
            "bot_title": "The absurdity of that logic",
            "bot_color": AMBER,
            "bot_bullets": [
                ("Simple analogy", "Like stopping a surgeon every 3 seconds to explain which muscle fiber they touched."),
                ("Fake sense of control", "50 manual brakes do not add safety: they cause errors through human fatigue."),
                ("The real solution", "Automatic control inside (DuckVM + 3 Gates) and 1 clear boundary for the human."),
            ],
            "img": "pagina8.png",
            "img_caption": "Humans should steer direction at the boundary, not read internal wires.",
            "flow_label": "CLIMAX · PART 2",
            "flow_text": "Internal barriers = human madness -> Solution: Continuous Cowork + Single Boundary.",
        },
        {
            "badge": "CLIMAX · THE SOLUTION",
            "accent": EMERALD,
            "title": "Base Piece · Real Barrier-Free Cowork",
            "subtitle": "Machines collaborate in pure math at 0 tokens; you decide clearly at the boundary",
            "top_title": "How healthy Cowork operates",
            "top_bullets": [
                ("Under the hood: free flow", "Einsof, DuckVM, PMTP, and pgvector collaborate in microseconds without text."),
                ("Safety without nagging", "Talos In and the 3 antigravity_mcp Gates catch errors silently."),
                ("Up front: total clarity", "Atelier gives you animated SVG charts + simple plain-language decisions."),
            ],
            "bot_title": "Measured benefits",
            "bot_color": CYAN,
            "bot_bullets": [
                ("Internal tokens", "0 tokens between local pieces (169 µs via PMTP) and -91.68% in cloud (Talos Tap)."),
                ("100% human focus", "You focus on strategy and outcomes, never on plumbing between AIs."),
                ("End of story", "Every piece works for you, instead of you working for machine bureaucracy."),
            ],
            "img": "pagina8.png",
            "img_caption": "Base Piece: Continuous AI cowork + clean human interface in Atelier.",
            "flow_label": "END OF STORY",
            "flow_text": "Center (Einsof) -> 11 connected Pieces -> Barrier-free Cowork -> Human free to create.",
        },
    ],
    "summary": {
        "badge": "CLOSING · THE TWO PATHS",
        "accent": EMERALD,
        "title": "The Complete Puzzle: Your Choice in 1 Click",
        "subtitle": "The whole story summed up in two compatible paths and links to try it today",
        "left_title": "Path A · Sovereign at Home ($0 USD)",
        "left_color": EMERALD,
        "left_bullets": [
            ("Center + Rules", "Einsof (open weights) + Mathesis (.mth) + MathesisDuckVM in your RAM."),
            ("Highway + Memory", "PMTP (0 tokens, 169 µs) + PostgreSQL 16 (pgvector + GraphRAG)."),
            ("Control + Showcase", "Talos In + 3 MCP Gates + Atelier animated SVG in 1 click (Suite)."),
        ],
        "right_title": "Path B · Hybrid Cloud + Links",
        "right_color": CYAN,
        "right_bullets": [
            ("Budget bridge", "Talos Tap connects Gemini, ChatGPT, and Claude saving up to 91.68% via cache."),
            ("Official GitHub", "github.com/AGT1973/POLYDIM_EinSof/tree/main/_______pptx"),
            ("Public Google Drive", "drive.google.com/drive/folders/1UwZz8s7isU4S30kQe1Ct8LtuKQFPmvMZ"),
        ],
    },
}


def build_deck(spec: dict, out_path: Path):
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)

    total = 2 + len(spec["pieces"]) + 1  # 1 + 1 + 25 + 1 = 28
    footer = spec["footer"]

    add_cover(prs, spec["cover"], total, footer)
    add_glossary_or_summary(prs, spec["glossary"], 2, total, footer)
    for idx, piece in enumerate(spec["pieces"], start=3):
        add_piece_slide(prs, piece, idx, total, footer)
    add_glossary_or_summary(prs, spec["summary"], total, total, footer)

    prs.save(str(out_path))
    print(f"SAVED: {out_path} ({len(prs.slides)} slides)")


if __name__ == "__main__":
    build_deck(SLIDES_ES, BASE / "POLYDIM_PPTX5_ARQUITECTURA_SUITE_ES_v4_2026_12.pptx")
    build_deck(SLIDES_EN, BASE / "POLYDIM_PPTX5_SUITE_ARCHITECTURE_EN_v4_2026_12.pptx")
