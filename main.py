import os
import time
from datetime import date
import streamlit as st
from streamlit_calendar import calendar
import re

from fonctions import (
    charger_config, sauver_config,
    lister_arborescence_cours, importer_fichier,
    lire_taches, sauver_taches, ajouter_tache, nettoyer_taches_passees,
    creer_conversation, charger_conversation, sauver_conversation,
    lister_conversations, supprimer_conversation,
    modeles_installes, choisir_modele, repondre,
    enregistrer_note, detecter_demande_fichier,
    dossier_par_defaut,
)

st.set_page_config(page_title="Assistant Obsidian Local", page_icon="📚", layout="wide")

# Chemin du coffre : lu dans config.json (modifiable depuis la barre latérale)
VAULT = charger_config().get("vault_path", r"C:\cours")


# La liste se rafraîchit toute seule toutes les 5 secondes
@st.cache_data(ttl=5, show_spinner=False)
def charger_arborescence(vault_path):
    return lister_arborescence_cours(vault_path)


# ------------------------------------------------------------------ SIDEBAR
with st.sidebar:
    # ---- Chemin du coffre
    with st.expander("⚙️ Coffre Obsidian", expanded=not os.path.isdir(VAULT)):
        saisie = st.text_input("Chemin du coffre", value=VAULT)
        if st.button("Enregistrer le chemin"):
            nouveau = saisie.strip().strip('"')
            if os.path.isdir(nouveau):
                sauver_config({"vault_path": nouveau})
                charger_arborescence.clear()
                st.session_state.pop("conv_id", None)
                st.rerun()
            else:
                st.error("Ce dossier n'existe pas.")
        if os.path.isdir(os.path.join(VAULT, ".obsidian")):
            st.success("Coffre Obsidian valide ✅")
        else:
            st.warning("Pas de dossier `.obsidian` ici : ce n'est pas un coffre Obsidian.")

    if not os.path.isdir(VAULT):
        st.stop()

    # ---- Conversations
    st.header("💬 Conversations")
    if "conv_id" not in st.session_state:
        existantes = lister_conversations(VAULT)
        st.session_state.conv_id = existantes[0]["id"] if existantes else creer_conversation(VAULT)["id"]

    if st.button("➕ Nouvelle conversation", use_container_width=True):
        st.session_state.conv_id = creer_conversation(VAULT)["id"]
        st.rerun()

    convs = lister_conversations(VAULT)
    titres = {c["id"]: c["titre"] for c in convs}
    ids = list(titres.keys())
    choix = st.radio("Historique", ids, index=ids.index(st.session_state.conv_id),
                     format_func=lambda i: titres[i], label_visibility="collapsed")
    if choix != st.session_state.conv_id:
        st.session_state.conv_id = choix
        st.rerun()

    conv = charger_conversation(VAULT, st.session_state.conv_id)
    memoire = st.toggle("🧠 Garder la mémoire de cette conversation", value=conv["memoire"])
    if memoire != conv["memoire"]:
        conv["memoire"] = memoire
        sauver_conversation(VAULT, conv)

    if st.button("🗑️ Supprimer cette conversation", use_container_width=True):
        supprimer_conversation(VAULT, conv["id"])
        del st.session_state.conv_id
        st.rerun()

    # ---- Modèle
    st.markdown("---")
    st.header("🤖 Modèle")
    installes = modeles_installes()
    if not installes:
        st.error("Aucun modèle Ollama détecté. Lancez Ollama et faites un `ollama pull mistral`.")
    choix_modele = st.selectbox("Modèle à utiliser", ["Auto (selon la question)"] + installes)

    # ---- Documents
    st.markdown("---")
    st.header("📂 Documents de cours")
    tous_les_documents = charger_arborescence(VAULT)
    st.caption(f"{len(tous_les_documents)} documents détectés")

    envoyes = st.file_uploader("Importer des cours", type=["md", "pdf", "pptx"],
                               accept_multiple_files=True)
    if envoyes and st.button("📥 Importer dans le coffre"):
        for f in envoyes:
            importer_fichier(VAULT, f.name, f.getvalue())
        charger_arborescence.clear()
        st.rerun()

    dossiers = {}
    for doc in tous_les_documents:
        dossiers.setdefault(doc["dossier"], []).append(doc)

    def toggle_dossier(nom):
        etat = st.session_state.get(f"all_{nom}", False)
        for d in dossiers[nom]:
            st.session_state[f"file_{d['chemin']}"] = etat

    selection = set()
    for nom in sorted(dossiers):
        with st.expander(f"📁 {nom} ({len(dossiers[nom])})"):
            st.checkbox("Tout sélectionner", key=f"all_{nom}",
                        on_change=toggle_dossier, args=(nom,))
            for d in dossiers[nom]:
                if st.checkbox(d["titre"], key=f"file_{d['chemin']}"):
                    selection.add(d["chemin"])

    notes_actives = [d for d in tous_les_documents if d["chemin"] in selection]
    st.info(f"🎯 {len(notes_actives)} document(s) actif(s)")

