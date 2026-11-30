import os
import re
import json
import uuid
from datetime import datetime, date
import ollama
from pypdf import PdfReader
from pptx import Presentation
import difflib
import unicodedata
from collections import Counter

# ... lister_arborescence_cours et charger_contenu_document inchangées ...

# ============================================================
# IMPORT DE FICHIERS
# ============================================================
CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")

def charger_config():
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def sauver_config(cfg):
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)

def lister_arborescence_cours(vault_path):
    notes = []
    if not os.path.exists(vault_path):
        return notes

    for root, dirs, files in os.walk(vault_path):
        if ".obsidian" in root or ".stversions" in root:
            continue

        for file in files:
            file_path = os.path.join(root, file)
            if file.endswith((".md", ".pdf", ".pptx")):
                rel_path = os.path.relpath(file_path, vault_path)
                dossier = os.path.dirname(rel_path)
                if not dossier:
                    dossier = "Racine"

                notes.append({
                    "titre": file,
                    "chemin": rel_path,
                    "dossier": dossier,
                    "file_path": file_path
                })
    return notes


def charger_contenu_document(file_path):
    content = ""
    try:
        if file_path.endswith(".md"):
            with open(file_path, "r", encoding="utf-8") as f:
                content = f.read()
        elif file_path.endswith(".pdf"):
            reader = PdfReader(file_path)
            for page in reader.pages:
                extracted = page.extract_text()
                if extracted:
                    content += extracted + "\n"
        elif file_path.endswith(".pptx"):
            prs = Presentation(file_path)
            for slide in prs.slides:
                for shape in slide.shapes:
                    if shape.has_text_frame:
                        for paragraph in shape.text_frame.paragraphs:
                            content += paragraph.text + "\n"
    except Exception as e:
        print(f"⚠️ Erreur lecture {file_path}: {e}")
    return content

def importer_fichier(vault_path, nom, contenu_bytes):
    dossier = os.path.join(vault_path, "Imports")
    os.makedirs(dossier, exist_ok=True)
    with open(os.path.join(dossier, os.path.basename(nom)), "wb") as f:
        f.write(contenu_bytes)


# ============================================================
# TÂCHES (format compatible avec le plugin Obsidian "Tasks")
#   - [ ] Rendre le TP 📅 2026-12-03
# ============================================================
FICHIER_TACHES = "taches.md"
RE_TACHE = re.compile(r"^- \[( |x)\] (.*?)(?: 📅 (\d{4}-\d{2}-\d{2}))?\s*$")


def lire_taches(vault_path):
    chemin = os.path.join(vault_path, FICHIER_TACHES)
    taches = []
    if not os.path.exists(chemin):
        return taches
    with open(chemin, "r", encoding="utf-8") as f:
        for ligne in f:
            m = RE_TACHE.match(ligne.rstrip("\n"))
            if m:
                taches.append({
                    "fait": m.group(1) == "x",
                    "description": m.group(2).strip(),
                    "date": m.group(3) or "",
                })
    return taches


def sauver_taches(vault_path, taches):
    taches = sorted(taches, key=lambda t: (t["date"] or "9999-99-99", t["description"]))
    lignes = ["# 📋 Mes Tâches et Calendrier\n\n"]
    for t in taches:
        case = "x" if t["fait"] else " "
        suffixe = f" 📅 {t['date']}" if t["date"] else ""
        lignes.append(f"- [{case}] {t['description']}{suffixe}\n")
    with open(os.path.join(vault_path, FICHIER_TACHES), "w", encoding="utf-8") as f:
        f.writelines(lignes)


def ajouter_tache(vault_path, description, date_tache):
    taches = lire_taches(vault_path)
    taches.append({"fait": False, "description": description.strip(),
                   "date": date_tache.isoformat() if date_tache else ""})
    sauver_taches(vault_path, taches)


def nettoyer_taches_passees(vault_path):
    """Supprime les tâches faites et celles dont la date est dépassée."""
    aujourdhui = date.today().isoformat()
    gardees = [t for t in lire_taches(vault_path)
               if not t["fait"] and (not t["date"] or t["date"] >= aujourdhui)]
    sauver_taches(vault_path, gardees)


# ============================================================
# CONVERSATIONS (un fichier JSON par conversation, dans le coffre)
# ============================================================
DOSSIER_CONV = "Assistant_conversations"


def _dossier_conv(vault_path):
    chemin = os.path.join(vault_path, DOSSIER_CONV)
    os.makedirs(chemin, exist_ok=True)
    return chemin


def creer_conversation(vault_path, titre="Nouvelle conversation"):
    conv = {"id": uuid.uuid4().hex[:10], "titre": titre, "memoire": True,
            "cree": datetime.now().isoformat(timespec="seconds"), "messages": []}
    sauver_conversation(vault_path, conv)
    return conv


