# EncloSURE web page, with draftwright for drawings.
#   docker build -t enclosure . && docker run -p 8000:8000 enclosure

# 1. draftwright (ASME fork), built from its repository at a fixed commit.
FROM rust:1-bookworm AS draftwright
ARG DRAFTWRIGHT_REPO=https://github.com/ethanmarshall/draftwright-rust
ARG DRAFTWRIGHT_REF=369c74609ea12434f1c4de03a02537b2dd181d40
RUN git clone --filter=blob:none "$DRAFTWRIGHT_REPO" /src \
    && cd /src && git checkout "$DRAFTWRIGHT_REF" \
    && cargo build --release --bin draftwright \
    && cp target/release/draftwright /draftwright && rm -rf /src/target

# 2. PrintQuote (3D print pricing and quoting), a static web app served at /quote/, built from its
#    repository at a fixed commit. Its parts are sliced by this server's PrusaSlicer via /api/slice.
FROM node:22-bookworm-slim AS printquote
ARG PRINTQUOTE_REPO=https://github.com/ethanmarshall/printquote
ARG PRINTQUOTE_REF=c081391a4071ae4a9921887e1c4d421997366497
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates && rm -rf /var/lib/apt/lists/*
# Google Drive import and "Save to Drive": set these as environment variables on the Render service
# (Render passes them to the build as build args); left empty, PrintQuote simply has no Drive button.
# They end up in the public page, which is how Google intends browser apps to use them: see
# PrintQuote's README, "Google Drive setup". GIS sign-in needs no client secret.
ARG VITE_GOOGLE_CLIENT_ID=""
ARG VITE_GOOGLE_API_KEY=""
ARG VITE_GOOGLE_APP_ID=""
ARG VITE_GOOGLE_AUTH_MODE="gis"
RUN git clone --filter=blob:none "$PRINTQUOTE_REPO" /src \
    && cd /src && git checkout "$PRINTQUOTE_REF" \
    && npm ci --no-audit --no-fund \
    && VITE_SLICE_API=/api/slice VITE_HOME_URL=/ VITE_HOME_LABEL=EncloSURE npm run build

# 3. The web page.
FROM python:3.12-slim
# PrusaSlicer slices the print plate for real print times and grams (its command line runs headless).
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libxrender1 fonts-dejavu-core prusa-slicer \
    && rm -rf /var/lib/apt/lists/*
COPY --from=draftwright /draftwright /usr/local/bin/draftwright
COPY --from=printquote /src/dist /app/printquote
ENV DRAFTWRIGHT=/usr/local/bin/draftwright PRINTQUOTE_DIST=/app/printquote PYTHONUTF8=1 LANG=C.UTF-8
WORKDIR /app
COPY pyproject.toml README.md ./
COPY enclosure ./enclosure
RUN pip install --no-cache-dir ".[web]"
EXPOSE 8000
# Hosts such as Render set PORT.
CMD ["sh", "-c", "uvicorn enclosure.web:app --host 0.0.0.0 --port ${PORT:-8000}"]
