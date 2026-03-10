"""
Email Service — Template rendering + Graph API delivery + logging.
CRITICAL: Email failures NEVER block provisioning. Log and continue.
"""
import logging
import re
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models.email import EmailLog, EmailStatus, EmailTemplate

logger = logging.getLogger(__name__)
settings = get_settings()


def _render(template_str: str, variables: dict) -> str:
    def _resolve(match):
        key = match.group(1).strip()
        val = variables
        for part in key.split("."):
            if isinstance(val, dict):
                val = val.get(part, "")
            else:
                val = getattr(val, part, "")
        return str(val) if val else ""
    return re.sub(r"\{\{(.+?)\}\}", _resolve, template_str)


class EmailService:

    @staticmethod
    async def send(
        session: AsyncSession,
        template_name: str,
        variables: dict,
        to: list[str] | None = None,
        cc: list[str] | None = None,
        employee_id: str | None = None,
        triggered_by: str | None = None,
    ) -> dict:
        """Send email using a named template. NEVER raises."""
        try:
            result = await session.execute(
                select(EmailTemplate).where(EmailTemplate.name == template_name, EmailTemplate.is_active.is_(True))
            )
            template = result.scalar_one_or_none()
            if not template:
                logger.warning(f"Email: template '{template_name}' not found or inactive")
                return {"status": "SKIPPED", "reason": f"template '{template_name}' not found"}

            subject = _render(template.subject_template, variables)
            body = _render(template.body_template, variables)

            to_addrs = to or []
            if not to_addrs and template.default_to:
                to_addrs = [_render(a.strip(), variables) for a in template.default_to.split(",")]
            cc_addrs = cc or []
            if not cc_addrs and template.default_cc:
                cc_addrs = [_render(a.strip(), variables) for a in template.default_cc.split(",")]

            to_addrs = [a for a in to_addrs if a and "@" in a]
            cc_addrs = [a for a in cc_addrs if a and "@" in a]

            if not to_addrs:
                return {"status": "SKIPPED", "reason": "no valid recipients"}

            log = EmailLog(
                template_name=template_name, to_addresses=", ".join(to_addrs),
                cc_addresses=", ".join(cc_addrs) if cc_addrs else None,
                subject=subject, body_preview=body[:500], status=EmailStatus.QUEUED,
                employee_id=employee_id, triggered_by_event=triggered_by,
            )
            session.add(log)

            if not settings.email_enabled:
                log.status = EmailStatus.FAILED
                log.error_message = "Email not configured (EMAIL_SENDER or M365 credentials missing)"
                await session.flush()
                return {"status": "FAILED", "reason": "email not configured", "subject": subject, "to": to_addrs}

            from app.integrations.m365_graph import send_mail
            await send_mail(sender=settings.EMAIL_SENDER, to=to_addrs, subject=subject, body_html=body, cc=cc_addrs or None)

            log.status = EmailStatus.SENT
            log.sent_at = datetime.now(timezone.utc)
            await session.flush()
            logger.info(f"Email: '{template_name}' sent to {to_addrs}")
            return {"status": "SENT", "subject": subject, "to": to_addrs}

        except Exception as e:
            logger.error(f"Email: '{template_name}' failed - {e}")
            try:
                if 'log' in locals():
                    log.status = EmailStatus.FAILED
                    log.error_message = str(e)[:500]
                    await session.flush()
            except Exception:
                pass
            return {"status": "FAILED", "error": str(e)}

    @staticmethod
    async def send_raw(
        session: AsyncSession, to: list[str], subject: str, body_html: str,
        cc: list[str] | None = None, employee_id: str | None = None,
    ) -> dict:
        """Send raw email without template. Same no-throw guarantee."""
        log = EmailLog(
            template_name="_raw", to_addresses=", ".join(to),
            cc_addresses=", ".join(cc) if cc else None,
            subject=subject, body_preview=body_html[:500],
            status=EmailStatus.QUEUED, employee_id=employee_id,
        )
        try:
            session.add(log)
            if not settings.email_enabled:
                log.status = EmailStatus.FAILED
                log.error_message = "Email not configured"
                await session.flush()
                return {"status": "FAILED", "reason": "not configured"}
            from app.integrations.m365_graph import send_mail
            await send_mail(sender=settings.EMAIL_SENDER, to=to, subject=subject, body_html=body_html, cc=cc)
            log.status = EmailStatus.SENT
            log.sent_at = datetime.now(timezone.utc)
            await session.flush()
            return {"status": "SENT"}
        except Exception as e:
            logger.error(f"Email: raw send failed - {e}")
            try:
                log.status = EmailStatus.FAILED
                log.error_message = str(e)[:500]
                await session.flush()
            except Exception:
                pass
            return {"status": "FAILED", "error": str(e)}