def sauver_conversation(vault_path, conv):
    chemin = os.path.join(_dossier_conv(vault_path), f"{conv['id']}.json")
    with open(chemin, "w", encoding="utf-8") as f:
        json.dump(conv, f, ensure_ascii=False, indent=2)


def charger_conversation(vault_path, conv_id):
    chemin = os.path.join(_dossier_conv(vault_path), f"{conv_id}.json")
    with open(chemin, "r", encoding="utf-8") as f:
        return json.load(f)


def lister_conversations(vault_path):
    convs = []
    dossier = _dossier_conv(vault_path)
    for nom in os.listdir(dossier):
        if nom.endswith(".json"):
            try:
                with open(os.path.join(dossier, nom), "r", encoding="utf-8") as f:
                    c = json.load(f)
                convs.append({"id": c["id"], "titre": c["titre"], "cree": c["cree"]})
            except Exception:
                pass
    return sorted(convs, key=lambda c: c["cree"], reverse=True)


def supprimer_conversation(vault_path, conv_id):
    chemin = os.path.join(_dossier_conv(vault_path), f"{conv_id}.json")
    if os.path.exists(chemin):
        os.remove(chemin)


# ============================================================
# CHOIX DU MODÈLE OLLAMA
# ============================================================
def modeles_installes():
    try:
        rep = ollama.list()
        liste = getattr(rep, "models", None) or rep["models"]
        return sorted({getattr(m, "model", None) or m["model"] for m in liste})
    except Exception:
        return []


# (mots-clés déclencheurs, modèles préférés dans l'ordre)
PROFILS = [
    (["code", "python", "fonction", "bug", "erreur", "algorithme", "script", "sql", "java", "c++"],
     ["qwen2.5-coder", "deepseek-coder", "codellama"]),
    (["démontre", "prouve", "calcule", "probabilité", "intégrale", "équation",
      "théorème", "exercice", "résous", "variance", "espérance"],
     ["qwen3", "deepseek-r1", "phi4", "qwen2.5"]),
]
MODELES_DOCS_LONGS = ["llama3.1", "qwen2.5", "mistral-nemo"]
MODELES_DEFAUT = ["mistral", "llama3.2", "llama3.1"]


def _premier_installe(candidats, installes):
    for c in candidats:
        for m in installes:
            if m.startswith(c):
                return m
    return None


def choisir_modele(question, installes, nb_documents=0):
    if not installes:
        return None
    q = question.lower()
    for mots, candidats in PROFILS:
        if any(mot in q for mot in mots):
            choisi = _premier_installe(candidats, installes)
            if choisi:
                return choisi
    if nb_documents >= 4:
        choisi = _premier_installe(MODELES_DOCS_LONGS, installes)
        if choisi:
            return choisi
    return _premier_installe(MODELES_DEFAUT, installes) or installes[0]


# ============================================================
# QUESTION / RÉPONSE (en streaming)
# ============================================================
def repondre(question, notes, historique, modele, memoire=True, num_ctx=8192):
    # ~4 caractères par token ; on réserve environ la moitié du contexte aux documents
    budget = int(num_ctx * 4 * 0.5)
    par_doc = budget // max(len(notes), 1)

    contexte = ""
    for note in notes:
        texte = charger_contenu_document(note["file_path"])[:par_doc]
        contexte += f"--- Document : {note['titre']} ({note['chemin']}) ---\n{texte}\n\n"

    consigne = "Tu es un assistant pour étudiant. Réponds en français."
    if contexte:
        consigne = ("Tu es un assistant pour étudiant. Réponds en français, en Markdown bien structuré : "
                    "titres `##`, listes à puces, termes importants en **gras**, formules en LaTeX "
                    "entre $...$ (ou $$...$$ pour une formule seule sur sa ligne). "
                    "Tu ne peux ni créer de fichiers ni exécuter de commandes : "
                    "ne propose jamais de commande shell.")

    messages = [{"role": "system", "content": consigne}]
    if memoire:
        messages += [{"role": m["role"], "content": m["content"]} for m in historique[-20:]]
    messages.append({"role": "user", "content": question})

    for morceau in ollama.chat(model=modele, messages=messages, stream=True,
                               options={"num_ctx": num_ctx}):
        yield morceau["message"]["content"]

