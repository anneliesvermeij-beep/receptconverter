# 🍲 Cookidoo Converter

Zet gewone recepten om naar het **Cookidoo TM7-formaat** voor de Thermomix TM7, met Claude (Anthropic API) en een Streamlit-interface.

## Gefaseerde aanpak

- **Fase 1 (klaar):** geplakte tekst → Claude → opgemaakt Cookidoo-resultaat.
- **Fase 2 (klaar):** invoer via URL (pagina ophalen) en via geüploade foto (Claude leest de tekst uit de afbeelding).
- **Fase 3 (klaar):** opslaan in Supabase + doorzoekbare bibliotheek (met lokale fallback).
- **Fase 4 (optioneel):** browser-automatisering (Playwright) naar Cookidoo "My Recipes".

## Lokaal draaien

1. Installeer de dependencies:
   ```powershell
   pip install -r requirements.txt
   ```

2. Zet je Anthropic API-sleutel. Eén van deze drie:
   - **Secrets-bestand:** kopieer `.streamlit/secrets.toml.example` naar `.streamlit/secrets.toml` en vul je sleutel in.
   - **Omgevingsvariabele:** `setx ANTHROPIC_API_KEY "sk-ant-..."` (nieuwe terminal openen daarna).
   - **Handmatig:** start de app en plak de sleutel in de zijbalk (handig om snel te testen).

3. Start de app:
   ```powershell
   streamlit run app.py
   ```

## Online publiceren (gratis, vanuit deze repo)

> Let op: **GitHub Pages werkt niet** voor deze app — Pages serveert alleen statische bestanden, terwijl Streamlit een Python-server nodig heeft. Gebruik **Streamlit Community Cloud**; die deployt rechtstreeks vanuit je GitHub-repo en geeft je een openbare URL (ook op je telefoon).

1. **Repo op GitHub zetten** (eenmalig): maak een nieuwe (lege) repo op github.com en koppel hem:
   ```powershell
   git remote add origin https://github.com/<jouw-gebruikersnaam>/cookidoo-converter.git
   git push -u origin main
   ```
   Bij de eerste push opent een venster om in te loggen bij GitHub.
2. Ga naar **https://share.streamlit.io** en log in met GitHub.
3. **Create app** → kies je repo, branch `main`, hoofbestand `app.py`.
4. Onder **Advanced settings → Secrets** plak je je sleutels (dit is de online versie van `.streamlit/secrets.toml`):
   ```toml
   ANTHROPIC_API_KEY = "sk-ant-..."
   APP_PASSWORD = "kies-een-wachtwoord"   # schermt de app af; weglaten = open
   # optioneel:
   # SUPABASE_URL = "https://xxxx.supabase.co"
   # SUPABASE_KEY = "..."
   ```
5. Zet de **Python-versie op 3.13** (Streamlit Cloud ondersteunt 3.14 nog niet) en klik **Deploy**. Je krijgt een URL als `https://<naam>.streamlit.app`.

## Hoe het werkt

- Kies bovenaan het **invoertype**: tekst, URL of foto.
  - **Tekst:** je geplakte recept gaat rechtstreeks naar Claude.
  - **URL:** de app haalt de pagina op (`requests` + `BeautifulSoup`), strooit de rommel eruit en stuurt de leesbare tekst naar Claude. Je kunt de opgehaalde tekst eerst controleren in een uitklapblok.
  - **Foto:** de afbeelding wordt verkleind en als beeld naar Claude gestuurd; Claude leest de tekst eruit (kookboek, tijdschrift of handgeschreven kaart).
- De app stuurt elke keer dezelfde conversie-prompt (in `app.py`, constante `CONVERSION_PROMPT`) als system-prompt naar Claude, samen met jouw recept.
- Het resultaat verschijnt opgemaakt (met de TM7-instellingen in **vet**), plus een blok platte tekst om te kopiëren en een downloadknop.
- Standaardmodel is **Claude Opus 4.8** (beste kwaliteit). In de zijbalk kun je wisselen naar **Sonnet 4.6** voor lagere kosten.

## Bibliotheek & opslag (Fase 3)

- Twee tabbladen: **➕ Nieuw recept** (omzetten + opslaan) en **📚 Bibliotheek** (zoeken + bekijken + verwijderen).
- Na het omzetten verschijnt **"💾 Opslaan in bibliotheek"**. Claude haalt dan via *structured outputs* de losse velden eruit (receptnaam, categorie, TM-modellen, bereidings-/totale tijd, porties, ingrediënten, stappen, tips). Je kunt naam/categorie/TM-modellen nog nakijken vóór je bevestigt.
- Per recept worden ook de **bron** ("ingetypt" / URL / "foto-upload"), de **datum toegevoegd** en de volledige **opgemaakte tekst** bewaard, zodat je in de bibliotheek het complete Cookidoo-recept ziet en kunt kopiëren.
- **Opslagkeuze (Lead Finder-patroon):** zijn `SUPABASE_URL` en `SUPABASE_KEY` aanwezig (in `st.secrets` of als omgevingsvariabele), dan slaat de app op in Supabase; anders lokaal in `recipes_local.json`. De zijbalk toont welke modus actief is.

### Supabase instellen (optioneel)

1. Maak de tabel aan met [`supabase_schema.sql`](supabase_schema.sql) in de Supabase SQL Editor.
2. Zet `SUPABASE_URL` en `SUPABASE_KEY` in `.streamlit/secrets.toml` (zie het `.example`-bestand).

Zonder Supabase werkt alles gewoon lokaal — handig om te testen.

## Structuur (Lead Finder-patroon)

De sleutel- en opslagkeuze volgen hetzelfde patroon: `st.secrets` indien aanwezig, anders een lokale fallback. Beide clients (Anthropic + Supabase) zitten achter `@st.cache_resource`.
