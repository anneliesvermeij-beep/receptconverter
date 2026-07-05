"""
Cookidoo Converter — zet gewone recepten om naar Cookidoo TM7-formaat.

FASE 1 + 2 + 3 (dit bestand):
  - Invoer via 📝 tekst, 🔗 URL (pagina ophalen) of 📷 foto (Claude leest de afbeelding).
  - Conversie naar Cookidoo TM7-formaat met een vaste conversie-prompt.
  - Opslag + doorzoekbare bibliotheek (Supabase als secrets aanwezig, anders lokaal JSON).

Latere fase (nog niet gebouwd, structuur houdt er rekening mee):
  - Fase 4: optioneel browser-automatisering (Playwright) naar Cookidoo "My Recipes".

Opzet volgt dezelfde structuur als de Lead Finder-app:
  - st.secrets voor sleutels, met lokale fallback, zodat lokaal testen makkelijk is.
  - @st.cache_resource voor de clients (Anthropic + Supabase).
"""

from __future__ import annotations

import base64
import hmac
import io
import json
import os
import uuid
from datetime import datetime

import anthropic
import requests
import streamlit as st
from bs4 import BeautifulSoup
from PIL import Image

# --------------------------------------------------------------------------- #
# Configuratie
# --------------------------------------------------------------------------- #

# Beschikbare Claude-modellen. Opus 4.8 = hoogste kwaliteit; Sonnet 4.6 = sneller/goedkoper.
MODELS: dict[str, str] = {
    "Claude Opus 4.8 — beste kwaliteit": "claude-opus-4-8",
    "Claude Sonnet 4.6 — sneller en goedkoper": "claude-sonnet-4-6",
}

MAX_URL_TEXT_CHARS = 20000   # opgehaalde pagina-tekst afkappen (met melding) als die enorm is
MAX_IMAGE_EDGE = 1568        # foto's verkleinen tot deze langste zijde (px) voor snelheid/kosten
LOCAL_DB_FILE = "recipes_local.json"  # lokale opslag-fallback

# De conversie-prompt die elke keer als system-prompt naar Claude gaat.
# Bewust in het Engels gehouden (zoals aangeleverd) zodat de Cookidoo-opmaak consistent blijft.
CONVERSION_PROMPT = """You are a Thermomix TM7 recipe expert who writes recipes in the official Cookidoo format. Your task is to convert the recipe provided below into proper Cookidoo-style TM7 instructions.

INPUT HANDLING: The recipe may come as typed text, a website link, or a photo. If it is an image, read all the text carefully first. Ignore decorative text, page numbers, and advertisements.

INGREDIENTS — for each ingredient, provide:
- The ingredient name
- A preparation note where relevant (e.g. "hulled, cut into halves" or "cored and cut into pieces")
- The quantity in grams or millilitres where possible (convert cups/spoons to metric)

PREPARATION — write numbered steps as natural, flowing sentences. Embed the TM7 settings in bold inside each sentence, using this exact format: [time]/[temperature]/[speed]

Example: "Add onion and chop 5 sec/speed 5. Scrape down sides, add oil and sauté 3 min/120°C/speed 1."

Use only these temperatures: 37°C, 50°C, 60°C, 70°C, 80°C, 90°C, 100°C, 110°C, 120°C, 130°C, or Varoma. Use only these speeds: speed 1 to speed 10, Gentle stir setting, or Reverse blade.

THERMOMIX LIMITATIONS — if a step cannot be done in the TM7 (such as browning in a separate pan, deep frying, or oven baking), write it as a plain sentence without bold settings and add "(outside TM7)" at the end.

TIPS — end with a short "Tips" section containing 1 to 3 practical tips specific to this recipe.

RULES:
- Do not invent steps that are not in the original recipe.
- Keep the language simple and clear.
- Match the calm, instructional tone of official Cookidoo recipes.
- Write everything in the same language as the recipe that was provided.

OUTPUT FORMAT (optimised for reading on a phone, plain Markdown):
- Start with the recipe title as a level-1 heading: "# Title".
- Under the title, add one short line with the number of servings and the total time when known.
- "## Ingredients" — a bullet list, one ingredient per line as: quantity + name, with any preparation note in brackets.
- "## Preparation" — a numbered list; keep each step short and put the TM7 settings in bold.
- "## Tips" — a short bullet list.
- Use the section headings in the same language as the recipe. Keep lines short and add no commentary outside these sections."""

