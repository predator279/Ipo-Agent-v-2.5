# Brief

Idea: IPO analysis agent (ipo.supreme.codes). It ingests RHP PDFs, extracts
45 parameters per IPO, and has a RAG chatbot ("SOU AI") that answers
questions from the RHP.

Who uses it: it is a web hosted app

What it should do: reliably extract all 45 parameters from each RHP, and
have the chatbot answer questions correctly from the RHP.

Features I definitely want: reliable extraction, accurate chatbot retrieval,
a way to measure accuracy (evaluation).

Current problem:
- Extraction of the 45 parameters fails inconsistently.
- Earlier, when a parameter failed to extract, the SOU AI chatbot could still
  answer it. So I assumed the problem was extraction/LLM querying, and that
  chunks and embeddings were fine.
- Now the chatbot also fails. Example: Shree Siddhivinayak Greentech
  Industries Limited. The financial section was completely empty. The chatbot
  said "no info available" for profit, but the RHP PDF does contain the
  profit/loss data (I checked manually).
- I made several patchwork/temporary fixes earlier. like increasing the number
  queries for parameter extraction, making queries more robust for structured 
  extraction etc.

My assumption, NOT verified: chunks and embeddings are maybe not good.

Existing project: built in Antigravity, with many past conversations. Treat
the existing code as the source of truth for how things work today.

Tech I already use: dual PDF parser fitz(pymupdf + pdfplumber), chunking method : overlapping with paragraph aware, section aware(not sure), embedding model (bge - not sure),
vector database(qdrant cloud), LLM(multi llm, mistral, gemini 3.5 flash lite and gpt oss 120 b via groq cloud), reranker( i am not sure), hosting (microsoft azure function via github student developer pack benifits)

Anything I am unsure about:
- Is this a pipeline-wide problem, or occasional failures?
- Which stage is broken: parsing, chunking, embedding, indexing,
  extraction, retrieval, reranking?
- Does it need a full rebuild or a targeted fix?
- When did the chatbot stop working, and what changed before that?
