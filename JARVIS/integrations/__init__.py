"""Modular optional integrations (GitHub, Browser, Email, Calendar, External APIs)."""
from .registry import IntegrationDescriptor, IntegrationRegistry

__all__ = ["IntegrationDescriptor", "IntegrationRegistry"]
