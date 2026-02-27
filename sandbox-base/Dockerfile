FROM python:3.12-slim AS base

# Install system dependencies (including Node.js for Claude Code CLI)
RUN apt-get update && apt-get install -y --no-install-recommends \
    git \
    jq \
    curl \
    unzip \
    ca-certificates \
    gnupg \
    && rm -rf /var/lib/apt/lists/*

# Install Node.js 20 (required for Claude Code CLI)
RUN curl -fsSL https://deb.nodesource.com/setup_20.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*

# Install AWS CLI v2
RUN curl -sL "https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip" -o /tmp/awscliv2.zip \
    && unzip -q /tmp/awscliv2.zip -d /tmp \
    && /tmp/aws/install \
    && rm -rf /tmp/aws /tmp/awscliv2.zip

# Install Claude Code CLI
RUN npm install -g @anthropic-ai/claude-code

# Copy Lighthouse configuration
COPY opt/lighthouse/ /opt/lighthouse/

# Install MCP server Python dependencies
RUN for server_dir in /opt/lighthouse/mcp-servers/*/; do \
        if [ -f "${server_dir}requirements.txt" ]; then \
            pip install --no-cache-dir -r "${server_dir}requirements.txt"; \
        fi; \
    done

# Make scripts executable
RUN chmod +x /opt/lighthouse/entrypoint.sh \
    /opt/lighthouse/build-prompt.sh \
    /opt/lighthouse/report-failure.sh \
    /opt/lighthouse/hooks/*.sh

WORKDIR /workspace

ENTRYPOINT ["/opt/lighthouse/entrypoint.sh"]
