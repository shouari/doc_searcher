import streamlit as st
from whoosh.index import create_in, open_dir, exists_in
from whoosh.fields import Schema, TEXT, ID, DATETIME, NUMERIC
from whoosh.qparser import MultifieldParser, FuzzyTermPlugin
from whoosh.highlight import HtmlFormatter, ContextFragmenter
from datetime import datetime
import os
from pathlib import Path

# Configuration
INDEX_DIR = "./whoosh_index"
DOCS_FOLDER = "./documents"

# Schéma Whoosh
schema = Schema(
    filename=TEXT(stored=True),
    filepath=ID(stored=True, unique=True),
    content=TEXT(stored=True),
    file_type=ID(stored=True),
    indexed_at=DATETIME(stored=True),
    file_size=NUMERIC(stored=True)
)

# Extraction de texte
def extract_text(filepath):
    ext = Path(filepath).suffix.lower()
    
    try:
        if ext == '.txt':
            with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
                return f.read()
        
        elif ext == '.pdf':
            try:
                import PyPDF2
                with open(filepath, 'rb') as f:
                    reader = PyPDF2.PdfReader(f)
                    text = ""
                    for page in reader.pages:
                        text += page.extract_text() + "\n"
                    return text
            except ImportError:
                return "[PDF] PyPDF2 non installé"
        
        elif ext in ['.docx', '.doc']:
            try:
                import docx
                doc = docx.Document(filepath)
                return "\n".join([para.text for para in doc.paragraphs])
            except ImportError:
                return "[DOCX] python-docx non installé"
        
        elif ext in ['.pptx', '.ppt']:
            try:
                from pptx import Presentation
                prs = Presentation(filepath)
                text = ""
                for slide in prs.slides:
                    for shape in slide.shapes:
                        if hasattr(shape, "text"):
                            text += shape.text + "\n"
                return text
            except ImportError:
                return "[PPTX] python-pptx non installé"
        
        else:
            return f"[Format {ext} non supporté]"
    
    except Exception as e:
        return f"[Erreur: {str(e)}]"

# Initialiser l'index Whoosh
@st.cache_resource
def get_index():
    os.makedirs(INDEX_DIR, exist_ok=True)
    
    if exists_in(INDEX_DIR):
        return open_dir(INDEX_DIR)
    else:
        return create_in(INDEX_DIR, schema)

# Indexer un document
def index_document(ix, filepath):
    writer = ix.writer()
    
    filename = os.path.basename(filepath)
    content = extract_text(filepath)
    file_size = os.path.getsize(filepath)
    
    writer.update_document(
        filename=filename,
        filepath=filepath,
        content=content,
        file_type=Path(filepath).suffix.lower(),
        indexed_at=datetime.now(),
        file_size=file_size
    )
    
    writer.commit()
    return True

# Recherche avec fuzzy
def search_documents(ix, query_text, limit=10):
    with ix.searcher() as searcher:
        parser = MultifieldParser(["filename", "content"], schema=ix.schema)
        parser.add_plugin(FuzzyTermPlugin())
        
        query_fuzzy = " ".join([f"{term}~" for term in query_text.split()])
        
        try:
            query = parser.parse(query_fuzzy)
        except:
            query = parser.parse(query_text)
        
        formatter = HtmlFormatter(tagname="mark")
        fragmenter = ContextFragmenter(maxchars=600, surround=100)
        
        results = searcher.search(query, limit=limit)
        results.formatter = formatter
        results.fragmenter = fragmenter
        
        hits = []
        seen_files = set()  # Pour éviter les doublons
        
        for hit in results:
            # Skip si déjà vu
            if hit["filepath"] in seen_files:
                continue
            seen_files.add(hit["filepath"])
            highlights = []
            
            try:
                highlight_text = hit.highlights("content", top=1)
                if highlight_text:
                    fragments = [f.strip() for f in highlight_text.split("...") if f.strip()]
                    highlights = fragments
            except Exception:
                pass
            
            if not highlights and hit["content"]:
                # Extraire environ 200 mots
                words = hit["content"].split()[:200]
                highlights = [" ".join(words) + "..."]
            
            hits.append({
                "filename": hit["filename"],
                "filepath": hit["filepath"],
                "content": hit["content"],
                "file_type": hit["file_type"],
                "score": hit.score,
                "highlights": highlights
            })
        
        return hits, len(hits)

