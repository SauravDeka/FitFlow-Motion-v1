Deploy using the Dockerfile on a host that supports WebSockets and HTTPS.
Set SECRET_KEY to a long random value in the hosting environment. Set GROQ_API_KEY for the chatbot and generated coaching.
The server listens on PORT (default 8000). Keep one worker and one instance for in-memory session tracking. Mount persistent storage at /app/instance to retain practice history and chat records across redeployments.