def _norm(s):
    """Minuscules sans accents, pour comparer des noms de dossiers."""
    s = unicodedata.normalize("NFD", s.casefold())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def resoudre_dossier(vault_path, chemin_demande=None):
    """Transforme 'cours/p2/réseaux' en <coffre>/p2/réseaux, sans jamais sortir du coffre."""
    propre = (chemin_demande or "").replace("\\", "/").strip().strip("/")
    parties = [re.sub(r'[<>:"|?*]', "", p) for p in propre.split("/") if p not in ("", ".", "..")]
    parties = [p for p in parties if p]

    # le chemin peut commencer par le nom du coffre lui-même (ex. « cours/p2/réseaux »)
    nom_coffre = os.path.basename(os.path.normpath(vault_path))
    if parties and _norm(parties[0]) == _norm(nom_coffre):
        parties = parties[1:]

    if not parties:
        return os.path.join(vault_path, "Fiches_IA")

    courant = vault_path
    for p in parties:
        existant = None
        if os.path.isdir(courant):
            for nom in os.listdir(courant):
                if os.path.isdir(os.path.join(courant, nom)) and _norm(nom) == _norm(p):
                    existant = nom
                    break
        courant = os.path.join(courant, existant or p)
    return courant


ADJECTIFS_DOSSIER = ("selection", "actuel", "courant", "choisi", "coche", "active")


def detecter_demande_fichier(question):
    """Renvoie le dossier demandé ('' si aucun), ou None si ce n'est pas une demande de fichier."""
    if not _mot_proche(question, ["fichier", "fichiers", "note", "document"]):
        return None
    if not _mot_proche(question, ["fais", "fait", "crée", "cree", "creer", "créer", "génère",
                                  "genere", "enregistre", "sauvegarde", "écris", "ecris", "mets"]):
        return None

    # 1) un chemin avec / ou \ : « cours/p2/réseaux », « ../p2/proba »
    m = re.search(r"[\"']?([^\s\"']*[/\\][^\s\"']*)", question)
    if m:
        return m.group(1).rstrip(".,;:!?")

    # 2) « dans le dossier xxx » (sauf « dossier sélectionné », « dossier actuel », etc.)
    m = re.search(r"dossier\s+[\"']?([^\s\"']+)", question, re.IGNORECASE)
    if m:
        mot = m.group(1).rstrip(".,;:!?")
        if not _norm(mot).startswith(ADJECTIFS_DOSSIER):
            return mot
    return ""


def dossier_par_defaut(notes_actives):
    """Dossier des documents cochés (le plus fréquent s'il y en a plusieurs), sinon None."""
    dossiers_choisis = [n["dossier"] for n in notes_actives if n["dossier"] != "Racine"]
    return Counter(dossiers_choisis).most_common(1)[0][0] if dossiers_choisis else None


def titre_court(question, max_mots=8):
    texte = re.sub(r"\s+", " ", question).strip().rstrip("?!. ")
    titre = " ".join(texte.split(" ")[:max_mots])
    return titre[:1].upper() + titre[1:]


def normaliser_latex(texte):
    """Convertit \\( ... \\) et \\[ ... \\] en $ ... $ et $$ ... $$ (lus par Obsidian et Streamlit)."""
    texte = re.sub(r"\\\[(.+?)\\\]", r"$$\1$$", texte, flags=re.DOTALL)
    texte = re.sub(r"\\\((.+?)\\\)", r"$\1$", texte, flags=re.DOTALL)
    return texte


def enregistrer_note(vault_path, question, contenu, dossier=None, modele=None):
    dest = resoudre_dossier(vault_path, dossier)
    os.makedirs(dest, exist_ok=True)

    # Nom de fichier court, sans écraser une note existante
    nom = re.sub(r'[\\/:*?"<>|\n]', "", titre_court(question)).strip() or "Note"
    chemin = os.path.join(dest, f"{nom}.md")
    n = 2
    while os.path.exists(chemin):
        chemin = os.path.join(dest, f"{nom} ({n}).md")
        n += 1

    # Tags : fiche-ia + la matière (premier dossier du chemin)
    tags = ["fiche-ia"]
    matiere = os.path.relpath(dest, vault_path).split(os.sep)[0]
    if matiere not in (".", "Fiches_IA"):
        tags.append(re.sub(r"\s+", "_", matiere))

    entete = ["---", f"date: {date.today().isoformat()}"]
    if modele:
        entete.append(f"modele: {modele}")
    entete += [f"tags: [{', '.join(tags)}]", "---"]

    citation = "\n".join("> " + ligne for ligne in question.strip().splitlines())
    corps = ("\n".join(entete)
             + f"\n\n> [!question] Question\n{citation}\n\n"
             + normaliser_latex(contenu.strip()) + "\n")

    with open(chemin, "w", encoding="utf-8") as f:
        f.write(corps)
    return chemin

def _mot_proche(texte, mots, seuil=0.75):
    """Vrai si un mot du texte ressemble à l'un des mots (tolère les fautes de frappe)."""
    return any(difflib.get_close_matches(w, mots, n=1, cutoff=seuil)
               for w in re.findall(r"\w+", texte.lower()))