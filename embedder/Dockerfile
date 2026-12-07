# syntax=docker/dockerfile:1.7
#
# The on-server embedder: llama.cpp's server with EmbeddingGemma 300M, so search
# by meaning can index personal fields (a restaurant's tip, a recipe's notes, a
# friend's words about a trip place, Career) without sending them anywhere.
# server/meaning.py uses it whenever LOCAL_EMBED_URL is set (docker-compose.yml
# sets it to this service), and free Gemini only when it is not.
#
# Both inputs are pinned, so a rebuild months from now is the same image:
# - llama.cpp release b12464 (Nov 17, 2026), CPU build, by digest. It was b12110
#   (Nov 4) until Nov 20; the newer build hardens llama-server (CORS, DNS
#   rebinding, SSRF checks) and reads the same LLAMA_ARG_* settings. After a bump,
#   run scripts/meaning-calibrate.py: the scores the floor was set on can move.
# - The model file at a fixed commit of ggml-org/embeddinggemma-300M-GGUF,
#   checked against the sha256 Hugging Face lists for it (LFS oid). A changed or
#   truncated download fails the build rather than serving a different model.
# Q8_0 is 334 MB; EmbeddingGemma is used under the Gemma terms of use.
FROM ghcr.io/ggml-org/llama.cpp:server-b12464@sha256:5b43086e3ba7ea5794d72904654f6cd41224a9b1c6ac0398f4940ee380d30f23

ADD --checksum=sha256:b5ce9d77a3fc4b3b39ccb5643c36777911cc4eb46a66962eadfa3f5f60490d63 \
    https://huggingface.co/ggml-org/embeddinggemma-300M-GGUF/resolve/0f741b5a6585bd53aeb15cd1372c56f2a0f65e12/embeddinggemma-300M-Q8_0.gguf \
    /models/embeddinggemma-300M-Q8_0.gguf
RUN chmod 0444 /models/embeddinggemma-300M-Q8_0.gguf

# Embeddings only (no chat endpoint is useful here). EmbeddingGemma reads up to
# 2,048 tokens, so each of the four slots gets that much and a batch is as big
# as one input can be. Four threads of the 14700K's 28: an index build is a few
# minutes once, and a query is one short text.
ENV LLAMA_ARG_MODEL=/models/embeddinggemma-300M-Q8_0.gguf \
    LLAMA_ARG_EMBEDDINGS=1 \
    LLAMA_ARG_HOST=0.0.0.0 \
    LLAMA_ARG_PORT=8080 \
    LLAMA_ARG_CTX_SIZE=8192 \
    LLAMA_ARG_N_PARALLEL=4 \
    LLAMA_ARG_BATCH=2048 \
    LLAMA_ARG_UBATCH=2048 \
    LLAMA_ARG_THREADS=4
