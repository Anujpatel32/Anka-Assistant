"""Registers Phase 6 communication & web research tools in ToolRegistry."""
from __future__ import annotations

from ai.tools import ToolDefinition, ToolRegistry
from integrations.facebook import draft_messenger_reply, open_facebook, open_messenger, send_messenger_message
from integrations.gmail import draft_email, read_email, search_emails, send_email
from integrations.web_search import read_article, search_web
from integrations.whatsapp import draft_whatsapp_message, open_whatsapp, send_whatsapp_message
from security.permissions import RiskLevel


def register_phase6_tools(registry: ToolRegistry) -> None:
    tools = [
        # Web Research
        ToolDefinition("search_web", "Search the internet for current info, tutorials, and source links (query)", RiskLevel.LOW, search_web),
        ToolDefinition("read_article", "Fetch and read text from a webpage or article URL (url)", RiskLevel.LOW, read_article),
        # Gmail
        ToolDefinition("search_emails", "Search Gmail inbox/messages using Gmail query syntax (query)", RiskLevel.LOW, search_emails),
        ToolDefinition("read_email", "Read a Gmail message and its attachments by message_id", RiskLevel.LOW, read_email),
        ToolDefinition("draft_email", "Create a Gmail draft (to, subject, body)", RiskLevel.MEDIUM, draft_email),
        ToolDefinition("send_email", "Send an email via Gmail (to, subject, body) — requires confirmation", RiskLevel.HIGH, send_email),
        # WhatsApp
        ToolDefinition("open_whatsapp", "Open WhatsApp Desktop or Web", RiskLevel.LOW, open_whatsapp),
        ToolDefinition("draft_whatsapp", "Prepare a WhatsApp message draft for review (recipient, message)", RiskLevel.LOW, draft_whatsapp_message),
        ToolDefinition("send_whatsapp", "Send an approved WhatsApp message by contact name OR phone number via WhatsApp Desktop/Web (recipient, message) — requires confirmation", RiskLevel.HIGH, send_whatsapp_message),
        # Facebook & Messenger
        ToolDefinition("open_facebook", "Open Facebook in the browser", RiskLevel.LOW, open_facebook),
        ToolDefinition("open_messenger", "Open Facebook Messenger (optional conversation_id)", RiskLevel.LOW, open_messenger),
        ToolDefinition("draft_messenger", "Prepare a Messenger reply draft (recipient, message)", RiskLevel.LOW, draft_messenger_reply),
        ToolDefinition("send_messenger", "Send an approved Messenger reply (recipient, message) — requires confirmation", RiskLevel.HIGH, send_messenger_message),
    ]
    for tool in tools:
        registry.register(tool)
