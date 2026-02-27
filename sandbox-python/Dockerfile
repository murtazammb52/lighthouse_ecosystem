FROM lighthouse/sandbox-base:latest

# Python 3.12 is already in the base image (python:3.12-slim).
# Add common Python dev tools and package managers.

RUN pip install --no-cache-dir \
    poetry \
    pipenv \
    ruff \
    black \
    mypy \
    pytest \
    pytest-cov \
    flake8

WORKDIR /workspace
ENTRYPOINT ["/opt/lighthouse/entrypoint.sh"]