# Interface Streamlit
def main():
    st.set_page_config(page_title="🔍 Recherche Documentaire", layout="wide")
    
    # CSS simple
    st.markdown("""
    <style>
    /* Surlignage jaune */
    mark {
        background-color: #ffeb3b !important;
        color: #000 !important;
        padding: 3px 5px;
        font-weight: 600;
        border-radius: 2px;
    }
    
    /* Titre document */
    .doc-title {
        font-size: 20px;
        font-weight: 600;
        color: #ffffff;
        margin-bottom: 8px;
    }
    
    /* Chemin */
    .doc-path {
        font-size: 14px;
        color: #b0b0b0;
        margin-bottom: 12px;
        font-family: monospace;
    }
    
    /* Extrait */
    .doc-excerpt {
        font-size: 15px;
        line-height: 1.6;
        color: #e0e0e0;
        padding: 12px;
        background-color: #2b2b2b;
        border-radius: 4px;
        border-left: 3px solid #ffeb3b;
    }
    
    /* Séparateur */
    .doc-separator {
        border-top: 1px solid #404040;
        margin: 24px 0;
    }
    </style>
    """, unsafe_allow_html=True)
    
    # Titre
    st.title("🔍 Recherche Documentaire")
    st.markdown("---")
    
    # Initialiser l'index
    ix = get_index()
    
    # Sidebar
    with st.sidebar:
        st.header("📁 Gestion")
        
        os.makedirs(DOCS_FOLDER, exist_ok=True)
        
        # Stats
        with ix.searcher() as searcher:
            doc_count = searcher.doc_count_all()
        
        st.metric("Documents indexés", doc_count)
        st.markdown("---")
        
        # Upload
        uploaded_files = st.file_uploader(
            "Uploader des fichiers",
            accept_multiple_files=True,
            type=['txt', 'pdf', 'docx', 'pptx', 'doc', 'ppt']
        )
        
        if uploaded_files:
            if st.button("📤 Indexer", use_container_width=True):
                progress_bar = st.progress(0)
                success_count = 0
                
                for idx, uploaded_file in enumerate(uploaded_files):
                    filepath = os.path.join(DOCS_FOLDER, uploaded_file.name)
                    with open(filepath, "wb") as f:
                        f.write(uploaded_file.getbuffer())
                    
                    try:
                        index_document(ix, filepath)
                        success_count += 1
                    except Exception as e:
                        st.error(f"❌ {uploaded_file.name}")
                    
                    progress_bar.progress((idx + 1) / len(uploaded_files))
                
                st.success(f"✅ {success_count} fichier(s) indexé(s)")
                st.rerun()
        
        st.markdown("---")
        
        # Réindexation
        if st.button("🔄 Réindexer tout", use_container_width=True):
            files = list(Path(DOCS_FOLDER).rglob("*"))
            files = [f for f in files if f.is_file()]
            
            if files:
                progress_bar = st.progress(0)
                success_count = 0
                
                for idx, filepath in enumerate(files):
                    try:
                        index_document(ix, str(filepath))
                        success_count += 1
                    except Exception:
                        pass
                    
                    progress_bar.progress((idx + 1) / len(files))
                
                st.success(f"✅ {success_count} indexé(s)")
                st.rerun()
        
        # Nettoyer l'index
        if st.button("🗑️ Réinitialiser l'index", use_container_width=True):
            import shutil
            try:
                shutil.rmtree(INDEX_DIR)
                st.success("✅ Index supprimé")
                st.rerun()
            except Exception as e:
                st.error(f"Erreur: {e}")
    
    # Barre de recherche
    query = st.text_input("", placeholder="Rechercher dans les documents...", label_visibility="collapsed")
    
    st.markdown("<br>", unsafe_allow_html=True)
    
    # Résultats
    if query:
        with st.spinner("Recherche en cours..."):
            hits, total = search_documents(ix, query, limit=20)
            
            if total > 0:
                st.success(f"**{total} document(s) trouvé(s)**")
                st.markdown("<br>", unsafe_allow_html=True)
                
                for idx, hit in enumerate(hits, 1):
                    # Titre
                    st.markdown(f'<div class="doc-title">📄 {hit["filename"]}</div>', unsafe_allow_html=True)
                    
                    # Chemin
                    st.markdown(f'<div class="doc-path">{hit["filepath"]}</div>', unsafe_allow_html=True)
                    
                    # Extrait (environ 200 mots avec highlights)
                    if hit['highlights']:
                        excerpt = hit['highlights'][0]
                        st.markdown(f'<div class="doc-excerpt">{excerpt}</div>', unsafe_allow_html=True)
                    
                    # Bouton pour voir le contenu complet
                    with st.expander("📖 Voir tout le document"):
                        st.text_area(
                            "Contenu complet", 
                            hit['content'] if hit['content'] else "Pas de contenu",
                            height=400,
                            key=f"full_{idx}"
                        )
                    
                    # Séparateur
                    if idx < len(hits):
                        st.markdown('<div class="doc-separator"></div>', unsafe_allow_html=True)
            
            else:
                st.warning("Aucun résultat trouvé")
    
    else:
        st.info("👆 Entrez une recherche pour commencer")

if __name__ == "__main__":
    main()