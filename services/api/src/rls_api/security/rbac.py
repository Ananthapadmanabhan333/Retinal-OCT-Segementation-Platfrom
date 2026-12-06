"""Role-based access control. Endpoints check permissions, never role names."""

from __future__ import annotations

from enum import StrEnum
from typing import TypedDict


class Perm(StrEnum):
    IMAGE_READ = "image:read"
    IMAGE_UPLOAD = "image:upload"
    PREDICT = "prediction:create"
    ANNOTATE = "annotation:create"
    REVIEW = "annotation:review"
    DATASET_READ = "dataset:read"
    DATASET_MANAGE = "dataset:manage"
    MODEL_READ = "model:read"
    MODEL_MANAGE = "model:manage"
    MODEL_APPROVE = "model:approve"  # ADR-0020: approve or reject a candidate model
    JOB_READ = "job:read"
    JOB_MANAGE = "job:manage"
    EXPERIMENT_READ = "experiment:read"
    USER_MANAGE = "user:manage"
    AUDIT_READ = "audit:read"
    SETTINGS_MANAGE = "settings:manage"
    SUBJECT_ASSIGN = "subject:assign"
    LEARNING_READ = "learning:read"
    LEARNING_MANAGE = "learning:manage"


class Role(TypedDict):
    label: str
    description: str
    perms: set[Perm]


ROLES: dict[str, Role] = {
    "viewer": {
        "label": "Viewer",
        "description": "Read images, predictions and annotations.",
        "perms": {Perm.IMAGE_READ, Perm.MODEL_READ, Perm.DATASET_READ},
    },
    "annotator": {
        "label": "Annotator",
        "description": "Upload OCT, run inference, correct and submit annotations.",
        "perms": {
            Perm.SUBJECT_ASSIGN,
            Perm.IMAGE_READ,
            Perm.IMAGE_UPLOAD,
            Perm.PREDICT,
            Perm.ANNOTATE,
            Perm.MODEL_READ,
            Perm.DATASET_READ,
        },
    },
    "reviewer": {
        "label": "Clinical reviewer",
        "description": (
            "Everything an annotator can do, plus approve or reject submitted corrections "
            "and candidate models."
        ),
        "perms": {
            Perm.MODEL_APPROVE,
            Perm.SUBJECT_ASSIGN,
            Perm.LEARNING_READ,
            Perm.IMAGE_READ,
            Perm.IMAGE_UPLOAD,
            Perm.PREDICT,
            Perm.ANNOTATE,
            Perm.REVIEW,
            Perm.MODEL_READ,
            Perm.DATASET_READ,
        },
    },
    "ml_engineer": {
        "label": "ML engineer",
        "description": "Datasets, model registry, training jobs and experiments.",
        "perms": {
            Perm.SUBJECT_ASSIGN,
            Perm.LEARNING_READ,
            Perm.LEARNING_MANAGE,
            Perm.IMAGE_READ,
            Perm.IMAGE_UPLOAD,
            Perm.PREDICT,
            Perm.DATASET_READ,
            Perm.DATASET_MANAGE,
            Perm.MODEL_READ,
            Perm.MODEL_MANAGE,
            Perm.JOB_READ,
            Perm.JOB_MANAGE,
            Perm.EXPERIMENT_READ,
        },
    },
    "auditor": {
        "label": "Auditor",
        "description": "Read-only access to audit logs, models, datasets and experiments.",
        "perms": {
            Perm.LEARNING_READ,
            Perm.AUDIT_READ,
            Perm.IMAGE_READ,
            Perm.MODEL_READ,
            Perm.DATASET_READ,
            Perm.JOB_READ,
            Perm.EXPERIMENT_READ,
        },
    },
    "admin": {
        "label": "Administrator",
        "description": "User management, system settings and audit (MFA required).",
        "perms": {
            Perm.USER_MANAGE,
            Perm.SETTINGS_MANAGE,
            Perm.AUDIT_READ,
            Perm.IMAGE_READ,
            Perm.MODEL_READ,
            Perm.DATASET_READ,
            Perm.JOB_READ,
            Perm.EXPERIMENT_READ,
        },
    },
}


def permissions_for(roles: list[str]) -> set[str]:
    perms: set[str] = set()
    for role in roles:
        if role in ROLES:
            perms |= {str(p) for p in ROLES[role]["perms"]}
    return perms


def valid_roles(roles: list[str]) -> list[str]:
    unknown = [r for r in roles if r not in ROLES]
    if unknown:
        raise ValueError(f"unknown role(s): {', '.join(unknown)}")
    return sorted(set(roles))
