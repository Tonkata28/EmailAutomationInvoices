import base64
from email.message import EmailMessage, MIMEPart
from googleapiclient.errors import HttpError
from app.auth.gmail_service import gmail_service
from app.config import settings
from app.errors.error_codes import ErrorSpec
from app.models.clients import ClientConfig
from app.models.gmail_messages import Message, MessagePart
from app.services.handle_invoice_data import bytes_to_text


def send_email(message_body: str, invoice_pdf: bytes, client: ClientConfig) -> str | None:
    """Single invoice from an email (kept for the email flow)."""
    return send_invoices_email(message_body, [("alianto-invoice.pdf", invoice_pdf)], client)


def send_invoices_email(message_body: str, attachments: list[tuple[str, bytes]], client: ClientConfig) -> str | None:
    """
    Prepares the invoice email to the accountant. By default (SEND_EMAILS=false) it only creates
    a Gmail DRAFT and nothing is sent. Returns the draft/message id, or None on failure.
    """
    try:
        message = EmailMessage()

        message.set_content(message_body)

        message["To"] = client.accountant_email
        message["From"] = client.gmail
        message["Subject"] = f"Фактури {client.firm_name}"
        for filename, pdf in attachments:
            message.add_attachment(pdf, maintype="application", subtype="pdf", filename=filename)

        # encoded message
        encoded_message = base64.urlsafe_b64encode(message.as_bytes()).decode() # POSSIBLE PROBLEM!

        # pylint: disable=E1101
        if not settings.send_emails:
            draft = (
                gmail_service.users()
                .drafts()
                .create(userId="me", body={"message": {"raw": encoded_message}})
                .execute()
            )
            print(f'Draft created (not sent), id: {draft["id"]}')
            return draft["id"]

        send_message = (
            gmail_service.users()
            .messages()
            .send(userId="me", body={"raw": encoded_message})
            .execute()
        )
        print(f'Email sent, id: {send_message["id"]}')
        return send_message["id"]

    except HttpError as error:
        print(f"An error occurred: {error}")
        return None


def get_email_text(message: Message) -> str | ErrorSpec:
    try:
        # it's simply impossible even where there is no body for the email to not have this part at least existing
        base_part = next(p for p in message["payload"]["parts"] if p["partId"] == "0")["parts"]

        # emails with no body are considered suspicious, but in future upgrades might consider changing this
        email_body_part: MessagePart = next(
            p for p in base_part 
                if (
                    p["partId"] == "0.0" and
                    p["mimeType"] == "text/plain" and
                    any([
                        h["name"] == "Content-Transfer-Encoding" and h["value"] == "base64" for h in p["headers"]
                    ])))

        email_text_b64: str|None = email_body_part["body"].get("data")

        if email_text_b64 is None:
            raise Exception("No found body in email!")
        

    except StopIteration as e:
        print(f"Exception raised : {e} (possibly no email body found)")
        return ErrorSpec(code=200, message="No email body found!")

    except KeyError as e:
        print(f"Exception raised: {e} (possibly wrong format detected)")
        return ErrorSpec(code=200, message="Invalid e-mail format detected!")

    except Exception:
        return ErrorSpec(
            code=200,
            message="Invalid e-mail format detected!"
        )

    return bytes_to_text(base64.urlsafe_b64decode(str(email_text_b64)))