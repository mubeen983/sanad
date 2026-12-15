---
title: Sanad — Ask Your Documents
emoji: 📄
colorFrom: gray
colorTo: blue
sdk: docker
app_port: 7860
pinned: false
short_description: Ask PDFs questions in English, Urdu or Roman Urdu
---

# Sanad — AI-Powered Document Question Answering System

**Abdullah Imran and Mubeen Tariq**

Upload PDFs and documents, ask questions in English, Urdu or Roman Urdu, and get answers with numbered references
to the exact page. Built with retrieval-augmented generation: hybrid vector + keyword search (ChromaDB + BM25),
LLM re-ranking, and OpenAI models.

Settings (Space → Settings → Variables and secrets):
- `OPENAI_API_KEY` (secret, required)
- `APP_PASSWORD` (secret, optional): visitors must enter this access code
- `RATE_LIMIT_QUESTIONS_PER_HOUR` / `RATE_LIMIT_UPLOADS_PER_HOUR` (variables, optional)
