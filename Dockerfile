ARG PYTHON_IMAGE=python:3.13-slim
FROM ${PYTHON_IMAGE}
WORKDIR /srv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN --mount=type=bind,source=wheelhouse,target=/wheels \
    if ls /wheels/*.whl >/dev/null 2>&1; then \
      pip install --no-cache-dir --no-index --find-links=/wheels -r requirements.txt; \
    else pip install --no-cache-dir -r requirements.txt; fi && pip check
COPY app app
COPY scripts scripts
COPY tests tests
USER 65534:65534
CMD ["python","-m","uvicorn","app.main:app","--host","0.0.0.0","--port","8000"]
