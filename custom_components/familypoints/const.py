"""Constanten voor FamilyPoints."""

from typing import Final

DOMAIN: Final = "familypoints"
STORAGE_KEY: Final = DOMAIN
STORAGE_VERSION: Final = 1
STORAGE_MINOR_VERSION: Final = 1

DEFAULT_ACCENT_COLOR: Final = "#3B82F6"
DEFAULT_AVATAR_ICON: Final = "mdi:account"

ROLE_PARENT: Final = "ouder"
ROLE_CHILD: Final = "kind"
ROLES: Final = (ROLE_PARENT, ROLE_CHILD)

ASSIGNMENT_INDIVIDUAL: Final = "individueel"
ASSIGNMENT_EVERYONE: Final = "iedereen"
ASSIGNMENT_FIRST_WINS: Final = "wie_het_eerst_maalt"
ASSIGNMENT_MODES: Final = (
    ASSIGNMENT_INDIVIDUAL,
    ASSIGNMENT_EVERYONE,
    ASSIGNMENT_FIRST_WINS,
)

REPEAT_ONCE: Final = "eenmalig"
REPEAT_DAILY: Final = "dagelijks"
REPEAT_WEEKLY: Final = "wekelijks"
REPEAT_INTERVAL: Final = "interval"
REPEAT_TYPES: Final = (REPEAT_ONCE, REPEAT_DAILY, REPEAT_WEEKLY, REPEAT_INTERVAL)
EXPIRY_REMAINS: Final = "blijft_staan"
EXPIRY_RESET: Final = "vervalt_bij_reset"
EXPIRY_POLICIES: Final = (EXPIRY_REMAINS, EXPIRY_RESET)
WEEKDAYS: Final = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

TASK_OPEN: Final = "open"
TASK_PENDING: Final = "wacht_op_goedkeuring"
TASK_APPROVED: Final = "goedgekeurd"
TASK_REJECTED: Final = "afgekeurd"
TASK_EXPIRED: Final = "verlopen"
TASK_STATUSES: Final = (
    TASK_OPEN,
    TASK_PENDING,
    TASK_APPROVED,
    TASK_REJECTED,
    TASK_EXPIRED,
)

AI_APPROVED: Final = "goedgekeurd"
AI_UNCERTAIN: Final = "twijfelgeval"
AI_REJECTED: Final = "afgekeurd"
AI_JUDGEMENTS: Final = (AI_APPROVED, AI_UNCERTAIN, AI_REJECTED)

CLAIM_REQUESTED: Final = "aangevraagd"
CLAIM_FULFILLED: Final = "uitgekeerd"
CLAIM_STATUSES: Final = (CLAIM_REQUESTED, CLAIM_FULFILLED)

LEDGER_TASK: Final = "taak"
LEDGER_BONUS: Final = "bonus"
LEDGER_PENALTY: Final = "straf"
LEDGER_REWARD: Final = "beloning"
LEDGER_TYPES: Final = (LEDGER_TASK, LEDGER_BONUS, LEDGER_PENALTY, LEDGER_REWARD)

AI_MODE_OFF: Final = "uit"
AI_MODE_OLLAMA: Final = "ollama"
AI_MODE_CONVERSATION: Final = "ha_conversation"
AI_MODES: Final = (AI_MODE_OFF, AI_MODE_OLLAMA, AI_MODE_CONVERSATION)
AI_DECISION_ADVICE: Final = "advies"
AI_DECISION_AUTONOMOUS: Final = "autonoom"
AI_DECISION_MODES: Final = (AI_DECISION_ADVICE, AI_DECISION_AUTONOMOUS)

DEFAULT_AI_MODE: Final = AI_MODE_OFF
DEFAULT_AI_DECISION_MODE: Final = AI_DECISION_ADVICE
DEFAULT_REMINDER_TIME: Final = "19:00"
DEFAULT_WEEK_SUMMARY_TIME: Final = "20:00"
DEFAULT_AI_CONFIDENCE: Final = 0.85