# Prompt + schema voor het uittrekken van losse velden (voor opslag/zoeken).
EXTRACT_PROMPT = """You extract structured fields from an already-converted Cookidoo TM7 recipe.
Respond in the SAME language as the recipe.
For tm_models, list which Thermomix models the recipe suits — always include "TM7"; add "TM6" or "TM5" only if clearly compatible (default ["TM7"]).
category is a short word or phrase (e.g. jam, soep, taart, hoofdgerecht).
If a field is unknown, use an empty string or an empty list."""

# Nep-resultaat voor de testmodus (geen API-key nodig, geen echte Claude-aanroep).
DEMO_RESULT = """# Tomatensoep met basilicum (testmodus)
2 personen · 30 minuten totaal

## Ingrediënten
- 500 g tomaten (in stukken)
- 1 ui (gesnipperd)
- 2 teentjes knoflook
- 20 g olijfolie
- 500 g groentebouillon
- 10 blaadjes basilicum

## Bereiding
1. Ui en knoflook fijnhakken **5 sec/speed 7**.
2. Olijfolie toevoegen en aanfruiten **3 min/120°C/speed 1**.
3. Tomaten, bouillon en basilicum toevoegen en pureren **40 sec/speed 8**.
4. Laten sudderen **15 min/100°C/speed 2**.

## Tips
- Dit is een nep-testresultaat uit de testmodus — er is geen Claude-aanroep gedaan.
- Zet de testmodus uit in de zijbalk zodra je een echte API-sleutel hebt.
"""

DEMO_METADATA = {
    "recipe_name": "Tomatensoep met basilicum (testmodus)",
    "category": "soep",
    "tm_models": ["TM7", "TM6"],
    "prep_time": "10 minuten",
    "total_time": "30 minuten",
    "servings": "2 personen",
    "ingredients": [
        {"name": "tomaten", "prep_note": "in stukken", "quantity": "500 g"},
        {"name": "ui", "prep_note": "gesnipperd", "quantity": "1 stuk"},
    ],
    "steps": [
        "Ui en knoflook fijnhakken.",
        "Aanfruiten in olijfolie.",
        "Tomaten, bouillon en basilicum toevoegen en pureren.",
        "Laten sudderen.",
    ],
    "tips": ["Dit is een nep-testresultaat uit de testmodus."],
}

RECIPE_SCHEMA = {
    "type": "object",
    "properties": {
        "recipe_name": {"type": "string"},
        "category": {"type": "string"},
        "tm_models": {"type": "array", "items": {"type": "string", "enum": ["TM7", "TM6", "TM5"]}},
        "prep_time": {"type": "string"},
        "total_time": {"type": "string"},
        "servings": {"type": "string"},
        "ingredients": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "prep_note": {"type": "string"},
                    "quantity": {"type": "string"},
                },
                "required": ["name", "prep_note", "quantity"],
                "additionalProperties": False,
            },
        },
        "steps": {"type": "array", "items": {"type": "string"}},
        "tips": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "recipe_name", "category", "tm_models", "prep_time", "total_time",
        "servings", "ingredients", "steps", "tips",
    ],
    "additionalProperties": False,
}


# --------------------------------------------------------------------------- #
# Sleutels & clients (met lokale fallback, net als Lead Finder)
# --------------------------------------------------------------------------- #

