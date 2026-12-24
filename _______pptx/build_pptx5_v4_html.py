"""
Generates standalone interactive HTML5 + Animated SVG Story Viewers (ES & EN) for PPTX5 v4.
Reads SLIDES_ES / SLIDES_EN from build_pptx5_v4_story.py and embeds piece thumbnails as base64.
"""
import base64
import importlib.util
import io
import json
from pathlib import Path
from PIL import Image

BASE = Path(r"E:\SUITE\_______pptx")
spec_mod = importlib.util.spec_from_file_location("pptx5_v4", str(BASE / "build_pptx5_v4_story.py"))
mod = importlib.util.module_from_spec(spec_mod)
spec_mod.loader.exec_module(mod)


def img_b64(name: str) -> str:
    p = mod.img_path(name)
    im = Image.open(p).convert("RGB")
    im.thumbnail((720, 480))
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=82, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def build_html(deck: dict, lang: str, out_path: Path):
    is_es = lang == "es"
    cards = []
    seen_imgs = {}
    for idx, p in enumerate(deck["pieces"], start=1):
        img_key = p["img"]
        if img_key not in seen_imgs:
            seen_imgs[img_key] = img_b64(img_key)
        cards.append({
            "idx": idx,
            "badge": p["badge"],
            "title": p["title"],
            "subtitle": p["subtitle"],
            "top_title": p["top_title"],
            "top_bullets": p["top_bullets"],
            "bot_title": p["bot_title"],
            "bot_bullets": p["bot_bullets"],
            "flow_label": p["flow_label"],
            "flow_text": p["flow_text"],
            "img": seen_imgs[img_key],
            "img_caption": p["img_caption"],
        })

    data_json = json.dumps(cards, ensure_ascii=False)
    cover_title = "El Cuento de POLYDIM-EinsofOS: Del Centro LLM al Cowork sin Barreras" if is_es else "The Story of POLYDIM-EinsofOS: From LLM Center to Barrier-Free Cowork"
    sub = "Visualizador SVG Animado Interactivo · 25 Escenas desde el Centro (Einsof) · Nivel Alto + Nivel Bajo" if is_es else "Interactive Animated SVG Viewer · 25 Scenes from the Center (Einsof) · High & Low Level"
    btn_prev = "← Anterior" if is_es else "← Previous"
    btn_next = "Siguiente →" if is_es else "Next →"
    btn_play = "▶ Reproducir Cuento" if is_es else "▶ Play Story"
    btn_pause = "⏸ Pausar" if is_es else "⏸ Pause"
    gh_url = "https://github.com/AGT1973/POLYDIM_EinSof/tree/main/_______pptx"
    gd_url = "https://drive.google.com/drive/folders/1UwZz8s7isU4S30kQe1Ct8LtuKQFPmvMZ"

    html = f"""<!DOCTYPE html>
<html lang="{lang}">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>{cover_title}</title>
<style>
  :root {{
    --bg:#0b1120; --card:#131c31; --alt:#18243d; --bd:#283a5e;
    --tx:#f1f5f9; --mu:#94a3b8; --cy:#38bdf8; --em:#34d399; --am:#fbbf24; --co:#fb7185; --vi:#a78bfa;
  }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif; background:var(--bg); color:var(--tx); }}
  header {{ padding:16px 24px; border-bottom:1px solid var(--bd); display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:12px; background:#0f172a; }}
  h1 {{ margin:0; font-size:20px; color:var(--cy); }}
  .sub {{ font-size:13px; color:var(--mu); margin-top:4px; }}
  .links a {{ display:inline-block; padding:7px 12px; border-radius:8px; text-decoration:none; font-size:12px; font-weight:600; margin-left:8px; border:1px solid var(--bd); color:var(--tx); background:var(--card); }}
  .links a:hover {{ border-color:var(--cy); color:var(--cy); }}
  .wrap {{ max-width:1360px; margin:0 auto; padding:18px; display:grid; grid-template-columns:1.05fr 1.2fr; gap:18px; }}
  @media (max-width:980px) {{ .wrap {{ grid-template-columns:1fr; }} }}
  .panel {{ background:var(--card); border:1px solid var(--bd); border-radius:14px; padding:16px; }}
  .controls {{ display:flex; flex-wrap:wrap; gap:8px; align-items:center; margin-bottom:12px; }}
  button {{ background:var(--alt); color:var(--tx); border:1px solid var(--bd); padding:8px 14px; border-radius:8px; cursor:pointer; font-weight:600; font-size:13px; }}
  button:hover {{ border-color:var(--cy); color:var(--cy); }}
  button.primary {{ background:#0284c7; border-color:#38bdf8; color:#fff; }}
  .badge {{ display:inline-block; padding:4px 10px; border-radius:999px; font-size:11px; font-weight:700; letter-spacing:.04em; background:rgba(56,189,248,.15); color:var(--cy); border:1px solid rgba(56,189,248,.4); }}
  .card-title {{ margin:8px 0 4px; font-size:22px; }}
  .card-sub {{ margin:0 0 12px; color:var(--mu); font-size:14px; }}
  .box {{ background:var(--alt); border:1px solid var(--bd); border-radius:10px; padding:12px; margin-bottom:10px; }}
  .box h3 {{ margin:0 0 8px; font-size:14px; color:var(--cy); }}
  .box.amber h3 {{ color:var(--am); }}
  .box ul {{ margin:0; padding-left:18px; font-size:13.5px; line-height:1.45; }}
  .box li {{ margin-bottom:5px; }}
  .flow {{ background:#0f172a; border:1px dashed var(--em); border-radius:10px; padding:10px 12px; font-size:13px; color:var(--em); }}
  .piece-img {{ width:100%; border-radius:10px; border:1px solid var(--bd); max-height:300px; object-fit:contain; background:#090d16; }}
  .cap {{ font-size:12px; color:var(--mu); text-align:center; margin-top:6px; }}
  .pills {{ display:flex; flex-wrap:wrap; gap:6px; margin-top:12px; }}
  .pill {{ padding:4px 9px; border-radius:6px; font-size:11px; background:var(--alt); border:1px solid var(--bd); cursor:pointer; color:var(--mu); }}
  .pill.active {{ background:var(--cy); color:#0b1120; font-weight:700; border-color:var(--cy); }}
  svg {{ width:100%; height:auto; display:block; background:#090e1a; border-radius:12px; border:1px solid var(--bd); }}
</style>
</head>
<body>
<header>
  <div>
    <h1>{cover_title}</h1>
    <div class="sub">{sub}</div>
  </div>
  <div class="links">
    <a href="{gh_url}" target="_blank">GitHub (POLYDIM_EinSof)</a>
    <a href="{gd_url}" target="_blank">Google Drive (Atelier Latest)</a>
  </div>
</header>

<div class="wrap">
  <div class="panel">
    <svg viewBox="0 0 640 460" xmlns="http://www.w3.org/2000/svg">
      <defs>
        <radialGradient id="glow" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stop-color="#38bdf8" stop-opacity="0.35"/>
          <stop offset="100%" stop-color="#090e1a" stop-opacity="0"/>
        </radialGradient>
      </defs>
      <circle cx="320" cy="220" r="190" fill="url(#glow)"/>
      <!-- Orbital ring -->
      <circle cx="320" cy="220" r="150" fill="none" stroke="#1e293b" stroke-width="2" stroke-dasharray="6 6"/>
      <!-- Causal connections from center Einsof -->
      <g stroke="#38bdf8" stroke-width="1.6" stroke-opacity="0.55">
        <line x1="320" y1="220" x2="320" y2="62"/>
        <line x1="320" y1="220" x2="435" y2="92"/>
        <line x1="320" y1="220" x2="485" y2="180"/>
        <line x1="320" y1="220" x2="465" y2="290"/>
        <line x1="320" y1="220" x2="385" y2="365"/>
        <line x1="320" y1="220" x2="255" y2="365"/>
        <line x1="320" y1="220" x2="175" y2="290"/>
        <line x1="320" y1="220" x2="155" y2="180"/>
        <line x1="320" y1="220" x2="205" y2="92"/>
      </g>
      <!-- Animated zero-token packets -->
      <circle r="4" fill="#34d399"><animateMotion dur="2.2s" repeatCount="indefinite" path="M320,220 L320,62"/></circle>
      <circle r="4" fill="#38bdf8"><animateMotion dur="2.6s" repeatCount="indefinite" path="M320,220 L485,180"/></circle>
      <circle r="4" fill="#fbbf24"><animateMotion dur="2.4s" repeatCount="indefinite" path="M320,220 L385,365"/></circle>
      <circle r="4" fill="#a78bfa"><animateMotion dur="2.8s" repeatCount="indefinite" path="M320,220 L175,290"/></circle>
      <circle r="4" fill="#fb7185"><animateMotion dur="2.5s" repeatCount="indefinite" path="M320,220 L205,92"/></circle>

      <!-- Center Node: EINSOF -->
      <circle cx="320" cy="220" r="46" fill="#0f172a" stroke="#38bdf8" stroke-width="3"/>
      <text x="320" y="216" text-anchor="middle" fill="#f1f5f9" font-size="14" font-weight="700">EINSOF</text>
      <text x="320" y="234" text-anchor="middle" fill="#38bdf8" font-size="10">LLM Centro ($0)</text>

      <!-- Piece Nodes -->
      <g font-size="10.5" font-weight="600" text-anchor="middle">
        <rect x="270" y="34" width="100" height="28" rx="7" fill="#131c31" stroke="#34d399"/><text x="320" y="52" fill="#34d399">Mathesis (.mth)</text>
        <rect x="395" y="76" width="96" height="28" rx="7" fill="#131c31" stroke="#38bdf8"/><text x="443" y="94" fill="#38bdf8">DuckVM (RAM)</text>
        <rect x="455" y="166" width="104" height="28" rx="7" fill="#131c31" stroke="#34d399"/><text x="507" y="184" fill="#34d399">PMTP (0 tok)</text>
        <rect x="425" y="276" width="106" height="28" rx="7" fill="#131c31" stroke="#a78bfa"/><text x="478" y="294" fill="#a78bfa">pgvector+Graph</text>
        <rect x="340" y="355" width="96" height="28" rx="7" fill="#131c31" stroke="#fbbf24"/><text x="388" y="373" fill="#fbbf24">Talos In</text>
        <rect x="200" y="355" width="104" height="28" rx="7" fill="#131c31" stroke="#fb7185"/><text x="252" y="373" fill="#fb7185">3 Compuertas</text>
        <rect x="112" y="276" width="102" height="28" rx="7" fill="#131c31" stroke="#fbbf24"/><text x="163" y="294" fill="#fbbf24">Talos Tap</text>
        <rect x="92" y="166" width="98" height="28" rx="7" fill="#131c31" stroke="#38bdf8"/><text x="141" y="184" fill="#38bdf8">Atelier SVG</text>
        <rect x="146" y="76" width="106" height="28" rx="7" fill="#131c31" stroke="#34d399"/><text x="199" y="94" fill="#34d399">Suite + Cowork</text>
      </g>

      <!-- Bottom comparison strip -->
      <rect x="20" y="408" width="600" height="38" rx="8" fill="#131c31" stroke="#fb7185" stroke-opacity="0.6"/>
      <text x="320" y="431" text-anchor="middle" fill="#f1f5f9" font-size="11.5">
        {"Cowork SIN barreras internas = 0 tokens internos + 1 frontera humana clara" if is_es else "Barrier-FREE internal Cowork = 0 internal tokens + 1 clear human boundary"}
      </text>
    </svg>

    <div style="margin-top:12px;">
      <img id="pieceImg" class="piece-img" src="" alt="Piece"/>
      <div id="imgCap" class="cap"></div>
    </div>
  </div>

  <div class="panel">
    <div class="controls">
      <button onclick="prev()">{btn_prev}</button>
      <button onclick="next()">{btn_next}</button>
      <button id="playBtn" class="primary" onclick="togglePlay()">{btn_play}</button>
      <span id="counter" style="margin-left:auto;font-size:13px;color:var(--mu);"></span>
    </div>
    <span id="badge" class="badge"></span>
    <h2 id="title" class="card-title"></h2>
    <p id="sub" class="card-sub"></p>

    <div class="box">
      <h3 id="topTitle"></h3>
      <ul id="topList"></ul>
    </div>
    <div class="box amber">
      <h3 id="botTitle"></h3>
      <ul id="botList"></ul>
    </div>
    <div class="flow">
      <strong id="flowLabel"></strong>: <span id="flowText"></span>
    </div>

    <div id="pills" class="pills"></div>
  </div>
</div>

<script>
const CARDS = {data_json};
let cur = 0;
let timer = null;

function render() {{
  const c = CARDS[cur];
  document.getElementById('counter').textContent = (cur + 1) + ' / ' + CARDS.length;
  document.getElementById('badge').textContent = c.badge;
  document.getElementById('title').textContent = c.title;
  document.getElementById('sub').textContent = c.subtitle;
  document.getElementById('topTitle').textContent = c.top_title;
  document.getElementById('botTitle').textContent = c.bot_title;
  document.getElementById('flowLabel').textContent = c.flow_label;
  document.getElementById('flowText').textContent = c.flow_text;
  document.getElementById('pieceImg').src = c.img;
  document.getElementById('imgCap').textContent = c.img_caption;

  const tl = document.getElementById('topList');
  tl.innerHTML = c.top_bullets.map(b => `<li><strong>${{b[0]}}:</strong> ${{b[1]}}</li>`).join('');
  const bl = document.getElementById('botList');
  bl.innerHTML = c.bot_bullets.map(b => `<li><strong>${{b[0]}}:</strong> ${{b[1]}}</li>`).join('');

  document.querySelectorAll('.pill').forEach((el, i) => el.classList.toggle('active', i === cur));
}}

function prev() {{ cur = (cur - 1 + CARDS.length) % CARDS.length; render(); }}
function next() {{ cur = (cur + 1) % CARDS.length; render(); }}
function go(i) {{ cur = i; render(); }}
function togglePlay() {{
  const btn = document.getElementById('playBtn');
  if (timer) {{
    clearInterval(timer); timer = null;
    btn.textContent = {json.dumps(btn_play)};
  }} else {{
    timer = setInterval(next, 5500);
    btn.textContent = {json.dumps(btn_pause)};
  }}
}}

const pills = document.getElementById('pills');
CARDS.forEach((c, i) => {{
  const s = document.createElement('span');
  s.className = 'pill';
  s.textContent = (i + 1);
  s.title = c.title;
  s.onclick = () => go(i);
  pills.appendChild(s);
}});
render();
</script>
</body>
</html>"""
    out_path.write_text(html, encoding="utf-8")
    print(f"HTML SAVED: {out_path} ({out_path.stat().st_size} B)")


if __name__ == "__main__":
    build_html(mod.SLIDES_ES, "es", BASE / "POLYDIM_PPTX5_VISUALIZADOR_SVG_ANIMADO_ES_v4_2026_12.html")
    build_html(mod.SLIDES_EN, "en", BASE / "POLYDIM_PPTX5_ANIMATED_SVG_VIEWER_EN_v4_2026_12.html")
