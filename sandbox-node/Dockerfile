FROM lighthouse/sandbox-base:latest

# Node.js 20 is already in the base image (installed via nodesource).
# Add common Node.js global tools.

RUN npm install -g \
    yarn \
    pnpm \
    typescript \
    eslint \
    prettier \
    jest \
    tsx

WORKDIR /workspace
ENTRYPOINT ["/opt/lighthouse/entrypoint.sh"]