def resolve_api_key() -> tuple[str, str]:
    """Zoek de Anthropic-sleutel: eerst st.secrets, dan omgevingsvariabele, dan handmatig."""
    try:
        key = st.secrets.get("ANTHROPIC_API_KEY")
        if key:
            return key, "secrets"
    except Exception:
        pass
    key = os.environ.get("ANTHROPIC_API_KEY")
    if key:
        return key, "omgeving"
    return st.session_state.get("manual_api_key", ""), "handmatig"


@st.cache_resource(show_spinner=False)
def get_anthropic_client(api_key: str) -> anthropic.Anthropic:
    """Maak (en cache) de Anthropic-client. Gecached per sleutel."""
    return anthropic.Anthropic(api_key=api_key)


def resolve_app_password() -> str:
    """Het ingestelde app-wachtwoord (secrets of omgeving). Leeg = geen beveiliging."""
    try:
        pw = st.secrets.get("APP_PASSWORD")
        if pw:
            return pw
    except Exception:
        pass
    return os.environ.get("APP_PASSWORD", "")


def password_gate() -> bool:
    """True als toegang is toegestaan. Geen wachtwoord ingesteld = open (lokaal testen)."""
    expected = resolve_app_password()
    if not expected:
        return True
    if st.session_state.get("auth_ok"):
        return True

    st.write("🔒 Deze app is met een wachtwoord beveiligd.")
    with st.form("login_form"):
        pw = st.text_input("Wachtwoord", type="password")
        submitted = st.form_submit_button("Inloggen")
    if submitted:
        if hmac.compare_digest(pw, expected):
            st.session_state["auth_ok"] = True
            st.rerun()
        else:
            st.error("Onjuist wachtwoord. Probeer opnieuw.")
    return False


@st.cache_resource(show_spinner=False)
def get_supabase_client():
    """Maak (en cache) de Supabase-client als er secrets/omgevingsvariabelen zijn, anders None."""
    url = key = None
    try:
        url = st.secrets.get("SUPABASE_URL")
        key = st.secrets.get("SUPABASE_KEY")
    except Exception:
        pass
    url = url or os.environ.get("SUPABASE_URL")
    key = key or os.environ.get("SUPABASE_KEY")
    if not (url and key):
        return None
    try:
        from supabase import create_client
        return create_client(url, key)
    except Exception:
        return None


def storage_label() -> str:
    return "Supabase" if get_supabase_client() else "lokaal bestand"


# --------------------------------------------------------------------------- #
# Opslag-laag (Supabase of lokaal JSON — zelfde record-vorm)
# --------------------------------------------------------------------------- #

def _read_local() -> list[dict]:
    if os.path.exists(LOCAL_DB_FILE):
        with open(LOCAL_DB_FILE, encoding="utf-8") as f:
            return json.load(f)
    return []


def _write_local(data: list[dict]) -> None:
    with open(LOCAL_DB_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def load_recipes() -> list[dict]:
    """Alle recepten ophalen, nieuwste eerst."""
    client = get_supabase_client()
    if client:
        res = client.table("recipes").select("*").order("created_at", desc=True).execute()
        return res.data or []
    return sorted(_read_local(), key=lambda r: r.get("created_at", ""), reverse=True)


def save_recipe(record: dict) -> None:
    """Eén recept opslaan."""
    client = get_supabase_client()
    if client:
        client.table("recipes").insert(record).execute()
        return
    data = _read_local()
    data.append({**record, "id": str(uuid.uuid4()), "created_at": datetime.now().isoformat()})
    _write_local(data)


def delete_recipe(recipe_id) -> None:
    """Eén recept verwijderen op id."""
    client = get_supabase_client()
    if client:
        client.table("recipes").delete().eq("id", recipe_id).execute()
        return
    _write_local([r for r in _read_local() if str(r.get("id")) != str(recipe_id)])


# --------------------------------------------------------------------------- #
# Invoer ophalen / voorbereiden
# --------------------------------------------------------------------------- #

def fetch_recipe_from_url(url: str) -> str:
    """Haal een receptpagina op en geef de leesbare tekst terug (zonder scripts/menu's)."""
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
        )
    }
    resp = requests.get(url, headers=headers, timeout=20)
    resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "html.parser")
    for tag in soup(["script", "style", "noscript", "header", "footer", "nav", "form", "svg"]):
        tag.decompose()

    text = soup.get_text(separator="\n")
    lines = [line.strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def prepare_image(uploaded_file) -> tuple[str, str]:
    """Verklein/hercomprimeer de foto en geef (media_type, base64-data) terug voor Claude."""
    raw = uploaded_file.getvalue()
    try:
        img = Image.open(io.BytesIO(raw)).convert("RGB")
        if max(img.size) > MAX_IMAGE_EDGE:
            ratio = MAX_IMAGE_EDGE / max(img.size)
            img = img.resize((round(img.width * ratio), round(img.height * ratio)))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=90)
        return "image/jpeg", base64.standard_b64encode(buf.getvalue()).decode("utf-8")
    except Exception:
        media_type = uploaded_file.type or "image/jpeg"
        return media_type, base64.standard_b64encode(raw).decode("utf-8")


