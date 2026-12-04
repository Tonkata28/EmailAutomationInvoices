from datetime import datetime, timezone

from app.auth.gmail_service import gmail_service
from app.config import settings
from app.services.state import StateManager


def renew_watch() -> dict:
    """
    (Re)starts Gmail push notifications to the Pub/Sub topic.

    A watch expires after 7 days, so this must be called regularly. Google recommends once a day;
    calling it again while a watch is active is safe and just extends it.
    """
    response = gmail_service.users().watch(
        userId="me",
        body={
            "topicName": settings.pubsub_topic,
            "labelIds": [settings.gmail_label_id],
            "labelFilterBehavior": "INCLUDE",
        },
    ).execute()

    # on the very first run there is no cursor yet: start processing from this point on
    StateManager.init_history_id(response["historyId"])

    expiration = datetime.fromtimestamp(int(response["expiration"]) / 1000, tz=timezone.utc)
    print(f"Gmail watch renewed, expires at {expiration.isoformat()}")

    return {
        "history_id": response["historyId"],
        "expires_at": expiration.isoformat(),
    }
