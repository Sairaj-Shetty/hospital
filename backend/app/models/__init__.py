"""ORM model registry — importing this module registers all tables."""

from backend.app.models.appointment import Appointment
from backend.app.models.clinical import AppointmentSlot, Department, Doctor
from backend.app.models.conversation import ConversationSession, Message
from backend.app.models.knowledge import KnowledgeDocument
from backend.app.models.user import User

__all__ = [
    "Appointment",
    "AppointmentSlot",
    "Department",
    "Doctor",
    "ConversationSession",
    "Message",
    "KnowledgeDocument",
    "User",
]