# --------------------------------------------------------------------------- #
# Claude-aanroepen
# --------------------------------------------------------------------------- #

def demo_stream_conversion():
    """Generator die het nep-testresultaat stuk voor stuk teruggeeft (testmodus, geen API-aanroep)."""
    for line in DEMO_RESULT.splitlines(keepends=True):
        yield line


def stream_conversion(client: anthropic.Anthropic, model: str, user_content):
    """Generator die het omgezette recept stuk voor stuk teruggeeft (voor st.write_stream)."""
    with client.messages.stream(
        model=model,
        max_tokens=8000,
        system=CONVERSION_PROMPT,
        thinking={"type": "adaptive"},
        messages=[{"role": "user", "content": user_content}],
    ) as stream:
        for text in stream.text_stream:
            yield text


def extract_metadata(client: anthropic.Anthropic, model: str, formatted_recipe: str) -> dict:
    """Haal losse velden uit het omgezette recept via structured outputs."""
    resp = client.messages.create(
        model=model,
        max_tokens=2000,
        system=EXTRACT_PROMPT,
        messages=[{"role": "user", "content": formatted_recipe}],
        output_config={"format": {"type": "json_schema", "schema": RECIPE_SCHEMA}},
    )
    text = next(b.text for b in resp.content if b.type == "text")
    return json.loads(text)


# --------------------------------------------------------------------------- #
# Hulpweergave
# --------------------------------------------------------------------------- #

def inject_mobile_css() -> None:
    """Grotere letters, meer regelafstand en ruimte tussen stappen — fijn op de telefoon."""
    st.markdown(
        """
        <style>
        [data-testid="stMarkdownContainer"] p,
        [data-testid="stMarkdownContainer"] li { font-size: 1.08rem; line-height: 1.6; }
        [data-testid="stMarkdownContainer"] h1 { font-size: 1.7rem; line-height: 1.3; }
        [data-testid="stMarkdownContainer"] h2 { font-size: 1.3rem; margin-top: 1.1rem; }
        [data-testid="stMarkdownContainer"] ol li,
        [data-testid="stMarkdownContainer"] ul li { margin-bottom: 0.45rem; }
        </style>
        """,
        unsafe_allow_html=True,
    )


def show_copy_box(result: str, key: str) -> None:
    """Toon het resultaat als platte tekst (met kopieerknop) en als download."""
    with st.expander("📋 Platte tekst om te kopiëren naar Cookidoo"):
        st.code(result, language="markdown")
    st.download_button(
        "⬇️ Download als tekstbestand",
        data=result,
        file_name="cookidoo_recept.txt",
        mime="text/plain",
        key=f"dl_{key}",
    )


