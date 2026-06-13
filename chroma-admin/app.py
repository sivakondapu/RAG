import os
import chromadb
import pandas as pd
import streamlit as st

CHROMA_HOST = os.environ.get("CHROMA_HOST", "chromadb")
CHROMA_PORT = int(os.environ.get("CHROMA_PORT", "8000"))

st.set_page_config(page_title="ChromaDB Admin", layout="wide")
st.title("ChromaDB Admin")


@st.cache_resource
def get_client():
    return chromadb.HttpClient(host=CHROMA_HOST, port=CHROMA_PORT)


try:
    client = get_client()
    collections = client.list_collections()
except Exception as e:
    st.error(f"Cannot connect to ChromaDB at {CHROMA_HOST}:{CHROMA_PORT} — {e}")
    st.stop()

if not collections:
    st.info("No collections found. Upload a document to get started.")
    st.stop()

col_names = [c.name for c in collections]
selected = st.sidebar.selectbox("Collection", col_names)

collection = client.get_collection(selected)
total = collection.count()

st.sidebar.metric("Total chunks", total)

if total == 0:
    st.info(f"Collection **{selected}** is empty.")
    st.stop()

# Controls
limit = st.sidebar.slider("Chunks to load", min_value=10, max_value=min(500, total), value=min(50, total))
search_text = st.sidebar.text_input("Filter text (contains)", "")

# Fetch
results = collection.get(limit=limit, include=["documents", "metadatas", "embeddings"])

rows = []
for doc, meta in zip(results["documents"], results["metadatas"]):
    if search_text and search_text.lower() not in doc.lower():
        continue
    row = {k: v for k, v in (meta or {}).items()}
    row["text"] = doc
    rows.append(row)

if not rows:
    st.warning("No chunks match the filter.")
    st.stop()

df = pd.DataFrame(rows)

# Put text last for readability
cols = [c for c in df.columns if c != "text"] + ["text"]
df = df[cols]

st.subheader(f"{selected}  —  showing {len(df)} of {total} chunks")
st.dataframe(df, use_container_width=True, height=600)

# Chunk detail expander
st.subheader("Chunk detail")
idx = st.number_input("Row index", min_value=0, max_value=len(rows) - 1, value=0, step=1)
with st.expander("Full text", expanded=True):
    st.text(rows[int(idx)]["text"])
with st.expander("Metadata"):
    st.json({k: v for k, v in rows[int(idx)].items() if k != "text"})
