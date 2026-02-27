"""Task-type configuration and tech-stack-to-container mappings.

Centralises every knob that varies by *what* Lighthouse is asked to do
(review / fix / implement / test) and *which* runtime the target repo needs.
"""

from __future__ import annotations

from dataclasses import dataclass


# ---------------------------------------------------------------------------
# Task-type  ->  model / budget / turn-limit
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class TaskConfig:
    """Immutable configuration for a single Lighthouse task type."""

    model: str
    max_budget_usd: float
    max_turns: int


TASK_TYPE_CONFIGS: dict[str, TaskConfig] = {
    "review":    TaskConfig(model="sonnet",  max_budget_usd=2.00,  max_turns=5),
    "fix":       TaskConfig(model="sonnet",  max_budget_usd=5.00,  max_turns=10),
    "implement": TaskConfig(model="opus",    max_budget_usd=10.00, max_turns=15),
    "test":      TaskConfig(model="sonnet",  max_budget_usd=3.00,  max_turns=8),
}


def get_task_config(task_type: str) -> TaskConfig:
    """Return the config for *task_type*, falling back to ``fix``."""
    return TASK_TYPE_CONFIGS.get(task_type, TASK_TYPE_CONFIGS["fix"])


# ---------------------------------------------------------------------------
# Tech-stack  ->  ECS task definition / container image
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class TechStackMapping:
    """Maps a detected tech stack to the ECS artefacts that can build it."""

    task_definition: str
    container_image: str


TECH_STACK_MAPPINGS: dict[str, TechStackMapping] = {
    "java-21": TechStackMapping(
        task_definition="lighthouse-sandbox-java-21",
        container_image="lighthouse/sandbox-java21:latest",
    ),
    "java-17": TechStackMapping(
        task_definition="lighthouse-sandbox-java-17",
        container_image="lighthouse/sandbox-java17:latest",
    ),
    "python": TechStackMapping(
        task_definition="lighthouse-sandbox-python",
        container_image="lighthouse/sandbox-python:latest",
    ),
    "node": TechStackMapping(
        task_definition="lighthouse-sandbox-node",
        container_image="lighthouse/sandbox-node:latest",
    ),
    "go": TechStackMapping(
        task_definition="lighthouse-sandbox-go",
        container_image="lighthouse/sandbox-go:latest",
    ),
    "rust": TechStackMapping(
        task_definition="lighthouse-sandbox-rust",
        container_image="lighthouse/sandbox-rust:latest",
    ),
    "default": TechStackMapping(
        task_definition="lighthouse-sandbox-default",
        container_image="lighthouse/sandbox-base:latest",
    ),
}


def get_tech_stack_mapping(tech_stack: str) -> TechStackMapping:
    """Return the mapping for *tech_stack*, falling back to ``default``."""
    return TECH_STACK_MAPPINGS.get(tech_stack, TECH_STACK_MAPPINGS["default"])