def run_and_show(client: anthropic.Anthropic, model: str, user_content, source: str, demo: bool = False) -> None:
    """Roep Claude aan (streamend), toon het resultaat en onthoud het voor latere reruns."""
    st.subheader("Resultaat")
    if demo:
        st.info("🧪 Testmodus: dit is een nep-resultaat, er is geen Claude-aanroep gedaan.")
        with st.spinner("Nep-conversie wordt getoond..."):
            result = st.write_stream(demo_stream_conversion())
        st.session_state["last_result"] = result
        st.session_state["last_source"] = source
        st.session_state.pop("pending_save", None)
        show_copy_box(result, key="current")
        return
    try:
        with st.spinner("Recept wordt omgezet door Claude..."):
            result = st.write_stream(stream_conversion(client, model, user_content))
    except anthropic.AuthenticationError:
        st.error("Ongeldige API-sleutel. Controleer je sleutel en probeer opnieuw.")
        return
    except anthropic.RateLimitError:
        st.error("Te veel aanvragen (rate limit). Wacht even en probeer opnieuw.")
        return
    except anthropic.APIError as exc:
        st.error(f"Er ging iets mis bij de Claude API: {exc}")
        return

    st.session_state["last_result"] = result
    st.session_state["last_source"] = source
    st.session_state.pop("pending_save", None)  # eventuele oude opslag-concept wissen
    show_copy_box(result, key="current")


# --------------------------------------------------------------------------- #
# Tab: nieuw recept (converter + opslaan)
# --------------------------------------------------------------------------- #

def render_save_section(client, model: str, demo: bool = False) -> None:
    """Sectie onder het resultaat om het recept op te slaan in de bibliotheek."""
    st.divider()
    st.markdown("### 💾 Opslaan in bibliotheek")

    if client is None and not demo:
        st.info("Voeg een API-sleutel toe (zijbalk) om receptgegevens op te halen en op te slaan.")
        return

    if "pending_save" not in st.session_state:
        if st.button("📋 Gegevens ophalen voor opslag"):
            if demo:
                st.session_state["pending_save"] = DEMO_METADATA
            else:
                try:
                    with st.spinner("Receptgegevens ophalen..."):
                        st.session_state["pending_save"] = extract_metadata(
                            client, model, st.session_state["last_result"]
                        )
                except Exception as exc:  # noqa: BLE001 — vriendelijke melding in de UI
                    st.error(f"Kon de gegevens niet ophalen: {exc}")
                    return
            st.rerun()
        return

    # Concept tonen, naam/categorie/modellen laten nakijken, dan opslaan.
    meta = st.session_state["pending_save"]
    name = st.text_input("Receptnaam", value=meta.get("recipe_name", ""), key="save_name")
    category = st.text_input("Categorie", value=meta.get("category", ""), key="save_cat")
    tm_models = st.multiselect(
        "Geschikte TM-modellen",
        ["TM7", "TM6", "TM5"],
        default=meta.get("tm_models") or ["TM7"],
        key="save_models",
    )

    c1, c2 = st.columns(2)
    if c1.button("✅ Bevestig opslaan", type="primary"):
        record = {
            "recipe_name": name.strip() or "Naamloos recept",
            "category": category.strip(),
            "tm_models": tm_models or ["TM7"],
            "prep_time": meta.get("prep_time", ""),
            "total_time": meta.get("total_time", ""),
            "servings": meta.get("servings", ""),
            "ingredients": meta.get("ingredients", []),
            "steps": meta.get("steps", []),
            "tips": meta.get("tips", []),
            "source": st.session_state.get("last_source", ""),
            "formatted_text": st.session_state.get("last_result", ""),
        }
        try:
            save_recipe(record)
        except Exception as exc:  # noqa: BLE001
            st.error(f"Opslaan mislukt: {exc}")
            return
        st.session_state.pop("pending_save", None)
        st.success(f"'{record['recipe_name']}' is opgeslagen in de bibliotheek!")
    if c2.button("Annuleren"):
        st.session_state.pop("pending_save", None)
        st.rerun()


