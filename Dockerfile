FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2

WORKDIR /opt/gatebykey-mcp
COPY integrations/mcp/requirements.txt ./requirements-mcp.txt
COPY gate_connector/requirements-selfhost.txt ./requirements-sdk.txt
RUN python -m pip install --disable-pip-version-check --no-cache-dir --only-binary=:all: \
    -r requirements-mcp.txt -r requirements-sdk.txt

COPY LICENSE ./LICENSE
COPY integrations/mcp/server.py ./server.py

USER 65532:65532
ENTRYPOINT ["python", "-IB", "/opt/gatebykey-mcp/server.py"]
CMD ["--metadata-only"]