# ------------------------------------------------------------------ PAGE
TYPES_TACHE = ["devoir", "examen", "révision", "rendu", "autre", "tp", "oral", "exo", "intro",
               "definition", "dissert", "ce", "de"]

def mot(texte):
    st.markdown(f"<div style='padding-top:0.55rem'>{texte}</div>", unsafe_allow_html=True)

def separer_matieres(description):
    """Sépare le texte d'une tâche de ses étiquettes #matière."""
    matieres = [m.replace("_", " ") for m in re.findall(r"#([^\W\d][^\s#]*)", description)]
    texte = re.sub(r"\s*#[^\W\d][^\s#]*", "", description).strip()
    return texte, matieres


def titre_evenement(description):
    texte, matieres = separer_matieres(description)
    prefixe = f"[{', '.join(matieres)}] " if matieres else ""
    return prefixe + (texte or "(sans titre)")

def formulaire_tache(cle):
    matieres = sorted({d.split(os.sep)[0] for d in dossiers if d != "Racine"})
    with st.form(cle, clear_on_submit=True):
        c = st.columns([0.35, 1.3, 0.8, 1.1, 0.4, 2.4])
        with c[0]:
            mot("Le")
        jour = c[1].date_input("date", value=None, format="DD/MM/YYYY",
                               key=f"{cle}_date", label_visibility="collapsed")
        with c[2]:
            mot("j'ai un")
        type_ = c[3].selectbox("type", TYPES_TACHE, index=None, accept_new_options=True,
                               placeholder="type", key=f"{cle}_type",
                               label_visibility="collapsed")
        with c[4]:
            mot("en")
        matiere = c[5].selectbox("matière", matieres, index=None, accept_new_options=True,
                                 placeholder="matière", key=f"{cle}_matiere",
                                 label_visibility="collapsed")
        detail = st.text_input("Détail", key=f"{cle}_detail",
                               placeholder="ex : chapitre 3, exercices 1 à 5")

        if st.form_submit_button("➕ Ajouter"):
            texte = type_ or ""
            if detail.strip():
                texte += (" : " if texte else "") + detail.strip()
            texte = " ".join(texte.split())  # évite les retours à la ligne
            if matiere:
                texte = f"{texte} #{matiere.strip().replace(' ', '_')}".strip()
            if texte:
                ajouter_tache(VAULT, texte, jour)  # jour peut être vide
                st.rerun()
            else:
                st.warning("Écrivez au moins quelque chose.")

st.title("🎓 Mon Assistant Cours & Obsidian")
tab_chat, tab_taches, tab_cal = st.tabs(["💬 Chat", "📋 Tâches", "📅 Calendrier"])