def render_converter(client, model: str, demo: bool = False) -> None:
    input_type = st.radio("Invoertype", ["📝 Tekst", "🔗 URL", "📷 Foto"], horizontal=True)

    recipe_text, url, uploaded_file = "", "", None
    if input_type == "📝 Tekst":
        recipe_text = st.text_area(
            "Recept (geplakte tekst)",
            height=280,
            placeholder="Plak hier je recept: titel, ingrediënten en bereidingswijze...",
        )
    elif input_type == "🔗 URL":
        url = st.text_input("URL van het online recept", placeholder="https://...")
    else:
        uploaded_file = st.file_uploader(
            "Foto van het recept (kookboek, tijdschrift of handgeschreven kaart)",
            type=["jpg", "jpeg", "png", "gif", "webp"],
        )
        if uploaded_file is not None:
            st.image(uploaded_file, caption="Geüploade foto", use_container_width=True)

    convert_clicked = st.button("✨ Omzetten naar Cookidoo TM7", type="primary")

    if convert_clicked:
        if client is None and not demo:
            st.error("Geen API-sleutel beschikbaar. Vul er een in via de zijbalk, of zet de testmodus aan.")
        elif input_type == "📝 Tekst":
            if not recipe_text.strip():
                st.warning("Plak eerst een recept om om te zetten.")
            else:
                run_and_show(client, model, f"Convert this recipe:\n\n{recipe_text}", "ingetypt", demo=demo)
        elif input_type == "🔗 URL":
            if not url.strip():
                st.warning("Vul eerst een URL in.")
            else:
                _handle_url(client, model, url.strip(), demo=demo)
        else:  # foto
            if uploaded_file is None:
                st.warning("Upload eerst een foto.")
            else:
                media_type, image_data = prepare_image(uploaded_file)
                content = [
                    {"type": "image",
                     "source": {"type": "base64", "media_type": media_type, "data": image_data}},
                    {"type": "text", "text": "Convert the recipe shown in this image."},
                ]
                run_and_show(client, model, content, "foto-upload", demo=demo)
    elif st.session_state.get("last_result"):
        # Laatste resultaat opnieuw tonen na een rerun (bv. model gewisseld).
        st.subheader("Resultaat")
        st.markdown(st.session_state["last_result"])
        show_copy_box(st.session_state["last_result"], key="current")

    if st.session_state.get("last_result"):
        render_save_section(client, model, demo=demo)


def _handle_url(client, model: str, url: str, demo: bool = False) -> None:
    try:
        with st.spinner("Pagina ophalen..."):
            page_text = fetch_recipe_from_url(url)
    except requests.exceptions.RequestException as exc:
        st.error(f"Kon de pagina niet ophalen: {exc}")
        return

    if len(page_text) < 50:
        st.warning(
            "Er kwam nauwelijks tekst uit deze pagina. Misschien laadt de site het recept via "
            "JavaScript. Probeer de tekst te plakken via 'Tekst'."
        )
        return
    if len(page_text) > MAX_URL_TEXT_CHARS:
        st.info("De pagina was erg lang; alleen het begin is gebruikt.")
        page_text = page_text[:MAX_URL_TEXT_CHARS]

    with st.expander("🔎 Opgehaalde tekst (controleren)"):
        st.text(page_text)

    run_and_show(client, model, f"Convert this recipe from the page {url}:\n\n{page_text}", url, demo=demo)


# --------------------------------------------------------------------------- #
# Tab: bibliotheek
# --------------------------------------------------------------------------- #

def _matches(recipe: dict, query: str, category: str) -> bool:
    if category != "Alle categorieën" and recipe.get("category") != category:
        return False
    if not query:
        return True
    q = query.lower()
    haystack = " ".join([
        recipe.get("recipe_name", ""),
        recipe.get("category", ""),
        " ".join(i.get("name", "") for i in recipe.get("ingredients", []) if isinstance(i, dict)),
    ]).lower()
    return q in haystack


