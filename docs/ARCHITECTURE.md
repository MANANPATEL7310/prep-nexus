# Architecture

React on Vercel calls FastAPI on Render. Python pipelines manage job state in Supabase PostgreSQL. A worker must be running to claim background jobs. R2 holds private objects. pgvector holds searchable embeddings. Modal hosts the three inference APIs independently. Only backend clients call these endpoints. No central agent is needed.
