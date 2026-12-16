# AI Test Engineer: one-command demo. Serves the demo shop, runs the release gate, shows the result.
#   docker build -t ai-test-engineer .
#   docker run --rm -p 8080:8080 ai-test-engineer                                  # scanner only
#   docker run --rm -p 8080:8080 -e OPENROUTER_API_KEY=sk-or-... ai-test-engineer  # plus the AI agent
# Then open http://localhost:8080/results/
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN useradd --create-home --uid 10001 qa
COPY qa_agent ./qa_agent
COPY golden ./golden
COPY docs ./docs
USER qa
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/stable/', timeout=2)"
ENTRYPOINT ["python", "-m", "qa_agent.demo", "--host", "0.0.0.0", "--port", "8080"]