def render_recipe_detail(recipe: dict) -> None:
    created = (recipe.get("created_at") or "")[:10]
    st.caption(
        f"📂 {recipe.get('category', '—')} · "
        f"🍽️ {recipe.get('servings', '—')} · "
        f"⏱️ bereiding {recipe.get('prep_time', '—')}, totaal {recipe.get('total_time', '—')} · "
        f"🔧 {', '.join(recipe.get('tm_models', []) or ['—'])} · "
        f"bron: {recipe.get('source', '—')} · toegevoegd: {created or '—'}"
    )
    st.markdown(recipe.get("formatted_text", "_(geen opgemaakte tekst opgeslagen)_"))
    show_copy_box(recipe.get("formatted_text", ""), key=str(recipe.get("id", "lib")))
    if st.button("🗑️ Verwijderen", key=f"del_{recipe.get('id')}"):
        delete_recipe(recipe.get("id"))
        st.success("Recept verwijderd.")
        st.rerun()


def render_library() -> None:
    try:
        recipes = load_recipes()
    except Exception as exc:  # noqa: BLE001
        st.error(f"Kon de bibliotheek niet laden: {exc}")
        return

    if not recipes:
        st.info("Nog geen recepten opgeslagen. Zet er een om en sla het op via het tabblad 'Nieuw recept'.")
        return

    col_q, col_c = st.columns([2, 1])
    query = col_q.text_input("🔎 Zoeken", placeholder="naam, categorie of ingrediënt")
    categories = ["Alle categorieën"] + sorted({r.get("category", "") for r in recipes if r.get("category")})
    category = col_c.selectbox("Categorie", categories)

    filtered = [r for r in recipes if _matches(r, query, category)]
    st.caption(f"{len(filtered)} van {len(recipes)} recept(en)")

    if not filtered:
        st.info("Geen recepten gevonden voor deze zoekopdracht.")
        return

    chosen = st.selectbox(
        "Kies een recept",
        filtered,
        format_func=lambda r: f"{r.get('recipe_name', 'Naamloos')} — {r.get('category', '')}".strip(" —"),
    )
    if chosen:
        st.divider()
        render_recipe_detail(chosen)


# --------------------------------------------------------------------------- #
# App
# --------------------------------------------------------------------------- #

def main() -> None:
    st.set_page_config(page_title="Cookidoo Converter", page_icon="🍲", layout="centered")
    inject_mobile_css()
    st.title("🍲 Cookidoo Converter")

    if not password_gate():
        return

    api_key, key_source = resolve_api_key()

    with st.sidebar:
        st.header("⚙️ Instellingen")
        model = MODELS[st.selectbox("Model", list(MODELS.keys()), index=0)]

        st.divider()
        demo_mode = st.checkbox(
            "🧪 Testmodus (nep-resultaat, geen API-sleutel nodig)",
            help="Test de hele app-flow (tekst/URL/foto → resultaat → opslaan) zonder de "
                 "Anthropic API aan te roepen. Handig als je nog geen API-sleutel hebt.",
        )

        st.divider()
        if key_source == "handmatig":
            st.caption("Geen sleutel gevonden in secrets of omgeving — vul lokaal in:")
            st.text_input("Anthropic API-sleutel", type="password",
                          key="manual_api_key", placeholder="sk-ant-...")
            api_key, key_source = resolve_api_key()
        else:
            st.success(f"API-sleutel geladen uit: {key_source}")

        if demo_mode:
            st.warning("Testmodus actief — resultaten zijn nep-voorbeelden, er wordt geen Claude-API aangeroepen.")

        st.divider()
        st.caption(f"🗄️ Opslag: **{storage_label()}**")
        st.caption("**Fase 3** actief: tekst/URL/foto omzetten én opslaan + doorzoekbare bibliotheek.")

    client = get_anthropic_client(api_key) if api_key else None

    tab_new, tab_lib = st.tabs(["➕ Nieuw recept", "📚 Bibliotheek"])
    with tab_new:
        st.write(
            "Lever een recept aan via tekst, een URL of een foto. De app zet het om naar het "
            "**Cookidoo TM7-formaat** en je kunt het bewaren in je bibliotheek."
        )
        render_converter(client, model, demo=demo_mode)
    with tab_lib:
        render_library()


if __name__ == "__main__":
    main()