# ---------------------------------------------------------------- CHAT
with tab_chat:
    st.caption(f"Conversation : **{conv['titre']}** · mémoire "
               f"{'activée' if conv['memoire'] else 'désactivée'}")

    for idx, m in enumerate(conv["messages"]):
        with st.chat_message(m["role"]):
            st.markdown(m["content"])
            if m.get("modele"):
                st.caption(f"🤖 {m['modele']} · {m.get('duree', '?')} s")
            if (m["role"] == "assistant" and not m.get("systeme")
                    and not m["content"].startswith("❌")):
                if st.button("💾 Enregistrer dans le coffre", key=f"save_{conv['id']}_{idx}"):
                    titre = conv["messages"][idx - 1]["content"] if idx > 0 else "note"
                    chemin = enregistrer_note(VAULT, titre, m["content"],
                                              dossier_par_defaut(notes_actives), m.get("modele"))
                    charger_arborescence.clear()
                    st.toast(f"Note enregistrée : {os.path.relpath(chemin, VAULT)} ✅")

    if question := st.chat_input("Posez une question sur vos cours..."):
        dossier_demande = detecter_demande_fichier(question)

        if dossier_demande is not None:
            # --- Demande de création de fichier : Python s'en charge, pas l'IA
            msgs = conv["messages"]
            derniere = next((i for i in range(len(msgs) - 1, -1, -1)
                             if msgs[i]["role"] == "assistant"
                             and not msgs[i].get("systeme")
                             and not msgs[i]["content"].startswith("❌")), None)
            if derniere is None:
                reponse = "Je n'ai encore aucune réponse à enregistrer : posez d'abord une question."
            else:
                titre = msgs[derniere - 1]["content"] if derniere > 0 else "note"
                dossier_cible = dossier_demande or dossier_par_defaut(notes_actives)
                chemin = enregistrer_note(VAULT, titre, msgs[derniere]["content"],
                                          dossier_cible, msgs[derniere].get("modele"))
                origine = ("indiqué dans votre demande" if dossier_demande
                           else "des documents cochés" if dossier_cible
                           else "par défaut")
                reponse = f"✅ Fichier créé : `{os.path.relpath(chemin, VAULT)}` (dossier {origine})"
                charger_arborescence.clear()
            conv["messages"] += [
                {"role": "user", "content": question, "systeme": True},
                {"role": "assistant", "content": reponse, "systeme": True},
            ]
            sauver_conversation(VAULT, conv)
            st.rerun()

        elif not installes:
            st.error("Ollama ne répond pas ou aucun modèle n'est installé.")

        else:
            modele = (choisir_modele(question, installes, len(notes_actives))
                      if choix_modele.startswith("Auto") else choix_modele)

            with st.chat_message("user"):
                st.markdown(question)
            with st.chat_message("assistant"):
                debut = time.time()
                try:
                    reponse = st.write_stream(
                        repondre(question, notes_actives, conv["messages"], modele, conv["memoire"]))
                except Exception as e:
                    reponse = f"❌ Erreur Ollama : {e}"
                    st.error(reponse)
                duree = round(time.time() - debut, 1)

            premier_message = len(conv["messages"]) == 0
            conv["messages"] += [
                {"role": "user", "content": question},
                {"role": "assistant", "content": reponse, "modele": modele, "duree": duree},
            ]
            if premier_message:
                conv["titre"] = question[:40]
            sauver_conversation(VAULT, conv)
            st.rerun()

# -------------------------------------------------------------- TÂCHES
with tab_taches:
    formulaire_tache("form_tache")

    taches = lire_taches(VAULT)
    if not taches:
        st.info("Aucune tâche pour le moment.")

    modifie = False
    for i, t in enumerate(list(taches)):
        c1, c2, c3 = st.columns([0.06, 0.8, 0.14])
        fait = c1.checkbox("fait", value=t["fait"], key=f"tache_{i}_{t['description']}",
                           label_visibility="collapsed")
        texte_t, mats = separer_matieres(t["description"])
        texte_t = texte_t or "(sans titre)"
        etiquette = " ".join(f"📚 **{m}**" for m in mats)
        texte = f"~~{texte_t}~~" if fait else texte_t
        c2.markdown(f"{texte}  \n`{t['date'] or 'sans date'}` {etiquette}")
        if c3.button("🗑️", key=f"del_{i}_{t['description']}"):
            taches.pop(i)
            sauver_taches(VAULT, taches)
            st.rerun()
        if fait != t["fait"]:
            taches[i]["fait"] = fait
            modifie = True
    if modifie:
        sauver_taches(VAULT, taches)
        st.rerun()

    if st.button("🧹 Supprimer les tâches faites ou dépassées"):
        nettoyer_taches_passees(VAULT)
        st.rerun()

# ---------------------------------------------------------- CALENDRIER
# ---------------------------------------------------------- CALENDRIER
with tab_cal:
    formulaire_tache("form_tache_cal")

    evenements = [
        {"title": titre_evenement(t["description"]), "start": t["date"], "allDay": True,
         "start": t["date"], "allDay": True,
         "color": "#888888" if t["fait"] else "#3b82f6"}
        for t in lire_taches(VAULT) if t["date"]
    ]
    calendar(events=evenements,
             options={"initialView": "dayGridMonth", "locale": "fr", "firstDay": 1,
                      "headerToolbar": {"left": "prev,next today",
                                        "center": "title",
                                        "right": "dayGridMonth,listWeek"}},
             key="calendrier")