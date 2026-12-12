# ChemStack demo: web page at / and the MCP server at /mcp, on one port.
FROM python:3.12-slim

RUN useradd -m -u 1000 user
USER user
ENV HOME=/home/user \
    PATH=/home/user/.local/bin:$PATH \
    PYTHONUNBUFFERED=1

WORKDIR /home/user/app
COPY --chown=user pyproject.toml README.md ./
COPY --chown=user chemstack ./chemstack
RUN pip install --no-cache-dir --user ".[web]"

EXPOSE 7860
CMD ["uvicorn", "chemstack.web:app", "--host", "0.0.0.0", "--port", "7860", "--proxy-headers", "--forwarded-allow-ips", "*"]
